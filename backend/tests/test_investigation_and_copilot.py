"""Tests for investigation abstention, dependency backtracking, copilot, and fault lab."""

import httpx
import respx


async def test_investigation_abstains_when_no_evidence_present(client, operator_headers):
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="testserver").pass_through()
        mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/api/search").mock(return_value=httpx.Response(503))

        inc = await client.post(
            "/api/incidents",
            headers=operator_headers,
            json={
                "title": "Empty incident without telemetry",
                "description": "No alerts, logs, or traces attached",
                "severity": "medium",
                "provenance": "real",
            },
        )
        assert inc.status_code == 201
        inc_id = inc.json()["id"]

        inv = await client.post(f"/api/incidents/{inc_id}/investigate", headers=operator_headers)
        assert inv.status_code == 200
        body = inv.json()
        assert body["abstained"] is True
        assert body["status"] == "insufficient_evidence"
        assert body["message"] == "Insufficient evidence to determine the root cause."


async def test_dependency_graph_backtrack_and_copilot(client, operator_headers):
    graph = await client.get("/api/dependencies/graph", headers=operator_headers)
    assert graph.status_code == 200
    assert len(graph.json()["nodes"]) == 5
    assert len(graph.json()["edges"]) == 5

    inc = await client.post(
        "/api/incidents",
        headers=operator_headers,
        json={
            "title": "API slow due to DB",
            "severity": "high",
            "primary_service_slug": "demo-api",
            "affected_services": ["demo-api"],
            "provenance": "simulated",
        },
    )
    inc_id = inc.json()["id"]
    bt = await client.get(f"/api/incidents/{inc_id}/backtrack", headers=operator_headers)
    assert bt.status_code == 200
    assert "demo-postgres" in bt.json()["downstream_dependencies"]
    assert "toxiproxy-gateway" in bt.json()["upstream_callers"]

    chat = await client.post(
        "/api/copilot/chat",
        headers=operator_headers,
        json={"message": "What incidents are currently active?", "incident_id": inc_id},
    )
    assert chat.status_code == 200
    assert "reply" in chat.json()
    assert "conversation_id" in chat.json()
