"""BYOK settings and provider registry for strong/cheap/vision model slots."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .anthropic_provider import AnthropicProvider
from .base import LLMProvider, ModelSlot, ProviderConfigError
from .fake_provider import FakeLLMProvider
from .openai_compat import OpenAICompatProvider


# Standard, uncached text rates: (input, output) USD per million tokens.
_MODEL_PRICES_USD_PER_MTOK = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o-mini-2024-07-18": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-mini-2025-04-14": (0.40, 1.60),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),
}


class HarnessSettings(BaseSettings):
    """Loads configuration from environment / .env without leaking secrets."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    llm_base_url: str = ""
    llm_api_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    llm_model: str = "gpt-4o-mini"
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

    @property
    def data_dir(self) -> Path:
        return Path(self.lh_data_dir)


class ProviderRegistry:
    """Resolves model names and LLMProvider instances per slot (no silent fallback)."""

    def __init__(self, settings: HarnessSettings | None = None, *, force_fake: bool = False) -> None:
        self.settings = settings or HarnessSettings()
        self.force_fake = force_fake or self.settings.fake_provider
        self._fake = FakeLLMProvider()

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
            return self._fake, f"fake-{slot.value}"

        return self._provider_for(self.resolve_model_name(slot))

    def get_blueprint_provider(self) -> tuple[LLMProvider, str]:
        """Compile a confirmed brief without spending the reply on GLM's default maximum reasoning."""
        model = self.resolve_model_name(ModelSlot.STRONG)
        endpoint = urlsplit(self.settings.llm_base_url.rstrip("/"))
        if (endpoint.hostname == "api.z.ai" and endpoint.path.endswith("/anthropic")
                and model.lower() in {"glm-5.4", "glm-5.3", "glm-5.3-flash"}):
            return self._provider_for(model, blueprint_effort="low")
        return self.get_provider(ModelSlot.STRONG)

    def get_fast_provider(self) -> tuple[LLMProvider, str]:
        """Use the default model for live teaching, even when planning uses a strong override."""
        if self.force_fake:
            return self.get_provider(ModelSlot.STRONG)
        return self._provider_for(self.resolve_model_name(fast=True))

    def _provider_for(self, model_name: str, *, blueprint_effort: str | None = None) -> tuple[LLMProvider, str]:
        endpoint = self.settings.llm_base_url.rstrip("/")
        if urlsplit(endpoint).path.endswith("/anthropic"):
            # Only send the explicitly configured endpoint key to a third-party host.
            if not self.settings.llm_api_key:
                raise ProviderConfigError("Set LLM_API_KEY for this Anthropic-compatible endpoint.")
            return AnthropicProvider(
                api_key=self.settings.llm_api_key.get_secret_value(), base_url=endpoint,
                max_tokens=self.settings.lh_anthropic_max_tokens, blueprint_effort=blueprint_effort,
            ), model_name

        if endpoint in ("https://api.anthropic.com", "https://api.anthropic.com/v1") or (
            not endpoint and model_name.startswith("claude") and self.settings.anthropic_api_key
        ):
            if not self.settings.anthropic_api_key:
                raise ProviderConfigError("请填写 Anthropic 官方 API Key。")
            return (
                AnthropicProvider(
                    api_key=self.settings.anthropic_api_key.get_secret_value(), base_url="https://api.anthropic.com", max_tokens=self.settings.lh_anthropic_max_tokens
                ),
                model_name,
            )

        if self.settings.llm_api_key:
            return (
                OpenAICompatProvider(
                    api_key=self.settings.llm_api_key.get_secret_value(),
                    base_url=self.settings.llm_base_url or None,
                ),
                model_name,
            )

        if not endpoint and self.settings.anthropic_api_key:
            return (
                AnthropicProvider(
                    api_key=self.settings.anthropic_api_key.get_secret_value(), base_url="https://api.anthropic.com", max_tokens=self.settings.lh_anthropic_max_tokens
                ),
                model_name,
            )

        raise ProviderConfigError(
            "Missing LLM credentials. Configure LLM_API_KEY (or ANTHROPIC_API_KEY) in .env, or pass --fake / FAKE_PROVIDER=true."
        )
