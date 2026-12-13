"""FastAPI AG-UI SSE server exposing LearningHarnessRuntime, Memory, and Grounding APIs."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
from asyncio import timeout
from contextlib import ExitStack, asynccontextmanager, nullcontext, suppress
from contextvars import ContextVar
from email import policy
from email.parser import BytesParser
from io import BytesIO
from ipaddress import ip_address
from pathlib import Path
from shutil import copy2
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import perf_counter
from typing import Any, AsyncGenerator, AsyncIterator, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from dotenv import set_key
from anyio import CancelScope
from fastapi import Depends, FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from anthropic import APIStatusError as AnthropicStatusError
from openai import APIStatusError as OpenAIStatusError
from openai.types.chat import ChatCompletion
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from pypdf.errors import PyPdfError
from starlette.types import Send
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from ..agents.designer import BlueprintCompilationError, CoursePlanExhaustedError
from ..agents.intake import IntakeDecisionError
from ..agents.practitioner import PracticeProtocolError

from ..grounding.document_store import EmptyMaterialError, SensitivePathError
from ..grounding.research import ResearchUnavailableError
from ..harness.course_workspace import OPENING, CourseNotFoundError, CourseStateError, CourseWorkspace
from ..harness.lesson_recall import RecallQuery, recall_lessons
from ..harness.models.course_intake import IntakeConfirmation
from ..harness.models.session import JobRecord
from ..harness.models.learner_state import InsightCategory, SelfReportedDomain, utc_now
from ..harness.onboarding import OnboardingAnswers, OnboardingLimitError, profile_patch
from ..harness.models.lesson_blueprint import ControlMode, PracticePreference, ScenarioType, TargetDepth
from ..harness.models.ui_events import UIEvent
from ..harness.output_filter import sanitize_user_text
from ..harness.personas import DEFAULT_PERSONA, DEFAULT_SCENE, PresentationChoiceError
from ..harness.projection import (
    active_profile_factors, learner_blueprint, learner_course_plan, learner_insight, learner_memory,
    learner_portrait, learner_session, project_view, teaching_roadmap_telemetry,
)
from ..harness.providers.anthropic_provider import AnthropicProvider
from ..harness.providers.base import ModelSlot, ProviderConfigError, ProviderMessage
from ..harness.providers.openai_compat import OpenAICompatProvider
from ..harness.providers.registry import ContextWindow, HarnessSettings, ProviderRegistry
from ..harness.runtime import (
    RATE_LIMIT_MESSAGE, DataResetError, LearningHarnessRuntime, LessonProgressError, SessionBusyError, SessionNotFoundError,
)
from ..grounding.tts_minimax import MINIMAX_ENDPOINTS
from .mock_scenario import stream_mock_paper_events
from .routes_pdf import create_pdf_router
from .routes_personas import create_personas_router
from .routes_sandbox import create_sandbox_router
from .routes_audio import create_audio_router


class CreateSessionRequest(BaseModel):
    topic: str
    learner_id: str = "default_learner"
    scenario: ScenarioType = "paper"
    target_depth: TargetDepth | None = None
    control_mode: ControlMode | None = None
    persona_id: str = DEFAULT_PERSONA
    scene_id: str = DEFAULT_SCENE
    practice_preference: PracticePreference | None = None
    source_doc_ids: list[str] = Field(default_factory=list)
    display_name: str = "Learner"
    background: str = ""


class CreatePracticeRequest(BaseModel):
    source_session_id: str | None = None
    topic: str = ""
    concept_id: str | None = None
    learner_id: str = "default_learner"
    persona_id: str = DEFAULT_PERSONA


class PrepareIntakeRequest(BaseModel):
    persona_id: str
    scene_id: str


class SubmitTurnRequest(BaseModel):
    message: str = Field(..., min_length=1)


class SideChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    selected_quote: str | None = None
    anchor_message_id: str | None = None


class ControlModeRequest(BaseModel):
    control_mode: ControlMode


class UpdateProfileRequest(BaseModel):
    display_name: str | None = None
    background: str | None = None
    target_depth: TargetDepth | None = None
    preferred_control_mode: ControlMode | None = None
    practice_preference: PracticePreference | None = None
    pace_preference: str | None = None
    cognitive_style_summary: str | None = None
    style_notes: list[str] | None = None
    interests: list[str] | None = None
    personality_notes: str | None = None
    teaching_style_preferences: list[str] | None = None
    learning_habits: list[str] | None = None
    friction_points: list[str] | None = None
    self_reported_knowledge: list[SelfReportedDomain] | None = None


class ResetDataRequest(BaseModel):
    scope: Literal["memory", "all"]
    confirm: bool = False


class CreateInsightRequest(BaseModel):
    category: InsightCategory = "preference"
    summary: str = Field(..., min_length=1)
    evidence_quote: str = "(user-added)"
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)
    pinned: bool = True


class UpdateInsightRequest(BaseModel):
    summary: str | None = None
    pinned: bool | None = None


class CourseResearchRequest(BaseModel):
    query: str = Field(min_length=1)
    prefer_academic: bool = True
    max_sources: int = Field(default=5, ge=1, le=5)


class GroundingIngestRequest(BaseModel):
    title: str = "Untitled Source"
    text: str | None = None
    file_path: str | None = None


StagePalette = Literal["classic", "jade", "amber", "iris", "rose"]


class PresentationSettings(BaseModel):
    stage_palette: StagePalette = "classic"
    theme: Literal["light", "dark"] = "light"
    font_scale: float = Field(default=1.0, ge=0.9, le=1.3)
    default_persona_id: str = "zhipu_xiaoz"
    default_scene_id: str = "clean_white"
    default_view_mode: Literal["stage", "studio"] = "stage"
    typewriter_speed: Literal["normal", "fast", "off"] = "normal"
    auto_advance_speed: Literal["slow", "normal", "fast"] = "normal"
    tts_enabled: bool = False
    sfx_enabled: bool = False
    white_noise: bool = False
    speech_volume: float = Field(default=0.8, ge=0, le=1)
    speech_muted: bool = False


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_palette: StagePalette | None = None
    theme: Literal["light", "dark"] | None = None
    font_scale: float | None = Field(default=None, ge=0.9, le=1.3)
    default_persona_id: str | None = None
    default_scene_id: str | None = None
    default_view_mode: Literal["stage", "studio"] | None = None
    typewriter_speed: Literal["normal", "fast", "off"] | None = None
    auto_advance_speed: Literal["slow", "normal", "fast"] | None = None
    tts_enabled: bool | None = None
    sfx_enabled: bool | None = None
    white_noise: bool | None = None
    speech_volume: float | None = Field(default=None, ge=0, le=1)
    speech_muted: bool | None = None
    fake_provider: bool | None = None
    llm_model: str | None = Field(default=None, min_length=1)
    llm_context_window: ContextWindow | None = None
    llm_strong_model: str | None = None
    llm_cheap_model: str | None = None
    llm_vision_model: str | None = None
    llm_base_url: str | None = None
    lh_anthropic_max_tokens: int | None = Field(default=None, ge=1)
    llm_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    minimax_api_key: SecretStr | None = None
    clear_llm_api_key: bool = False
    clear_anthropic_api_key: bool = False
    clear_minimax_api_key: bool = False
    minimax_group_id: str | None = None
    minimax_base_url: str | None = None
    minimax_tts_model: str | None = None
    minimax_voice_id: str | None = None
    minimax_persona_voice_ids: dict[str, str] | None = None


class LLMConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    provider_kind: Literal["openai_compat", "anthropic", ""] | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: SecretStr | None = None
    max_tokens: int = Field(default=8, ge=1, le=64)


_MODEL_SETTINGS = (
    "llm_context_window",
    "llm_model", "llm_strong_model", "llm_cheap_model", "llm_vision_model", "llm_base_url", "lh_anthropic_max_tokens",
    "minimax_group_id", "minimax_base_url", "minimax_tts_model", "minimax_voice_id", "minimax_persona_voice_ids",
)
_KEY_SETTINGS = ("llm_api_key", "anthropic_api_key", "minimax_api_key")
_ANTHROPIC_URL = "https://api.anthropic.com"
_OPENAI_URL = "https://api.openai.com/v1"
_LLM_PROBE_ACTIVE = ContextVar("llm_probe_active", default=False)
_LOOPBACK_ORIGIN = r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$"


_MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_UPLOAD_BODY_LIMIT = _MAX_UPLOAD_BYTES + 64 * 1024
_UPLOAD_EXTENSIONS = {".pdf", ".md", ".txt"}
_MULTIPART_UPLOAD_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {"multipart/form-data": {"schema": {
            "type": "object",
            "required": ["file"],
            "properties": {
                "file": {"type": "string", "format": "binary"},
                "course_id": {"type": "string"},
                "session_id": {"type": "string"},
            },
        }}},
    },
}


async def _read_grounding_upload(request: Request) -> tuple[UploadFile, dict[str, str]]:
    content_type = request.headers.get("content-type", "")
    if content_type.split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "请使用 multipart/form-data 上传资料。")

    # Keep the file and its MIME envelope bounded without an optional multipart dependency.
    prefix = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    body = bytearray(prefix)
    async for chunk in request.stream():
        if len(body) + len(chunk) > len(prefix) + _UPLOAD_BODY_LIMIT:
            raise HTTPException(413, "资料不能超过 25 MB。")
        body.extend(chunk)
    multipart = BytesParser(policy=policy.default).parsebytes(body)
    if not multipart.is_multipart() or multipart.defects:
        raise HTTPException(400, "上传表单格式不正确。")

    file: tuple[str, bytes] | None = None
    fields: dict[str, str] = {}
    for part in multipart.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if name not in ("file", "course_id", "session_id"):
            continue
        payload = part.get_payload(decode=True)
        filename = part.get_filename()
        if part.get_content_disposition() != "form-data" or payload is None:
            raise HTTPException(400, "上传表单格式不正确。")
        if name == "file":
            if file is not None or not filename:
                raise HTTPException(400, "请上传一份资料。")
            if len(payload) > _MAX_UPLOAD_BYTES:
                raise HTTPException(413, "资料不能超过 25 MB。")
            title = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
            file = title, payload
        else:
            if name in fields or filename is not None:
                raise HTTPException(400, "上传表单格式不正确。")
            try:
                fields[name] = payload.decode("utf-8").strip()
            except UnicodeDecodeError as exc:
                raise HTTPException(400, "上传表单格式不正确。") from exc
    if file is None:
        raise HTTPException(400, "请上传一份资料。")
    title, payload = file
    return UploadFile(file=BytesIO(payload), filename=title, size=len(payload)), fields


def _public_base_url(value: str) -> str:
    """A provider endpoint is public configuration, but URL credentials are not."""
    if not value:
        return ""
    try:
        url = urlsplit(value)
        if url.scheme in ("http", "https") and url.hostname and not (
            url.username is not None or url.password is not None or url.query or url.fragment
        ):
            return value
    except ValueError:
        pass
    return ""


def _llm_endpoint_origin(value: str) -> tuple[str, str, int] | None:
    try:
        url = urlsplit(value.strip() or _OPENAI_URL)
        hostname, port = url.hostname, url.port
    except ValueError:
        return None
    if not hostname or url.scheme not in ("http", "https"):
        return None
    default_port = 443 if url.scheme == "https" else 80
    return url.scheme, hostname, port if port is not None else default_port


def _local_settings_request(request: Request) -> None:
    origin = request.headers.get("origin")
    try:
        peer_is_loopback = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        peer_is_loopback = False
    if not peer_is_loopback or request.url.hostname not in ("127.0.0.1", "localhost", "::1") or (
        origin is not None and not re.fullmatch(_LOOPBACK_ORIGIN, origin)
    ):
        raise HTTPException(403, "请从本机工作台管理设置。")


_SSE_HEARTBEAT_SECONDS = 15.0


class _SSEStreamResponse(StreamingResponse):
    def __init__(self, events: AsyncGenerator[UIEvent, None]) -> None:
        self._encoded = self._encode(events)
        super().__init__(
            self._encoded, media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            # If sending a frame fails, the generator is still suspended at its yield.
            with CancelScope(shield=True):
                await self._encoded.aclose()

    @staticmethod
    async def _encode(events: AsyncGenerator[UIEvent, None]) -> AsyncGenerator[str, None]:
        pending = None
        try:
            while True:
                if pending is None:
                    pending = asyncio.create_task(anext(events))
                ready, _ = await asyncio.wait((pending,), timeout=_SSE_HEARTBEAT_SECONDS)
                if not ready:
                    # Do not cancel the pending read: that would close the subscription.
                    yield ": keep-alive\n\n"
                    continue
                try:
                    event = pending.result()
                except StopAsyncIteration:
                    break
                pending = None
                yield f"id: {event.seq}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"
        finally:
            # Starlette can cancel the response inside an AnyIO cancel scope on disconnect.
            with CancelScope(shield=True):
                if pending is not None:
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
                await events.aclose()

def _replace_settings_files(staged_files: list[tuple[Path, Path]]) -> None:
    """Publish staged settings together, restoring earlier replacements on failure."""
    backups: dict[Path, Path | None] = {}
    replaced: list[Path] = []
    keep_backups: set[Path] = set()
    try:
        # Same-filesystem backups allow atomic rollback after a later replacement fails.
        for _, destination in staged_files:
            backups[destination] = None
            if destination.is_file():
                with NamedTemporaryFile(
                    dir=destination.parent, prefix=f".{destination.name}.", suffix=".bak", delete=False,
                ) as temporary:
                    backup = Path(temporary.name)
                backups[destination] = backup
                copy2(destination, backup)
        try:
            for staged, destination in staged_files:
                staged.replace(destination)
                replaced.append(destination)
        except OSError:
            for destination in reversed(replaced):
                backup = backups[destination]
                try:
                    if backup is None:
                        destination.unlink(missing_ok=True)
                    else:
                        backup.replace(destination)
                except OSError:
                    # Preserve the original backup if the filesystem also refuses rollback.
                    keep_backups.add(destination)
            raise
    finally:
        for destination, backup in backups.items():
            if backup is not None and destination not in keep_backups:
                # Cleanup failure must not turn a committed save into a reported failure.
                with suppress(OSError):
                    backup.unlink(missing_ok=True)


def _log_outside_llm_probe(_record: logging.LogRecord) -> bool:
    return not _LLM_PROBE_ACTIVE.get()


async def _run_llm_probe(
    provider_kind: str, base_url: str, model: str, api_key: str, max_tokens: int,
) -> None:
    message = ProviderMessage(role="user", content="Reply with OK.")
    token = _LLM_PROBE_ACTIVE.set(True)
    try:
        provider = (
            AnthropicProvider(api_key=api_key, base_url=base_url, max_tokens=max_tokens)
            if provider_kind == "anthropic"
            else OpenAICompatProvider(api_key=api_key, base_url=base_url or _OPENAI_URL)
        )
        async with provider._client as client:
            client.max_retries = 0
            # An Anthropic-compatible endpoint can redirect with x-api-key still attached.
            client._client.follow_redirects = False
            if provider_kind == "anthropic":
                await provider.complete(messages=[message], model=model)
            else:
                # The classroom adapter streams without an output cap; use one short SDK request here.
                completion = await client.chat.completions.create(
                    model=model, messages=[{"role": "user", "content": message.content}], max_tokens=max_tokens,
                )
                # A proxy can return an HTML page with HTTP 200 instead of a completion.
                if not isinstance(completion, ChatCompletion) or not completion.choices:
                    raise ValueError("No chat completion returned.")
    finally:
        _LLM_PROBE_ACTIVE.reset(token)


def _static_file(root: Path, path: str) -> Path | None:
    file = (root / path).resolve()
    return file if file.is_relative_to(root.resolve()) and file.is_file() else None


def create_app(
    *,
    runtime: LearningHarnessRuntime | None = None,
    settings: HarnessSettings | None = None,
    force_fake: bool = False,
) -> FastAPI:
    """Create FastAPI application backed by a LearningHarnessRuntime."""
    rt = runtime or LearningHarnessRuntime(settings=settings, force_fake=force_fake)
    workspace = CourseWorkspace(rt)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        rt.jobs.reconcile_pending_jobs()
        try:
            yield
        finally:
            await rt.aclose()

    app = FastAPI(
        lifespan=lifespan,
        title="EducationSys_withAI Learning Harness API",
        version="0.1.0",
        description="AG-UI SSE streaming runtime, 4-layer Learner Memory, and Tier 1 Grounding API.",
    )
    app.state.runtime = rt

    @app.exception_handler(AnthropicStatusError)
    @app.exception_handler(OpenAIStatusError)
    async def model_service_error(_request: Request, exc: AnthropicStatusError | OpenAIStatusError) -> JSONResponse:
        if exc.status_code == 429:
            return JSONResponse({"detail": RATE_LIMIT_MESSAGE}, status_code=429)
        return JSONResponse({"detail": f"模型服务请求失败（HTTP {exc.status_code}），请检查设置或稍后重试。"}, status_code=502)

    app.include_router(create_pdf_router(rt))
    app.include_router(create_personas_router(rt, local_guard=_local_settings_request))
    app.include_router(create_sandbox_router(rt), dependencies=[Depends(_local_settings_request)])
    app.include_router(create_audio_router(rt.settings, rt.data_dir, rt.persona_registry),
                       dependencies=[Depends(_local_settings_request)])

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_LOOPBACK_ORIGIN,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "fake_provider": rt.registry.force_fake,
            "data_dir": str(rt.data_dir),
            "kb_cards_indexed": len(rt.kb_loader.get_index()),
        }

    @app.get("/api/personas")
    async def personas() -> dict[str, Any]:
        return rt.personas.public_view()

    # -------- Local Workbench Configuration --------
    # SDK debug output can contain upstream error details and response headers.
    for logger_name in (
        "openai._base_client", "anthropic._base_client", "httpx", "httpx2",
        "httpcore.http11", "httpcore.http2", "httpcore2.http11", "httpcore2.http2",
    ):
        logging.getLogger(logger_name).addFilter(_log_outside_llm_probe)

    preferences_file = rt.data_dir / "settings.json"
    dotenv_file = rt.settings.dotenv_path

    def read_preferences() -> PresentationSettings:
        if not preferences_file.is_file():
            return PresentationSettings()
        saved = PresentationSettings.model_validate_json(preferences_file.read_text(encoding="utf-8"))
        if not any(p.id == saved.default_persona_id for p in rt.personas.personas):
            saved.default_persona_id = PresentationSettings().default_persona_id
        return saved

    def settings_view() -> dict[str, Any]:
        models = {key: getattr(rt.settings, key) for key in _MODEL_SETTINGS}
        models["llm_base_url"] = _public_base_url(models["llm_base_url"])
        models["minimax_base_url"] = _public_base_url(models["minimax_base_url"])
        return {
            **read_preferences().model_dump(),
            **models,
            **{f"has_{key}": bool(getattr(rt.settings, key)) for key in _KEY_SETTINGS},
            "fake_provider": rt.registry.force_fake,
        }

    @app.get("/api/settings")
    async def get_settings(request: Request) -> dict[str, Any]:
        _local_settings_request(request)
        return settings_view()

    @app.patch("/api/settings")
    async def patch_settings(request: Request) -> dict[str, Any]:
        _local_settings_request(request)
        try:
            patch = SettingsPatch.model_validate(await request.json())
        except ValueError:
            # Do not let validation errors echo credential input.
            raise HTTPException(422, "设置格式不正确。") from None

        updates = patch.model_dump(exclude_none=True)
        if "llm_base_url" in updates:
            endpoint = updates["llm_base_url"].strip()
            endpoint_origin = _llm_endpoint_origin(endpoint)
            if endpoint_origin is None or (endpoint and not _public_base_url(endpoint)):
                raise HTTPException(422, "模型服务地址须为 HTTP(S) URL，不能包含凭据、查询或片段。")

            updates["llm_base_url"] = endpoint
        if "minimax_base_url" in updates and updates["minimax_base_url"] not in MINIMAX_ENDPOINTS:
            raise HTTPException(422, "请选择 MiniMax 国内或国际服务节点。")
        if "minimax_tts_model" in updates:
            updates["minimax_tts_model"] = updates["minimax_tts_model"].strip()
            if not updates["minimax_tts_model"]:
                raise HTTPException(422, "请输入 MiniMax 语音模型。")
        for key in _KEY_SETTINGS:
            if key in updates and not updates[key].get_secret_value().strip():
                updates.pop(key)  # Blank means keep the saved key; clearing is an explicit action.
            if updates.get(f"clear_{key}"):
                updates[key] = SecretStr("")
        previous = read_preferences()
        prefs = {key: updates[key] for key in PresentationSettings.model_fields if key in updates}
        updated = previous.model_copy(update=prefs)
        try:
            rt.personas.check_choice(
                updated.default_persona_id,
                updated.default_scene_id,
            )
        except PresentationChoiceError:
            raise HTTPException(422, "请选择已安装的教师和课堂背景。") from None

        model_updates = {
            key: updates[key] for key in (*_MODEL_SETTINGS, *_KEY_SETTINGS, "fake_provider") if key in updates
        }
        candidate = None
        try:
            if patch.fake_provider is False:
                candidate = ProviderRegistry(rt.settings.model_copy(update=model_updates))
                try:
                    # Resolve the live teacher and all model slots; never send a probe or inference request.
                    candidate.get_fast_provider()
                    for slot in ModelSlot:
                        candidate.get_provider(slot)
                except ProviderConfigError:
                    raise HTTPException(422, "无法启用真实模型，请先配置模型及对应服务的 API Key。") from None

            # The busy check, persistence and mode switch run without yielding to another turn.
            if patch.fake_provider is not None and patch.fake_provider != rt.registry.force_fake and rt.generation_busy:
                raise HTTPException(409, "正在生成课程、回复或处理后台任务，请等待完成后再切换模型模式。")

            try:
                with ExitStack() as staging:
                    staged_files: list[tuple[Path, Path]] = []
                    if model_updates:
                        staging_dir = staging.enter_context(TemporaryDirectory(
                            dir=dotenv_file.parent, ignore_cleanup_errors=True,
                        ))
                        staged_env = Path(staging_dir) / dotenv_file.name
                        if dotenv_file.is_file():
                            copy2(dotenv_file, staged_env)
                        for key, value in model_updates.items():
                            clearing = key in _KEY_SETTINGS and updates.get(f"clear_{key}")
                            if clearing:
                                persisted = '""'
                            elif key in _KEY_SETTINGS:
                                persisted = value.get_secret_value()
                            elif key == "minimax_persona_voice_ids":
                                value = {persona: voice.strip() for persona, voice in value.items() if voice.strip()}
                                model_updates[key] = value
                                persisted = json.dumps(value, ensure_ascii=False)
                            elif key == "fake_provider":
                                persisted = str(value).lower()
                            else:
                                persisted = str(value)
                            set_key(staged_env, key.upper(), persisted, quote_mode="never" if clearing else "always", encoding="utf-8")
                        staged_files.append((staged_env, dotenv_file))
                    if prefs:
                        fields = updated.model_fields_set | {"theme", "font_scale", "default_persona_id", "default_scene_id"}
                        preferences_staging = staging.enter_context(TemporaryDirectory(
                            dir=preferences_file.parent, ignore_cleanup_errors=True,
                        ))
                        with NamedTemporaryFile(
                            mode="w", encoding="utf-8", dir=preferences_staging, suffix=".tmp", delete=False,
                        ) as temporary:
                            temporary.write(updated.model_dump_json(include=fields, indent=2) + "\n")
                        staged_files.append((Path(temporary.name), preferences_file))
                    _replace_settings_files(staged_files)
            except OSError:
                raise HTTPException(500, "无法写入本机设置。") from None
            # Shared runtime settings and registry change only after every file is committed.
            for key, value in model_updates.items():
                setattr(rt.settings, key, value)
            if "fake_provider" in model_updates:
                rt.registry.force_fake = rt.settings.fake_provider
            return settings_view()
        finally:
            if candidate is not None:
                await candidate.aclose()

    @app.post("/api/settings/test-llm")
    async def test_llm_connection(request: Request) -> dict[str, Any]:
        _local_settings_request(request)
        started = perf_counter()
        public_model = ""
        ok = False
        try:
            async with timeout(10):
                try:
                    body = await request.body()
                    probe = LLMConnectionRequest.model_validate_json(body) if body else LLMConnectionRequest()
                except ValueError:
                    raise HTTPException(422, "连接测试参数不正确；输出上限须为 1–64。") from None

                saved_endpoint = rt.settings.llm_base_url.strip()
                endpoint = probe.base_url or saved_endpoint
                endpoint_origin = _llm_endpoint_origin(endpoint)
                if endpoint_origin is None or (endpoint and not _public_base_url(endpoint)):
                    raise HTTPException(422, "模型服务地址须为 HTTP(S) URL，不能包含凭据、查询或片段。")
                endpoint = endpoint.rstrip("/")
                if endpoint == _ANTHROPIC_URL + "/v1":
                    endpoint = _ANTHROPIC_URL
                model = probe.model or rt.settings.llm_model.strip()
                if not model:
                    raise HTTPException(422, "请输入要测试的模型名称。")

                draft_key = probe.api_key.get_secret_value().strip() if probe.api_key else ""
                llm_key = rt.settings.llm_api_key.get_secret_value().strip()
                anthropic_key = rt.settings.anthropic_api_key.get_secret_value().strip()
                anthropic_path = urlsplit(endpoint).path.endswith("/anthropic")
                provider_kind = probe.provider_kind
                if not provider_kind:
                    # Match the registry: compatibility path, Claude with a native key, then the available key.
                    use_anthropic = anthropic_path or endpoint.rstrip("/") == _ANTHROPIC_URL or (
                        not endpoint and anthropic_key and (model.startswith("claude") or not (draft_key or llm_key))
                    )
                    provider_kind = "anthropic" if use_anthropic else "openai_compat"

                custom_anthropic_endpoint = anthropic_path or (
                    probe.provider_kind == "anthropic" and endpoint and endpoint != _ANTHROPIC_URL
                )
                if provider_kind == "anthropic" and not custom_anthropic_endpoint:
                    endpoint = _ANTHROPIC_URL
                    api_key = draft_key or anthropic_key
                else:
                    if not draft_key and llm_key and endpoint_origin != _llm_endpoint_origin(saved_endpoint):
                        raise HTTPException(422, "模型服务地址已更换，请填写新服务的 API Key 后再测试。")
                    api_key = draft_key or llm_key
                if not api_key:
                    raise HTTPException(422, "请填写该模型服务的 API Key。")

                minimax_key = rt.settings.minimax_api_key.get_secret_value().strip()
                public_model = model
                for secret in sorted((draft_key, llm_key, anthropic_key, minimax_key), key=len, reverse=True):
                    if secret:
                        public_model = public_model.replace(secret, "•••")
                try:
                    await _run_llm_probe(provider_kind, endpoint, model, api_key, probe.max_tokens)
                    ok = True
                    message = "连接成功。"
                except TimeoutError:
                    message = "连接测试超时，请检查服务地址和网络。"
                except (AnthropicStatusError, OpenAIStatusError) as exc:
                    status = exc.status_code
                    hint = {401: "请核对 API Key", 403: "请检查模型访问权限", 404: "请核对服务地址和模型名称",
                            429: "请求受限，请检查额度或稍后再试"}.get(status, "请检查服务端状态")
                    message = f"模型服务返回 HTTP {status}，{hint}。"
                except Exception:
                    # Provider errors may contain raw upstream headers or bodies.
                    message = "连接失败，请检查服务地址、模型名称和 API Key。"
        except TimeoutError:
            message = "连接测试超时，请检查服务地址和网络。"

        return {
            "ok": ok,
            "latency_ms": int((perf_counter() - started) * 1000),
            "model": public_model,
            "message": message,
        }

    # -------- Course Intake --------
    @app.post("/api/courses/intake")
    async def new_course_intake() -> dict[str, Any]:
        course_id = workspace.new_course()
        return {"course_id": course_id, "opening": OPENING, "view": workspace.view(course_id)}

    @app.get("/api/courses/intake/{course_id}")
    async def get_course_intake(course_id: str) -> dict[str, Any]:
        try:
            return workspace.view(course_id)
        except CourseNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/courses/intake/{course_id}/messages")
    async def send_course_intake_message(course_id: str, req: SubmitTurnRequest) -> dict[str, Any]:
        if not req.message.strip():
            raise HTTPException(422, "请先写下想说的内容。")
        try:
            await workspace.send(course_id, req.message, intake_only=True)
        except CourseNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except CourseStateError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ProviderConfigError as exc:
            raise HTTPException(503, str(exc)) from exc
        except IntakeDecisionError:
            # The learner's message and recovery state are already saved in this draft.
            pass
        view = workspace.view(course_id)
        return {"view": view, "decision": view["decision"]}

    @app.post("/api/courses/intake/{course_id}/confirm")
    async def confirm_course_intake(course_id: str, req: IntakeConfirmation) -> dict[str, Any]:
        try:
            workspace.confirm_intake(course_id, req)
            return workspace.view(course_id)
        except CourseNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except CourseStateError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/courses/intake/{course_id}/prepare")
    async def prepare_course_intake(course_id: str, req: PrepareIntakeRequest | None = None) -> dict[str, Any]:
        prefs = read_preferences()
        try:
            session_id = await workspace.prepare(
                course_id, persona_id=req.persona_id if req else prefs.default_persona_id,
                scene_id=req.scene_id if req else prefs.default_scene_id,
            )
        except PresentationChoiceError as exc:
            raise HTTPException(422, str(exc)) from exc
        except CourseNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except CourseStateError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ResearchUnavailableError, ProviderConfigError) as exc:
            raise HTTPException(503, str(exc)) from exc
        except BlueprintCompilationError as exc:
            raise HTTPException(502, str(exc)) from exc
        session, blueprint = rt.get_session(session_id)
        return {"session_id": session_id, "session": learner_session(session),
                "blueprint": learner_blueprint(blueprint)}

    # -------- Sessions & Turns --------
    @app.post("/api/sessions")
    async def create_session(req: CreateSessionRequest) -> dict[str, Any]:
        try:
            session, blueprint = await rt.create_session(**req.model_dump())
        except (PresentationChoiceError, ValidationError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except BlueprintCompilationError as exc:
            raise HTTPException(502, str(exc)) from exc
        plan = rt.sqlite_store.get_course_plan(blueprint.plan_id)
        return {"session": learner_session(session), "blueprint": learner_blueprint(blueprint),
                "course_plan": learner_course_plan(plan) if plan else None}

    @app.post("/api/sessions/practice")
    async def practice_session(req: CreatePracticeRequest) -> dict[str, Any]:
        try:
            session, blueprint, problem = await rt.create_practice_session(**req.model_dump())
        except SessionNotFoundError as exc:
            raise HTTPException(404, "找不到来源课堂。") from exc
        except (LessonProgressError, PresentationChoiceError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except PracticeProtocolError as exc:
            raise HTTPException(502, str(exc)) from exc
        return {"session": learner_session(session), "blueprint": learner_blueprint(blueprint), "problem": problem}

    @app.post("/api/sessions/{session_id}/next-lesson")
    async def next_lesson(session_id: str) -> dict[str, Any]:
        try:
            session, blueprint, plan = await rt.create_next_lesson(session_id)
        except SessionNotFoundError as exc:
            raise HTTPException(404, "找不到来源课堂。") from exc
        except (LessonProgressError, CoursePlanExhaustedError) as exc:
            raise HTTPException(409, str(exc)) from exc
        except BlueprintCompilationError as exc:
            raise HTTPException(502, str(exc)) from exc
        view = learner_blueprint(blueprint)
        return {"session": learner_session(session), "blueprint": view,
                "adaptation_diff": view["adaptation_diff"], "course_plan": learner_course_plan(plan)}

    @app.get("/api/sessions/{session_id}/homework-pack")
    async def homework(session_id: str) -> dict[str, Any]:
        try:
            return await rt.generate_homework_pack(session_id)
        except LessonProgressError as exc:
            raise HTTPException(409, str(exc)) from exc
        except SessionNotFoundError as exc:
            raise HTTPException(404, "找不到课堂。") from exc
        except PracticeProtocolError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.get("/api/sessions")
    async def list_sessions() -> dict[str, Any]:
        sessions = rt.sqlite_store.list_sessions()
        return {"sessions": [learner_session(session) for session in sessions]}

    @app.get("/api/sessions/{session_id}")
    async def get_session(session_id: str) -> dict[str, Any]:
        try:
            session, blueprint = rt.get_session(session_id)
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
        messages = rt.jsonl_store.read_messages(session_id)
        side_chats = rt.jsonl_store.read_side_chats(session_id)
        view = project_view(
            session=session,
            blueprint=blueprint,
            messages=messages,
            side_chats=side_chats,
        )
        if session.kind == "practice":
            view["problem"] = rt.practitioner.active_problem(session)
        elif blueprint.plan_id:
            plan = rt.sqlite_store.get_course_plan(blueprint.plan_id)
            view["course_plan"] = learner_course_plan(plan) if plan else None
        learner = rt.sqlite_store.get_full_learner_state(session.learner_id, create_if_missing=False)
        view["active_profile"] = active_profile_factors(learner, session.topic)
        view["teaching_telemetry"] = teaching_roadmap_telemetry(
            session, blueprint, rt.kb_loader, rt._teaching_directive(session, blueprint) if session.kind == "teaching" else None,
        )
        view["usage"] = rt.sqlite_store.get_session_usage_summary(session_id)
        return view

    @app.patch("/api/sessions/{session_id}/mode")
    async def update_mode(session_id: str, req: ControlModeRequest) -> dict[str, Any]:
        try:
            updated = rt.update_control_mode(session_id, req.control_mode)
            return {"session": learner_session(updated)}
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")

    @app.post("/api/sessions/{session_id}/turns", status_code=202)
    async def submit_turn(session_id: str, req: SubmitTurnRequest) -> dict[str, Any]:
        try:
            turn_id = await rt.submit_turn(session_id, req.message)
            return {"session_id": session_id, "turn_id": turn_id, "status": "accepted"}
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
        except SessionBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.get("/api/sessions/{session_id}/stream")
    async def stream_session(
        session_id: str,
        after_seq: int = Query(default=0, ge=0),
        stop_on_terminal: bool = Query(default=True),
        include_internal: bool = Query(default=False),
    ) -> StreamingResponse:
        try:
            rt.get_session(session_id)
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")

        return _SSEStreamResponse(rt.subscribe_stream(
            session_id, after_seq=after_seq, stop_on_terminal=stop_on_terminal, include_internal=include_internal,
        ))

    @app.post("/api/sessions/{session_id}/abort")
    async def abort_turn(session_id: str) -> dict[str, Any]:
        aborted = await rt.abort_turn(session_id)
        return {"session_id": session_id, "aborted": aborted}

    # -------- Non-Blocking Side Questions --------
    @app.post("/api/sessions/{session_id}/side-chats")
    async def create_side_chat(session_id: str, req: SideChatRequest) -> dict[str, Any]:
        try:
            ex = await rt.ask_side_question(
                session_id,
                req.question,
                selected_quote=req.selected_quote,
                anchor_message_id=req.anchor_message_id,
            )
            return {"exchange": {**ex.model_dump(mode="json"), "answer": sanitize_user_text(ex.answer)}}
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
        except LessonProgressError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/sessions/{session_id}/side-chats")
    async def list_side_chats(session_id: str) -> dict[str, Any]:
        try:
            rt.get_session(session_id)
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
        items = rt.jsonl_store.read_side_chats(session_id)
        return {"side_chats": [{**s.model_dump(mode="json"), "answer": sanitize_user_text(s.answer)} for s in items]}

    # -------- Post-Session Assessment, Memory Consolidation & Compaction --------
    def public_job(job: JobRecord | None) -> dict[str, Any] | None:
        if job is None:
            return None
        data = job.model_dump(mode="json")
        if job.error:
            # Old job errors may include provider payloads and raw schema diagnostics.
            if job.error == RATE_LIMIT_MESSAGE or "Error code: 429" in job.error:
                data["error"] = RATE_LIMIT_MESSAGE
            elif "输出上限" in job.error:
                data["error"] = "模型输出达到长度上限，未生成完整结果。请提高输出上限后重试。"
            elif job.job_type == "assess":
                data["error"] = "本次评估未完成，没有生成新报告。请重试。"
            else:
                data["error"] = "本次学习记忆未更新，请稍后重试。"
        return data

    @app.post("/api/sessions/{session_id}/assess")
    async def assess_session(session_id: str, wait: bool = Query(default=False)) -> dict[str, Any]:
        try:
            rt.get_session(session_id)
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
        try:
            j_assess, j_mem = await rt.run_assessment_and_memory(session_id)
        except LessonProgressError as exc:
            raise HTTPException(409, str(exc)) from exc
        if wait:
            j_assess = await rt.jobs.await_job(j_assess.job_id) or j_assess
            j_mem = await rt.jobs.await_job(j_mem.job_id) or j_mem
        return {
            "assessment_job": public_job(j_assess),
            "memory_job": public_job(j_mem),
        }

    @app.get("/api/sessions/{session_id}/reports")
    async def list_reports(session_id: str) -> dict[str, Any]:
        reports = rt.sqlite_store.list_assessment_reports(session_id)
        latest, last_answer = rt.lesson_jobs(session_id)

        def current(kind: str) -> bool:
            job = latest.get(kind)
            return job is not None and last_answer is not None and job.created_at >= last_answer

        return {"reports": [r.model_dump(mode="json") for r in reports],
                "assessment_current": current("assess"), "memory_current": current("consolidate_memory"),
                "assessment_job": public_job(latest.get("assess")),
                "memory_job": public_job(latest.get("consolidate_memory"))}

    @app.post("/api/sessions/{session_id}/compact")
    async def compact_session(session_id: str) -> dict[str, Any]:
        try:
            cid = await rt.force_compact(session_id)
            return {"session_id": session_id, "compaction_id": cid}
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
        except SessionBusyError as exc:
            raise HTTPException(409, str(exc)) from None
        except ProviderConfigError as exc:
            raise HTTPException(422, str(exc)) from None

    # -------- 4-Layer Transparent Learner Memory --------
    @app.post("/api/learners/{learner_id}/history/search", dependencies=[Depends(_local_settings_request)])
    async def search_history(learner_id: str, query: RecallQuery) -> dict[str, Any]:
        with rt.local_data_operation():
            matches = await asyncio.to_thread(
                recall_lessons, rt.sqlite_store, rt.jsonl_store, learner_id, query.model_dump(), limit=6,
            )
        return {"matches": matches}

    @app.get("/api/learners/{learner_id}/reviews/due")
    async def due_reviews(learner_id: str, topic: str = "", limit: int = Query(3, ge=1)) -> dict[str, Any]:
        reviews = rt.sqlite_store.list_due_reviews(learner_id, topic=topic, limit=limit)
        return {"reviews": [concept.model_dump(mode="json") for concept in reviews]}

    @app.get("/api/learners/{learner_id}/memory")
    async def get_learner_memory(learner_id: str) -> dict[str, Any]:
        state = rt.sqlite_store.get_full_learner_state(learner_id, create_if_missing=False)
        return learner_memory(state)

    @app.patch("/api/learners/{learner_id}/memory/profile")
    async def update_learner_profile(learner_id: str, req: UpdateProfileRequest) -> dict[str, Any]:
        patch = {k: v for k, v in req.model_dump().items() if v is not None}
        try:
            updated = rt.sqlite_store.update_profile(learner_id, patch)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_input=False)[0]["msg"]) from exc
        return {"profile": learner_portrait(updated)}

    @app.post("/api/learners/{learner_id}/memory/insights")
    async def add_learner_insight(learner_id: str, req: CreateInsightRequest) -> dict[str, Any]:
        ins = rt.sqlite_store.add_user_insight(
            learner_id,
            category=req.category,
            summary=req.summary,
            evidence_quote=req.evidence_quote,
            confidence=req.confidence,
            pinned=req.pinned,
            user_edited=True,
        )
        return {"insight": learner_insight(ins)}

    @app.patch("/api/learners/{learner_id}/memory/insights/{insight_id}")
    async def patch_learner_insight(
        learner_id: str, insight_id: str, req: UpdateInsightRequest
    ) -> dict[str, Any]:
        updated = rt.sqlite_store.update_user_insight(
            learner_id, insight_id, summary=req.summary, pinned=req.pinned
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Insight not found")
        return {"insight": learner_insight(updated)}

    @app.delete("/api/learners/{learner_id}/memory/insights/{insight_id}")
    async def delete_learner_insight(learner_id: str, insight_id: str) -> dict[str, Any]:
        ok = rt.sqlite_store.delete_user_insight(learner_id, insight_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Insight not found")
        return {"deleted": True, "insight_id": insight_id}

    # -------- First-run onboarding & data reset --------
    def _onboarding_status(profile: Any) -> str:
        if profile.onboarding_completed_at:
            return "completed"
        return "skipped" if profile.onboarding_skipped_at else "pending"

    @app.get("/api/learners/{learner_id}/onboarding")
    async def get_onboarding(learner_id: str) -> dict[str, Any]:
        profile = rt.sqlite_store.get_full_learner_state(learner_id, create_if_missing=False).profile
        return {"status": _onboarding_status(profile), "profile": profile.model_dump(mode="json")}

    @app.post("/api/learners/{learner_id}/onboarding")
    async def submit_onboarding(learner_id: str, answers: OnboardingAnswers) -> dict[str, Any]:
        current = rt.sqlite_store.get_or_create_learner(learner_id)
        try:
            updated = rt.sqlite_store.update_profile(learner_id, profile_patch(answers, current))
        except OnboardingLimitError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_input=False)[0]["msg"]) from exc
        return {"status": "completed", "profile": updated.model_dump(mode="json")}

    @app.post("/api/learners/{learner_id}/onboarding/skip")
    async def skip_onboarding(learner_id: str) -> dict[str, Any]:
        profile = rt.sqlite_store.get_or_create_learner(learner_id)
        if not profile.onboarding_completed_at:
            profile = rt.sqlite_store.update_profile(learner_id, {"onboarding_skipped_at": utc_now()})
        return {"status": _onboarding_status(profile), "profile": profile.model_dump(mode="json")}

    @app.post("/api/learners/{learner_id}/reset-data", dependencies=[Depends(_local_settings_request)])
    async def reset_learner_data(learner_id: str, req: ResetDataRequest) -> dict[str, Any]:
        if not req.confirm:
            raise HTTPException(400, "请先确认清除。")
        try:
            result = rt.reset_user_data(req.scope, learner_id)
        except DataResetError as exc:
            raise HTTPException(500, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return result

    @app.post("/api/sessions/{session_id}/research")
    async def research_session(session_id: str, req: CourseResearchRequest) -> dict[str, Any]:
        try:
            session, _ = rt.get_session(session_id)
            dossier = await rt.research_for_course(
                session_id, req.query, session.topic, prefer_academic=req.prefer_academic, max_sources=req.max_sources
            )
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail="Session not found")
        except ResearchUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return dossier.model_dump(mode="json")

    # -------- Tier 1 Grounding --------
    @app.post("/api/grounding/ingest", dependencies=[Depends(_local_settings_request)])
    async def ingest_grounding(req: GroundingIngestRequest) -> dict[str, Any]:
        try:
            with rt.local_data_operation():
                if req.file_path:
                    doc = await run_in_threadpool(rt.grounding.ingest_file, req.file_path, title=req.title)
                elif req.text:
                    doc = await run_in_threadpool(rt.grounding.ingest_text, title=req.title, text=req.text)
                else:
                    raise HTTPException(status_code=400, detail="Provide either text or file_path.")
            return {"doc_id": doc.doc_id, "title": doc.title, "chunk_count": len(doc.chunks)}
        except SensitivePathError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (PyPdfError, ValueError) as exc:
            raise HTTPException(422, "无法读取资料中的文字，请检查文件。") from exc

    @app.post("/api/grounding/upload", openapi_extra=_MULTIPART_UPLOAD_SCHEMA)
    async def upload_grounding(request: Request) -> dict[str, Any]:
        file, fields = await _read_grounding_upload(request)
        try:
            title = file.filename or ""
            suffix = Path(title).suffix.lower()
            if suffix not in _UPLOAD_EXTENSIONS:
                raise HTTPException(415, "请选择 PDF、Markdown 或 TXT 材料。")
            course_id, session_id = fields.get("course_id"), fields.get("session_id")
            if course_id and session_id and course_id != session_id:
                raise HTTPException(400, "只可绑定一门课程或课堂。")
            target_id = session_id or course_id
            target_workspace = workspace
            if session_id:
                session = rt.sqlite_store.get_session(session_id)
                if session is None:
                    raise HTTPException(404, "找不到课堂。")
                if session.learner_id != workspace.learner_id:
                    target_workspace = CourseWorkspace(rt, learner_id=session.learner_id)

            uploads_dir = rt.data_dir / "uploads"
            payload = await file.read()
        finally:
            await file.close()
        path = uploads_dir / f"{uuid4().hex}{suffix}"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        try:
            with rt.local_data_operation():
                await run_in_threadpool(path.write_bytes, payload)
                with target_workspace.material_target(target_id) if target_id else nullcontext() as bind:
                    doc = await run_in_threadpool(rt.grounding.ingest_file, path, title=title, require_text=True, managed=True)
                    if bind:
                        bind(doc)
        except CourseNotFoundError as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(404, str(exc)) from exc
        except CourseStateError as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(409, str(exc)) from exc
        except SensitivePathError as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(403, str(exc)) from exc
        except EmptyMaterialError as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(422, str(exc)) from exc
        except (PyPdfError, ValueError) as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(422, "无法读取资料中的文字，请检查文件。") from exc
        return {"doc_id": doc.doc_id, "title": doc.title, "chunk_count": len(doc.chunks)}

    @app.get("/api/grounding/{doc_id}")
    async def get_grounding(doc_id: str) -> dict[str, Any]:
        doc = rt.grounding.get_document(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
        return doc.model_dump(mode="json")

    # -------- Frontend Parallel Mock Stream --------
    @app.get("/api/mock/stream")
    async def mock_stream(delay_ms: int = Query(default=60, ge=0, le=1000)) -> StreamingResponse:
        return _SSEStreamResponse(stream_mock_paper_events(delay_sec=delay_ms / 1000.0))

    # Register the build and persona overrides after every API route.
    web_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "web"
    dist = web_root / "dist"
    public_assets = web_root / "public" / "assets"
    user_personas = rt.data_dir / "personas"

    @app.get("/assets/{path:path}", include_in_schema=False)
    async def web_asset(path: str) -> Response:
        if path.startswith("personas/"):
            persona_path = path.removeprefix("personas/")
            persona_id, _, relative = persona_path.partition("/")
            record = rt.persona_registry.get(persona_id)
            if record and record.source == "user":
                if relative not in record.files:
                    raise HTTPException(404, "Asset not found")
                return RedirectResponse(app.url_path_for("asset", persona_id=persona_id, relative=relative))
            suffix = Path(persona_path).suffix.lower()
            if not any(part.startswith(".") for part in Path(persona_path).parts) and suffix in (
                ".json", ".webp", ".png", ".jpg", ".jpeg", ".gif", ".avif", ".svg",
            ):
                override = _static_file(user_personas, persona_path)
                if override is not None:
                    return FileResponse(
                        override, headers={"Cache-Control": "no-cache", "Content-Security-Policy": "sandbox",
                                           "X-Content-Type-Options": "nosniff"},
                    )
        file = _static_file(public_assets, path) or _static_file(dist / "assets", path)
        if file is None:
            raise HTTPException(404, "Asset not found")
        return FileResponse(file)

    @app.get("/", include_in_schema=False)
    @app.get("/{path:path}", include_in_schema=False)
    async def workbench(path: str = "") -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "API route not found")
        index = dist / "index.html"
        if not index.is_file():
            raise HTTPException(404, "前端尚未构建，请在 web 目录运行 npm run build。")
        return FileResponse((_static_file(dist, path) if path else None) or index)

    return app


app: FastAPI


def __getattr__(name: str) -> FastAPI:
    """Load the default runtime when a server requests the legacy ASGI target."""
    if name == "app":
        from .asgi import app as default_app

        return default_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
