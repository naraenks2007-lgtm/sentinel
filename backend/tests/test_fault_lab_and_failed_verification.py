"""Additional end-to-end tests for mocked Groq investigation, failed verification gate, and Fault Lab."""

import httpx
import respx


async def test_mocked_groq_investigation_and_failed_verification(client, operator_headers):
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

        # Trigger fault experiment
        exp = await client.post(
            "/api/fault-lab/experiments",
            headers=operator_headers,
            json={"scenario_key": "database_unavailable", "duration_seconds": 30, "intensity": "medium"},
        )
        assert exp.status_code == 201
        inc_id = exp.json()["detection"]["incident_id"]
        assert inc_id is not None
        assert exp.json()["detection"]["provenance"] == "simulated"

        # Run investigation (deterministic grounded mode since no live key in test env)
        inv = await client.post(f"/api/incidents/{inc_id}/investigate", headers=operator_headers)
        assert inv.status_code == 200
        assert inv.json()["abstained"] is False

        # Verification while fault is STILL active must FAIL and MUST NOT mark incident resolved!
        ver = await client.post(f"/api/incidents/{inc_id}/verify", headers=operator_headers)
        assert ver.status_code == 200
        assert ver.json()["outcome"] == "failed"

        detail = await client.get(f"/api/incidents/{inc_id}", headers=operator_headers)
        assert detail.json()["incident"]["status"] != "resolved"
        assert detail.json()["incident"]["status"] == "failed_recovery"
