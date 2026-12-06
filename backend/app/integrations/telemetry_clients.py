"""Real telemetry clients for Prometheus, Loki, OpenTelemetry/Tempo, and Demo App health checks."""

from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.core.config import Settings, get_settings

# Bounded in-memory ring buffer for OTLP traces pushed directly to Sentinel's OTLP HTTP receiver
# when Tempo is unavailable or running in local dev mode.
_RECENT_OTLP_SPANS: deque[dict[str, Any]] = deque(maxlen=1000)


def record_otlp_spans(spans: list[dict[str, Any]]) -> int:
    """Append OTLP spans into the bounded trace buffer."""
    for span in spans:
        _RECENT_OTLP_SPANS.append(span)
    return len(spans)


def get_buffered_spans(
    service: str | None = None,
    limit: int = 50,
    min_duration_ms: float | None = None,
) -> list[dict[str, Any]]:
    """Query recent OTLP spans stored in the receiver buffer."""
    items = list(_RECENT_OTLP_SPANS)
    items.reverse()
    out: list[dict[str, Any]] = []
    for sp in items:
        if service and sp.get("service_name") != service:
            continue
        if min_duration_ms is not None and float(sp.get("duration_ms", 0.0)) < min_duration_ms:
            continue
        out.append(sp)
        if len(out) >= limit:
            break
    return out


class PrometheusClient:
    """Async query client for Prometheus HTTP API v1."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.PROMETHEUS_URL.rstrip("/")

    async def ready(self) -> tuple[bool, str | None]:
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(f"{self.base_url}/-/ready")
                return (resp.status_code == 200, None if resp.status_code == 200 else f"HTTP {resp.status_code}")
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    async def instant_query(self, promql: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(f"{self.base_url}/api/v1/query", params={"query": promql})
            resp.raise_for_status()
            return resp.json()

    async def range_query(
        self,
        promql: str,
        *,
        minutes: int = 30,
        step: str = "15s",
    ) -> list[dict[str, Any]]:
        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=minutes)
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{self.base_url}/api/v1/query_range",
                params={
                    "query": promql,
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "step": step,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("data", {}).get("result", [])


class LokiClient:
    """Async query client for Grafana Loki HTTP API."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.LOKI_URL.rstrip("/")

    async def ready(self) -> tuple[bool, str | None]:
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(f"{self.base_url}/ready")
                return (resp.status_code == 200, None if resp.status_code == 200 else f"HTTP {resp.status_code}")
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    async def query_range(
        self,
        logql: str = '{service=~".+"}',
        *,
        minutes: int = 30,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=minutes)
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{self.base_url}/loki/api/v1/query_range",
                params={
                    "query": logql,
                    "start": str(int(start.timestamp() * 1e9)),
                    "end": str(int(end.timestamp() * 1e9)),
                    "limit": limit,
                    "direction": "backward",
                },
            )
            resp.raise_for_status()
            streams = resp.json().get("data", {}).get("result", [])
            entries: list[dict[str, Any]] = []
            for stream in streams:
                labels = stream.get("stream", {})
                for ts_ns, line in stream.get("values", []):
                    ts_dt = datetime.fromtimestamp(int(ts_ns) / 1e9, tz=timezone.utc)
                    entries.append(
                        {
                            "timestamp": ts_dt.isoformat(),
                            "labels": labels,
                            "service": labels.get("service") or labels.get("container") or labels.get("job", "unknown"),
                            "line": line,
                            "source": "loki",
                        }
                    )
            entries.sort(key=lambda x: x["timestamp"], reverse=True)
            return entries[:limit]


class TempoTraceClient:
    """Async query client for Grafana Tempo + Sentinel OTLP span buffer."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.TEMPO_URL.rstrip("/")

    async def ready(self) -> tuple[bool, str | None]:
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(f"{self.base_url}/ready")
                return (resp.status_code == 200, None if resp.status_code == 200 else f"HTTP {resp.status_code}")
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    async def search_traces(self, service: str | None = None, limit: int = 30) -> dict[str, Any]:
        """Try Tempo HTTP search; merge/fallback with received OTLP spans."""
        try:
            params: dict[str, Any] = {"limit": limit}
            if service:
                params["q"] = f'{{resource.service.name="{service}"}}'
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.base_url}/api/search", params=params)
                if resp.status_code == 200:
                    traces = resp.json().get("traces", [])
                    return {"source": "tempo", "available": True, "traces": traces}
        except Exception:
            pass

        buffered = get_buffered_spans(service=service, limit=limit)
        return {
            "source": "otel_receiver_buffer" if buffered else "otel",
            "available": len(buffered) > 0,
            "traces": buffered,
        }
