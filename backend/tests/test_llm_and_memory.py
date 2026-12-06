"""LLM gateway fallback, Pydantic validation, and Hindsight memory integration tests."""

import httpx
import respx
from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import ProviderUnavailableError
from app.integrations.hindsight_client import HindsightClient, scrub_sensitive_text
from app.integrations.llm_gateway import LLMGateway


class DummySchema(BaseModel):
    answer: str
    count: int


@respx.mock
async def test_groq_to_openrouter_fallback():
    settings = Settings(
        GROQ_API_KEY="gsk_test_key_12345",
        OPENROUTER_API_KEY="sk-or-v1-test_key_12345",
        LLM_PRIMARY_PROVIDER="groq",
        LLM_MAX_RETRIES=0,
    )
    respx.post("https://api.groq.com/openai/v1/chat/completions").mock(
        return_value=httpx.Response(503, json={"error": "service unavailable"})
    )
    respx.post("https://openrouter.ai/api/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "openai/gpt-4o-mini",
                "choices": [{"message": {"content": '{"answer": "fallback_ok", "count": 2}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )
    )

    gateway = LLMGateway(settings)
    parsed, res = await gateway.complete_structured(
        [{"role": "user", "content": "hi"}],
        DummySchema,
    )
    assert parsed.answer == "fallback_ok"
    assert res.provider == "openrouter"
    assert res.total_tokens == 15


@respx.mock
async def test_invalid_structured_output_rejected():
    settings = Settings(
        GROQ_API_KEY="gsk_test_key_12345",
        LLM_PRIMARY_PROVIDER="groq",
        LLM_MAX_RETRIES=0,
    )
    respx.post("https://api.groq.com/openai/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not json at all"}}]},
        )
    )
    gateway = LLMGateway(settings)
    try:
        await gateway.complete_structured([{"role": "user", "content": "hi"}], DummySchema)
        assert False, "Expected ProviderUnavailableError"
    except ProviderUnavailableError as exc:
        assert "Pydantic validation" in str(exc)


@respx.mock
async def test_hindsight_retain_recall_and_degradation():
    settings = Settings(HINDSIGHT_API_KEY="hsk_test_12345")
    client = HindsightClient(settings)

    retain_route = respx.post(
        "https://api.hindsight.vectorize.io/v1/default/banks/sentinel-default/memories/retain"
    ).mock(return_value=httpx.Response(200, json={"success": True}))

    res = await client.retain(
        bank_id="sentinel-default",
        content="Resolved INC-001 with gsk_secret_token_99999",
    )
    assert res.status == "success"
    assert retain_route.called
    assert "gsk_secret_token_99999" not in retain_route.calls[0].request.content.decode()

    respx.post(
        "https://api.hindsight.vectorize.io/v1/default/banks/sentinel-default/memories/recall"
    ).mock(return_value=httpx.Response(500))
    rec = await client.recall(bank_id="sentinel-default", query="latency")
    assert rec.status == "degraded"
    assert "falling back" in (rec.error or "").lower()

    assert "REDACTED" in scrub_sensitive_text("password=my_secret_pw")


@respx.mock
async def test_ollama_qwen3_adapter_strips_think_tags():
    settings = Settings(
        OLLAMA_ENABLED=True,
        OLLAMA_BASE_URL="http://localhost:11434",
        OLLAMA_MODEL="qwen3:8b",
        LLM_PRIMARY_PROVIDER="ollama",
    )
    respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "qwen3:8b",
                "message": {"content": '<think>reasoning...</think>{"answer": "qwen_ok", "count": 3}'},
                "prompt_eval_count": 12,
                "eval_count": 8,
            },
        )
    )
    gateway = LLMGateway(settings)
    parsed, res = await gateway.complete_structured([{"role": "user", "content": "hi"}], DummySchema)
    assert parsed.answer == "qwen_ok"
    assert parsed.count == 3
    assert res.provider == "ollama"
    assert res.model == "qwen3:8b"
