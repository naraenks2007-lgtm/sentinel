"""Centralized LLM Provider Gateway supporting Ollama (local), Groq, and OpenRouter."""

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.core.exceptions import ProviderUnavailableError

logger = logging.getLogger(__name__)
TModel = TypeVar("TModel", bound=BaseModel)


@dataclass
class LLMResult:
    content: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0


class LLMProviderAdapter(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResult: ...

    async def list_models(self) -> list[str]: ...


class OpenAICompatibleAdapter:
    """Shared HTTP client for OpenAI-compatible chat completion APIs (Groq & OpenRouter)."""

    def __init__(
        self,
        name: str,
        api_key: str | None,
        base_url: str,
        default_model: str,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.name = name
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.extra_headers = extra_headers or {}

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        headers.update(self.extra_headers)
        return headers

    async def list_models(self) -> list[str]:
        if not self.is_configured():
            return []
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.get(f"{self.base_url}/models", headers=self._headers())
            resp.raise_for_status()
            data = resp.json()
            return [m["id"] for m in data.get("data", []) if "id" in m]

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResult:
        if not self.is_configured():
            raise ProviderUnavailableError(f"Provider '{self.name}' is not configured.")

        payload: dict[str, Any] = {
            "model": self.default_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            start = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    resp = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._headers(),
                        json=payload,
                    )
                if resp.status_code in (400, 401, 403, 404):
                    raise ProviderUnavailableError(
                        f"Provider '{self.name}' returned HTTP {resp.status_code} (non-retryable)"
                    )
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", "1.5"))
                    if attempt < self.max_retries:
                        await asyncio.sleep(min(retry_after, 5.0))
                        continue
                if resp.status_code >= 500 and attempt < self.max_retries:
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue

                resp.raise_for_status()
                body = resp.json()
                latency_ms = int((time.perf_counter() - start) * 1000)
                choice = body["choices"][0]["message"]["content"]
                usage = body.get("usage", {})
                return LLMResult(
                    content=choice,
                    provider=self.name,
                    model=body.get("model", self.default_model),
                    prompt_tokens=int(usage.get("prompt_tokens", 0)),
                    completion_tokens=int(usage.get("completion_tokens", 0)),
                    total_tokens=int(usage.get("total_tokens", 0)),
                    latency_ms=latency_ms,
                )
            except ProviderUnavailableError:
                raise
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
                last_exc = exc
                logger.warning("LLM request failed on %s (attempt %s): %s", self.name, attempt + 1, exc)
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))

        raise ProviderUnavailableError(f"Provider '{self.name}' failed: {last_exc}")


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


class OllamaAdapter:
    """HTTP adapter for local Ollama (/api/chat) with thinking disabled for fast JSON output."""

    def __init__(
        self,
        *,
        enabled: bool,
        base_url: str,
        default_model: str,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.name = "ollama"
        self.enabled = enabled
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.timeout_seconds = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self.enabled and self.base_url and self.default_model)

    async def list_models(self) -> list[str]:
        if not self.is_configured():
            return []
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(f"{self.base_url}/api/tags")
            resp.raise_for_status()
            return [m["name"] for m in resp.json().get("models", []) if "name" in m]

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResult:
        if not self.is_configured():
            raise ProviderUnavailableError("Provider 'ollama' is not enabled.")

        payload: dict[str, Any] = {
            "model": self.default_model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if response_format:
            payload["format"] = "json"

        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds, connect=4.0)) as client:
                resp = await client.post(f"{self.base_url}/api/chat", json=payload)
            if resp.status_code in (400, 404):
                raise ProviderUnavailableError(
                    f"Provider 'ollama' returned HTTP {resp.status_code} (check model '{self.default_model}')"
                )
            resp.raise_for_status()
            body = resp.json()
            latency_ms = int((time.perf_counter() - start) * 1000)
            content = _THINK_RE.sub("", body.get("message", {}).get("content", "")).strip()
            prompt_tok = int(body.get("prompt_eval_count", 0) or 0)
            comp_tok = int(body.get("eval_count", 0) or 0)
            return LLMResult(
                content=content,
                provider=self.name,
                model=body.get("model", self.default_model),
                prompt_tokens=prompt_tok,
                completion_tokens=comp_tok,
                total_tokens=prompt_tok + comp_tok,
                latency_ms=latency_ms,
            )
        except ProviderUnavailableError:
            raise
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ProviderUnavailableError(f"Provider 'ollama' failed: {exc}") from exc


