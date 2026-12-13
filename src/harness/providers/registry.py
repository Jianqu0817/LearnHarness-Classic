"""BYOK settings and provider registry for strong/cheap/vision model slots."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, PrivateAttr, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic_settings.sources import ENV_FILE_SENTINEL

from .anthropic_provider import AnthropicProvider
from .base import LLMProvider, ModelSlot, ProviderConfigError
from .fake_provider import FakeLLMProvider
from .openai_compat import OpenAICompatProvider


# Reference uncached text rates (input, output) in USD/MTok. Provider, region and
# context tiers can differ; a configured model price always overrides these.
_MODEL_PRICES_USD_PER_MTOK = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o-mini-2024-07-18": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-mini-2025-04-14": (0.40, 1.60),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    # https://api-docs.deepseek.com/quick_start/pricing/ (peak, cache miss)
    "deepseek-flash": (0.30, 1.20),
    "deepseek-v4-flash": (0.30, 1.20),
    "deepseek-v4-pro": (1.32, 3.96),
    # Retired aliases use their historical V4-Flash rate.
    "deepseek-chat": (0.14, 0.28),
    "deepseek-reasoner": (0.14, 0.28),
    # https://docs.z.ai/guides/overview/pricing
    "glm-5.4": (1.40, 4.40),
    "glm-5.3": (1.40, 4.40),
    "glm-5.3-flash": (0.15, 0.50),
    # BigModel reference: CNY 5/MTok for input and output, roughly 7 CNY/USD.
    "glm-4-plus": (0.71, 0.71),
    # https://www.alibabacloud.com/help/en/model-studio/model-pricing (Singapore, non-thinking)
    "qwen-max": (1.60, 6.40),
    "qwen-plus": (0.40, 1.20),
    # Gemini 2.5 legacy text rates (Pro up to 200K input tokens).
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
}


def default_dotenv_path(data_dir: Path) -> Path:
    if getattr(sys, "frozen", False):
        data_env = data_dir / ".env"
        # Preserve the shipped desktop launcher's existing workbench configuration.
        legacy_env = data_dir.parent / ".env"
        return legacy_env if not data_env.is_file() and legacy_env.is_file() else data_env
    cwd_env = Path.cwd() / ".env"
    return cwd_env if cwd_env.is_file() else Path(__file__).resolve().parents[3] / ".env"


def _check_window(value: int) -> int:
    if value and not 4096 <= value <= 10_000_000:
        raise ValueError("模型总窗口需为 4096–10000000，填 0 表示自动。")
    return value


ContextWindow = Annotated[int, AfterValidator(_check_window)]


class HarnessSettings(BaseSettings):
    """Loads configuration from environment / .env without leaking secrets."""

    model_config = SettingsConfigDict(env_file_encoding="utf-8", extra="ignore")
    _dotenv_path: Path = PrivateAttr()

    llm_base_url: str = ""
    llm_api_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    llm_model: str = "gpt-4o-mini"
    llm_context_window: ContextWindow = 0
    llm_strong_model: str = ""
    llm_cheap_model: str = ""
    llm_vision_model: str = ""
    # .env example: LH_MODEL_PRICES_USD_PER_MTOK='{"gpt-4o-mini":[0.15,0.60]}'
    lh_model_prices_usd_per_mtok: dict[str, tuple[float, float]] = {}
    anthropic_api_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    lh_anthropic_max_tokens: int = 2048
    minimax_api_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    minimax_group_id: str = ""
    minimax_base_url: str = "https://api.minimaxi.com"
    minimax_tts_model: str = "speech-2.8-turbo"
    minimax_voice_id: str = ""
    minimax_persona_voice_ids: dict[str, str] = Field(default_factory=dict)
    lh_data_dir: str = ".learnharness_data"
    lh_worker_concurrency: int = 8
    fake_provider: bool = False
    mock_mode: bool = True

    def __init__(
        self, _env_file: str | Path | Sequence[str | Path] | None = ENV_FILE_SENTINEL, **values: Any,
    ) -> None:
        data_dir = Path(values.get("lh_data_dir", os.getenv("LH_DATA_DIR", ".learnharness_data"))).resolve()
        default_path = default_dotenv_path(data_dir)
        if _env_file is ENV_FILE_SENTINEL:
            paths = (default_path,)
        elif isinstance(_env_file, (str, os.PathLike)):
            paths = (Path(_env_file).resolve(),)
        else:
            paths = tuple(Path(path).resolve() for path in (_env_file or ()))
        super().__init__(_env_file=paths or None, **values)
        self._dotenv_path = paths[-1] if paths else default_path

    @property
    def dotenv_path(self) -> Path:
        """Write settings back to the resolved startup file (the last configured overlay)."""
        return self._dotenv_path

    @property
    def data_dir(self) -> Path:
        return Path(self.lh_data_dir)


class ProviderRegistry:
    """Resolves model names and LLMProvider instances per slot (no silent fallback)."""

    def __init__(self, settings: HarnessSettings | None = None, *, force_fake: bool = False) -> None:
        self.settings = settings or HarnessSettings()
        self.force_fake = force_fake or self.settings.fake_provider
        self._fake = FakeLLMProvider()
        self._clients: dict[
            tuple[type, str | None, str, int | None, str | None],
            AnthropicProvider | OpenAICompatProvider,
        ] = {}

    async def aclose(self) -> None:
        clients = tuple(self._clients.values())
        self._clients.clear()
        await asyncio.gather(*(provider.aclose() for provider in clients))

    def _cached_provider(
        self, provider_class: type[AnthropicProvider] | type[OpenAICompatProvider],
        *, key: str, endpoint: str | None, max_tokens: int | None = None,
        blueprint_effort: str | None = None,
    ) -> LLMProvider:
        cache_key = (provider_class, endpoint, sha256(key.encode()).hexdigest(), max_tokens, blueprint_effort)
        if cache_key not in self._clients:
            if provider_class is AnthropicProvider:
                self._clients[cache_key] = provider_class(
                    api_key=key, base_url=endpoint, max_tokens=max_tokens, blueprint_effort=blueprint_effort,
                )
            else:
                self._clients[cache_key] = provider_class(api_key=key, base_url=endpoint)
        client = self._clients[cache_key]
        client.context_window = self.settings.llm_context_window
        return client

    def estimate_cost_usd(self, model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
        """Estimate uncached text usage at the configured input and output rates."""
        prices = self.settings.lh_model_prices_usd_per_mtok.get(
            model_name, _MODEL_PRICES_USD_PER_MTOK.get(model_name)
        )
        if prices is None:
            return 0.0
        input_price, output_price = prices
        return (prompt_tokens * input_price + completion_tokens * output_price) / 1_000_000

    def resolve_model_name(self, slot: ModelSlot = ModelSlot.STRONG, *, fast: bool = False) -> str:
        if self.force_fake:
            return f"fake-{slot.value}"
        if slot == ModelSlot.STRONG and not fast and self.settings.llm_strong_model:
            return self.settings.llm_strong_model
        if slot == ModelSlot.CHEAP and self.settings.llm_cheap_model:
            return self.settings.llm_cheap_model
        if slot == ModelSlot.VISION and self.settings.llm_vision_model:
            return self.settings.llm_vision_model
        if self.settings.llm_model:
            return self.settings.llm_model
        raise ProviderConfigError(f"No model configured for slot '{slot.value}'. Set LLM_MODEL in .env.")

    def get_provider(self, slot: ModelSlot = ModelSlot.STRONG) -> tuple[LLMProvider, str]:
        if self.force_fake:
            self._fake.context_window = self.settings.llm_context_window
            return self._fake, f"fake-{slot.value}"

        return self._provider_for(self.resolve_model_name(slot))

    def get_planning_provider(self, slot: ModelSlot = ModelSlot.STRONG) -> tuple[LLMProvider, str]:
        """Reserve the configured output budget for structured content on supported GLM endpoints."""
        model = self.resolve_model_name(slot)
        if self._supports_glm_effort(model):
            return self._provider_for(model, blueprint_effort="low")
        return self.get_provider(slot)

    def _supports_glm_effort(self, model: str) -> bool:
        endpoint = urlsplit(self.settings.llm_base_url.rstrip("/"))
        return (endpoint.hostname in {"api.z.ai", "open.bigmodel.cn"} and endpoint.path.endswith("/anthropic")
                and model.lower() in {"glm-5.4", "glm-5.3", "glm-5.3-flash"})

    get_blueprint_provider = get_planning_provider

    def get_fast_provider(self) -> tuple[LLMProvider, str]:
        """Use the default model for live teaching, even when planning uses a strong override."""
        if self.force_fake:
            return self.get_provider(ModelSlot.STRONG)
        model = self.resolve_model_name(fast=True)
        # Live GLM teaching shares its output budget between reasoning and the answer.
        effort = "low" if self._supports_glm_effort(model) else None
        return self._provider_for(model, blueprint_effort=effort)

    def _provider_for(self, model_name: str, *, blueprint_effort: str | None = None) -> tuple[LLMProvider, str]:
        endpoint = self.settings.llm_base_url.rstrip("/")
        if urlsplit(endpoint).path.endswith("/anthropic"):
            # Only send the explicitly configured endpoint key to a third-party host.
            if not self.settings.llm_api_key:
                raise ProviderConfigError("Set LLM_API_KEY for this Anthropic-compatible endpoint.")
            return self._cached_provider(
                AnthropicProvider, key=self.settings.llm_api_key.get_secret_value(), endpoint=endpoint,
                max_tokens=self.settings.lh_anthropic_max_tokens, blueprint_effort=blueprint_effort,
            ), model_name

        if endpoint in ("https://api.anthropic.com", "https://api.anthropic.com/v1") or (
            not endpoint and model_name.startswith("claude") and self.settings.anthropic_api_key
        ):
            if not self.settings.anthropic_api_key:
                raise ProviderConfigError("请填写 Anthropic 官方 API Key。")
            return self._cached_provider(
                AnthropicProvider, key=self.settings.anthropic_api_key.get_secret_value(),
                endpoint="https://api.anthropic.com", max_tokens=self.settings.lh_anthropic_max_tokens,
            ), model_name

        if self.settings.llm_api_key:
            return self._cached_provider(
                OpenAICompatProvider, key=self.settings.llm_api_key.get_secret_value(), endpoint=endpoint or None,
            ), model_name

        if not endpoint and self.settings.anthropic_api_key:
            return self._cached_provider(
                AnthropicProvider, key=self.settings.anthropic_api_key.get_secret_value(),
                endpoint="https://api.anthropic.com", max_tokens=self.settings.lh_anthropic_max_tokens,
            ), model_name

        raise ProviderConfigError(
            "Missing LLM credentials. Configure LLM_API_KEY (or ANTHROPIC_API_KEY) in .env, or pass --fake / FAKE_PROVIDER=true."
        )
