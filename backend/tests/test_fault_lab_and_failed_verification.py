"""End-to-end tests for Alertmanager ingestion, Fault Lab, mocked Groq investigation, and verification failure."""

import json
import httpx
import respx


async def test_alertmanager_webhook_and_mocked_investigation_and_failed_verification(client, operator_headers, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mocked_unit_test_key")
    from app.core.config import get_settings

    get_settings.cache_clear()

    specialist_json = json.dumps(
        {
            "agent_name": "specialist",
            "summary": "Observed simulated DB unavailability on demo-api.",
            "findings": [
                {
                    "source": "healthcheck",
                    "reference": "service_health_status",
                    "observation": "demo-api reported unhealthy DB readiness.",
                    "provenance": "tempo",  # Intentionally non-standard to verify normalization!
                }
            ],
            "possible_explanations": ["Database connection pool exhausted"],
            "missing_evidence": [],
        }
    )
    coord_json = json.dumps(
        {
            "status": "investigation_complete",
            "root_cause": {
                "hypothesis": "Simulated database connection pool exhaustion on demo-api",
                "suspected_service": "demo-api",
                "evidence": [
                    {
                        "source": "healthcheck",
                        "reference": "service_health_status",
                        "observation": "demo-api /health returned 503",
                        "provenance": "simulated",
                    }
                ],
                "contradictory_evidence": [],
                "unverified_assumptions": [],
                "confidence_label": "moderate",
                "calibration_status": "uncalibrated",
                "recommended_action": "restart_demo_api",
            },
            "alternative_hypotheses": [],
            "missing_evidence": [],
            "approval_required": True,
        }
    )

    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="testserver").pass_through()
            mock.post("http://localhost:8001/_internal/fault").mock(
                return_value=httpx.Response(200, json={"status": "fault_active", "fault_type": "database_unavailable"})
            )
            mock.get("http://localhost:8001/orders").mock(return_value=httpx.Response(503))
            mock.get("http://localhost:8001/health").mock(
                return_value=httpx.Response(503, json={"status": "unhealthy", "active_faults": {"database_unavailable": True}})
            )
            mock.get("http://localhost:8001/health/db").mock(return_value=httpx.Response(503))
            mock.get("http://localhost:8002/health").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
            mock.get("http://localhost:8474/version").mock(return_value=httpx.Response(200))
            mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
            mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
            mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))

            call_counter = {"n": 0}

            def _groq_responder(_request):
                call_counter["n"] += 1
                body = specialist_json if call_counter["n"] <= 4 else coord_json
                return httpx.Response(
                    200,
                    json={
                        "model": "llama-3.3-70b-versatile",
                        "choices": [{"message": {"content": body}}],
                        "usage": {"total_tokens": 100},
                    },
                )

            mock.post("https://api.groq.com/openai/v1/chat/completions").mock(side_effect=_groq_responder)

            exp = await client.post(
                "/api/fault-lab/experiments",
                headers=operator_headers,
                json={"scenario_key": "database_unavailable", "duration_seconds": 30, "intensity": "medium"},
            )
            assert exp.status_code == 201
            inc_id = exp.json()["detection"]["incident_id"]
            assert inc_id is not None

            inv = await client.post(f"/api/incidents/{inc_id}/investigate", headers=operator_headers)
            assert inv.status_code == 200
            assert inv.json()["status"] == "COMPLETED"
            assert inv.json()["abstained"] is False

            # Verification while fault is STILL active must FAIL and MUST NOT mark incident resolved!
            ver = await client.post(f"/api/incidents/{inc_id}/verify", headers=operator_headers)
            assert ver.status_code == 200
            assert ver.json()["status"] == "FAILED"
            assert ver.json()["outcome"] == "failed"

            detail = await client.get(f"/api/incidents/{inc_id}", headers=operator_headers)
            assert detail.json()["incident"]["status"] != "resolved"
            assert detail.json()["incident"]["verification_status"] == "FAILED"
    finally:
        monkeypatch.setenv("GROQ_API_KEY", "")
        get_settings.cache_clear()