class LLMGateway:
    """Routes LLM calls with primary-to-fallback failover and Pydantic structured validation."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.ollama = OllamaAdapter(
            enabled=self.settings.OLLAMA_ENABLED,
            base_url=self.settings.OLLAMA_BASE_URL,
            default_model=self.settings.OLLAMA_MODEL,
            timeout_seconds=self.settings.OLLAMA_TIMEOUT_SECONDS,
        )
        self.groq = OpenAICompatibleAdapter(
            name="groq",
            api_key=self.settings.GROQ_API_KEY,
            base_url=self.settings.GROQ_BASE_URL,
            default_model=self.settings.GROQ_MODEL,
            timeout_seconds=self.settings.LLM_TIMEOUT_SECONDS,
            max_retries=self.settings.LLM_MAX_RETRIES,
        )
        self.openrouter = OpenAICompatibleAdapter(
            name="openrouter",
            api_key=self.settings.OPENROUTER_API_KEY,
            base_url=self.settings.OPENROUTER_BASE_URL,
            default_model=self.settings.OPENROUTER_MODEL,
            timeout_seconds=self.settings.LLM_TIMEOUT_SECONDS,
            max_retries=self.settings.LLM_MAX_RETRIES,
            extra_headers={
                "HTTP-Referer": self.settings.OPENROUTER_SITE_URL,
                "X-Title": self.settings.OPENROUTER_APP_NAME,
            },
        )

    def _ordered_providers(self) -> list[LLMProviderAdapter]:
        if self.settings.LLM_PRIMARY_PROVIDER == "ollama":
            return [self.ollama, self.groq, self.openrouter]
        if self.settings.LLM_PRIMARY_PROVIDER == "openrouter":
            return [self.openrouter, self.groq, self.ollama]
        return [self.groq, self.openrouter, self.ollama]

    def has_any_provider(self) -> bool:
        return any(p.is_configured() for p in self._ordered_providers())

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        json_mode: bool = False,
    ) -> LLMResult:
        errors: list[str] = []
        for provider in self._ordered_providers():
            if not provider.is_configured():
                errors.append(f"{provider.name}: not configured")
                continue
            try:
                fmt = {"type": "json_object"} if json_mode else None
                return await provider.chat(
                    messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format=fmt,
                )
            except ProviderUnavailableError as exc:
                errors.append(str(exc))
                continue
        raise ProviderUnavailableError("All configured LLM providers failed or are unconfigured: " + "; ".join(errors))

    async def complete_structured(
        self,
        messages: list[dict[str, str]],
        schema_cls: type[TModel],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1500,
    ) -> tuple[TModel, LLMResult]:
        """Execute LLM completion and validate output strictly against a Pydantic schema."""
        result = await self.complete(
            messages, temperature=temperature, max_tokens=max_tokens, json_mode=True
        )
        raw = result.content.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.startswith("json"):
                raw = raw[4:].strip()
        try:
            data = json.loads(raw)
            parsed = schema_cls.model_validate(data)
            return parsed, result
        except (json.JSONDecodeError, ValidationError) as exc:
            raise ProviderUnavailableError(
                f"LLM output failed structured Pydantic validation ({schema_cls.__name__}): {exc}"
            ) from exc

    async def check_providers_health(self) -> dict[str, Any]:
        """Probe configured providers safely without leaking secrets."""
        status_map: dict[str, Any] = {"ollama_enabled": self.settings.OLLAMA_ENABLED}
        for provider in (self.ollama, self.groq, self.openrouter):
            if not provider.is_configured():
                status_map[provider.name] = {
                    "configured": False,
                    "available": False,
                    "model": provider.default_model,
                    "detail": "API key not configured in environment",
                }
                continue
            try:
                models = await provider.list_models()
                model_valid = (provider.default_model in models) if models else True
                status_map[provider.name] = {
                    "configured": True,
                    "available": model_valid,
                    "model": provider.default_model,
                    "model_valid": model_valid,
                    "discovered_models_count": len(models),
                    "detail": None if model_valid else f"Configured model '{provider.default_model}' not found in provider catalog",
                }
            except httpx.HTTPStatusError as exc:
                status_map[provider.name] = {
                    "configured": True,
                    "available": False,
                    "model": provider.default_model,
                    "model_valid": False,
                    "detail": f"HTTP {exc.response.status_code} (check API key or permissions)",
                }
            except Exception as exc:
                status_map[provider.name] = {
                    "configured": True,
                    "available": False,
                    "model": provider.default_model,
                    "model_valid": False,
                    "detail": f"Connection check failed: {type(exc).__name__}",
                }
        return status_map
