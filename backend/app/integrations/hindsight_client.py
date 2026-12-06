"""Hindsight persistent contextual memory adapter with auto-bank provisioning, secret filtering, and graceful degradation."""

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_ENSURED_BANKS: set[str] = set()

_SECRET_SCRUB = [
    re.compile(r"(gsk_[A-Za-z0-9_-]{8,})"),
    re.compile(r"(sk-or-v1-[A-Za-z0-9_-]{8,})"),
    re.compile(r"(hsk_[A-Za-z0-9_-]{8,})"),
    re.compile(r"(hs_[A-Za-z0-9_-]{8,})"),
    re.compile(r"(password\s*[:=]\s*\S+)", re.IGNORECASE),
    re.compile(r"(api_key\s*[:=]\s*\S+)", re.IGNORECASE),
    re.compile(r"(secret\s*[:=]\s*\S+)", re.IGNORECASE),
]


def scrub_sensitive_text(text: str) -> str:
    """Ensure secrets/credentials are never retained in Hindsight memory."""
    cleaned = text
    for pat in _SECRET_SCRUB:
        cleaned = pat.sub("[REDACTED_CREDENTIAL]", cleaned)
    return cleaned


@dataclass
class HindsightOperationResult:
    status: str  # "success" | "degraded" | "unconfigured"
    items: list[dict[str, Any]] = field(default_factory=list)
    answer: str | None = None
    latency_ms: int = 0
    error: str | None = None


class HindsightClient:
    """HTTP client for Vectorize Hindsight REST API (/v1/{tenant}/banks/{bank_id}/memories/...)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.HINDSIGHT_BASE_URL.rstrip("/")
        self.tenant = self.settings.HINDSIGHT_TENANT
        self.api_key = self.settings.HINDSIGHT_API_KEY
        self.timeout = self.settings.HINDSIGHT_TIMEOUT_SECONDS

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _bank_url(self, bank_id: str, suffix: str = "") -> str:
        tail = f"/{suffix.lstrip('/')}" if suffix else ""
        return f"{self.base_url}/v1/{self.tenant}/banks/{bank_id}{tail}"

    async def ensure_bank(self, bank_id: str) -> None:
        """Ensure the Hindsight memory bank exists before querying/retaining (idempotent PUT)."""
        if not self.is_configured() or bank_id in _ENSURED_BANKS:
            return
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                check = await client.get(self._bank_url(bank_id, "memories/list"), headers=self._headers(), params={"limit": 1})
                if check.status_code == 200:
                    _ENSURED_BANKS.add(bank_id)
                    return
                if check.status_code == 404:
                    put_resp = await client.put(
                        self._bank_url(bank_id),
                        headers=self._headers(),
                        json={
                            "name": f"Sentinel Bank ({bank_id})",
                            "mission": "Persistent contextual memory for Project Sentinel incident investigations and resolutions.",
                        },
                    )
                    if put_resp.status_code in (200, 201):
                        _ENSURED_BANKS.add(bank_id)
                        logger.info("Auto-provisioned Hindsight memory bank '%s'", bank_id)
        except Exception as exc:
            logger.debug("ensure_bank skipped due to error: %s", exc)

    async def retain(
        self,
        *,
        bank_id: str,
        content: str,
        context: str = "",
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        document_id: str | None = None,
    ) -> HindsightOperationResult:
        """Retain durable non-secret knowledge in Hindsight."""
        if not self.is_configured():
            return HindsightOperationResult(
                status="unconfigured",
                error="HINDSIGHT_API_KEY is not configured; using PostgreSQL fallback only.",
            )

        await self.ensure_bank(bank_id)
        safe_content = scrub_sensitive_text(content)
        safe_context = scrub_sensitive_text(context)
        item: dict[str, Any] = {"content": safe_content}
        if safe_context:
            item["context"] = safe_context
        if metadata:
            item["metadata"] = metadata
        if tags:
            item["tags"] = tags
        if document_id:
            item["document_id"] = document_id

        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    self._bank_url(bank_id, "memories/retain"),
                    headers=self._headers(),
                    json={"items": [item]},
                )
                resp.raise_for_status()
            latency = int((time.perf_counter() - start) * 1000)
            return HindsightOperationResult(status="success", items=[item], latency_ms=latency)
        except Exception as exc:
            latency = int((time.perf_counter() - start) * 1000)
            logger.warning("Hindsight retain failed: %s", exc)
            return HindsightOperationResult(
                status="degraded",
                latency_ms=latency,
                error=f"Hindsight retain failed ({type(exc).__name__}); long-term memory not saved.",
            )

    async def recall(
        self,
        *,
        bank_id: str,
        query: str,
        types: list[str] | None = None,
        budget: str = "mid",
    ) -> HindsightOperationResult:
        """Recall relevant historical facts/experiences from Hindsight."""
        if not self.is_configured():
            return HindsightOperationResult(
                status="unconfigured",
                error="HINDSIGHT_API_KEY is not configured; using PostgreSQL fallback.",
            )

        await self.ensure_bank(bank_id)
        payload: dict[str, Any] = {"query": query, "budget": budget}
        if types:
            payload["types"] = types

        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    self._bank_url(bank_id, "memories/recall"),
                    headers=self._headers(),
                    json=payload,
                )
                resp.raise_for_status()
                body = resp.json()
            latency = int((time.perf_counter() - start) * 1000)
            results = body.get("results") or body.get("memories") or body.get("items") or []
            return HindsightOperationResult(status="success", items=results, latency_ms=latency)
        except Exception as exc:
            latency = int((time.perf_counter() - start) * 1000)
            logger.warning("Hindsight recall failed: %s", exc)
            return HindsightOperationResult(
                status="degraded",
                latency_ms=latency,
                error=f"Hindsight recall failed ({type(exc).__name__}); falling back to PostgreSQL.",
            )

    async def check_health(self, bank_id: str) -> HindsightOperationResult:
        """Check Hindsight connectivity and bank readiness."""
        if not self.is_configured():
            return HindsightOperationResult(
                status="unconfigured",
                error="HINDSIGHT_API_KEY not configured",
            )
        start = time.perf_counter()
        try:
            await self.ensure_bank(bank_id)
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(
                    self._bank_url(bank_id, "memories/list"),
                    headers=self._headers(),
                    params={"limit": 1},
                )
                resp.raise_for_status()
            latency = int((time.perf_counter() - start) * 1000)
            return HindsightOperationResult(status="success", latency_ms=latency)
        except httpx.HTTPStatusError as exc:
            latency = int((time.perf_counter() - start) * 1000)
            return HindsightOperationResult(
                status="degraded",
                latency_ms=latency,
                error=f"Hindsight HTTP {exc.response.status_code} for bank '{bank_id}'",
            )
        except Exception as exc:
            latency = int((time.perf_counter() - start) * 1000)
            return HindsightOperationResult(
                status="degraded",
                latency_ms=latency,
                error=f"Hindsight unreachable ({type(exc).__name__})",
            )
