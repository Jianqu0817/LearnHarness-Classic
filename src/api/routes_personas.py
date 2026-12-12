"""Local persona workshop and the read-only allowlist of registered avatar assets."""

from __future__ import annotations

import re
from collections.abc import Callable
from email import policy
from email.parser import BytesParser
from ipaddress import ip_address
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from ..grounding.image_gen import EXPRESSION_LABELS, ManualPromptOnlyProvider
from ..grounding.persona_registry import MAX_UPLOAD_BYTES, PersonaConflict, PersonaDraft, PersonaError, PersonaRegistry

if TYPE_CHECKING:
    from ..harness.runtime import LearningHarnessRuntime


def _local_workshop(request: Request) -> None:
    origin = request.headers.get("origin")
    try:
        is_loopback = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        is_loopback = False
    if not is_loopback or request.url.hostname not in ("localhost", "127.0.0.1", "::1") or (
        origin is not None and not re.fullmatch(r"https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?", origin)
    ):
        raise HTTPException(403, "请从本机工作台管理角色。")


_Upload = tuple[str, bytes]


async def _read_import(request: Request) -> tuple[
    PersonaDraft, bytes | None, dict[str, _Upload], _Upload | None, _Upload | None,
]:
    content_type = request.headers.get("content-type", "")
    if content_type.split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(415, "角色导入需要 multipart/form-data。")
    prefix = f"Content-Type: {content_type}\r\n\r\n".encode("latin-1")
    body = bytearray(prefix)
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_UPLOAD_BYTES + len(prefix):
            raise HTTPException(413, "角色上传不得超过 32 MiB。")
        body.extend(chunk)
    multipart = BytesParser(policy=policy.default).parsebytes(body)
    if not multipart.is_multipart() or multipart.defects:
        raise HTTPException(400, "角色上传表单格式不正确。")

    draft = PersonaDraft()
    zip_data = None
    images = {}
    model = None
    portrait = None
    seen = set()
    for part in multipart.iter_parts():
        field = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        payload = part.get_payload(decode=True)
        if field is None or field in seen or part.get_content_disposition() != "form-data" or payload is None:
            raise HTTPException(400, "角色上传表单字段无效或重复。")
        seen.add(field)
        if field == "metadata" and filename is None:
            if len(payload) > 64 * 1024:
                raise HTTPException(413, "角色设定太长。")
            try:
                draft = PersonaDraft.model_validate_json(payload)
            except ValidationError as error:
                invalid = error.errors()[0]["loc"]
                label = {"id": "角色 ID", "name": "角色名称", "style_prompt": "角色设定",
                         "description": "一句话简介", "catchphrase": "口头禅",
                         "forbidden_words": "禁用词", "minimax_voice_id": "MiniMax 音色 ID"}
                field_label = label.get(invalid[0], "角色设定") if invalid else "角色设定"
                raise HTTPException(422, f"请检查「{field_label}」的长度或格式。") from error
        elif field == "archive" and filename and filename.lower().endswith(".zip"):
            zip_data = payload
        elif field == "model" and filename and filename.lower().endswith(".inp"):
            model = (filename, payload)
        elif field == "portrait" and filename:
            portrait = (filename, payload)
        elif field in EXPRESSION_LABELS and filename:
            images[field] = (filename, payload)
        else:
            raise HTTPException(400, "角色上传包含无法识别的文件或字段。")
    return draft, zip_data, images, model, portrait


def create_personas_router(
    rt: LearningHarnessRuntime, *, local_guard: Callable[[Request], None] = _local_workshop,
) -> APIRouter:
    registry = PersonaRegistry(rt.data_dir)
    router = APIRouter(prefix="/api/personas", tags=["personas"])
    workshop = APIRouter(prefix="/workshop", dependencies=[Depends(local_guard)])

    @workshop.get("")
    def details() -> dict:
        return {"personas": registry.workshop(), "expressions": EXPRESSION_LABELS,
                "prompt_template": ManualPromptOnlyProvider().generate_sprites("{{name}}", "{{appearance}}")}

    @workshop.post("/preview")
    async def preview_package(request: Request) -> dict:
        draft, zip_data, images, model, portrait = await _read_import(request)
        if images:
            raise HTTPException(422, "请上传一份 .inp 模型或角色 ZIP 以预览。")
        try:
            return await run_in_threadpool(registry.preview_package, draft, zip_data=zip_data, model=model, portrait=portrait)
        except PersonaError as error:
            raise HTTPException(422, str(error)) from error

    @workshop.post("/import", status_code=201)
    async def import_persona(request: Request) -> dict:
        draft, zip_data, images, model, portrait = await _read_import(request)
        try:
            record = await run_in_threadpool(
                registry.import_package, draft, zip_data=zip_data, images=images or None, model=model, portrait=portrait,
            )
        except PersonaConflict as error:
            raise HTTPException(409, str(error)) from error
        except PersonaError as error:
            raise HTTPException(422, str(error)) from error
        return {"persona": registry.workshop_entry(record)}

    @workshop.delete("/{persona_id}")
    def delete_persona(persona_id: str) -> dict:
        try:
            registry.delete(persona_id)
        except PersonaConflict as error:
            raise HTTPException(403, str(error)) from error
        except FileNotFoundError as error:
            raise HTTPException(404, "找不到可删除的本机角色。") from error
        return {"deleted": persona_id}

    @router.get("/assets/{persona_id}/{relative:path}", include_in_schema=False, response_model=None)
    def asset(persona_id: str, relative: str) -> FileResponse | JSONResponse:
        record = registry.get(persona_id)
        if record is None:
            raise HTTPException(404, "未找到角色资源。")
        headers = {
            "Cache-Control": "no-store", "Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff",
        }
        if relative == "character.json":
            return JSONResponse(record.render_manifest(), headers=headers)
        try:
            file, media_type = registry.asset(record, relative)
        except (OSError, PersonaError) as error:
            raise HTTPException(404, "未找到角色资源。") from error
        return FileResponse(file, media_type=media_type, headers=headers)

    router.include_router(workshop)
    return router
