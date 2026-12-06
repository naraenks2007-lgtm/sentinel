"""Tests for investigation abstention, LLM failure reporting, mocked AI investigation, backtracking, and chat deletion."""

import json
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
        assert body["status"] == "INSUFFICIENT_EVIDENCE"
        assert body["message"] == "Insufficient evidence to determine the root cause."


async def test_investigation_reports_failure_when_llm_unavailable(client, operator_headers):
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="testserver").pass_through()
        mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/api/search").mock(return_value=httpx.Response(503))

        # Ingest an alert so telemetry signal exists, while LLM keys are empty
        ingest = await client.post(
            "/api/alerts/ingest",
            headers=operator_headers,
            json={
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {"alertname": "DemoApiTargetDown", "service": "demo-api", "severity": "critical"},
                        "annotations": {"summary": "Demo API unreachable"},
                    }
                ]
            },
        )
        assert ingest.status_code == 200
        inc_id = ingest.json()["incident_id"]

        inv = await client.post(f"/api/incidents/{inc_id}/investigate", headers=operator_headers)
        assert inv.status_code == 200
        assert inv.json()["status"] == "FAILED"
        assert inv.json()["abstained"] is True

        detail = await client.get(f"/api/incidents/{inc_id}", headers=operator_headers)
        assert detail.json()["latest_investigation"]["status"] == "FAILED"
        assert len(detail.json()["hypotheses"]) == 0


async def test_dependency_graph_backtrack_copilot_and_chat_deletion(client, operator_headers, viewer_headers):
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

    # Create two conversations, verify isolation, delete one, verify the other remains
    c1 = await client.post("/api/copilot/conversations", headers=operator_headers, json={"title": "Chat One"})
    c2 = await client.post("/api/copilot/conversations", headers=operator_headers, json={"title": "Chat Two"})
    assert c1.status_code == 201 and c2.status_code == 201
    c1_id, c2_id = c1.json()["id"], c2.json()["id"]

    # Another user (viewer) must NOT be able to delete operator's chat
    cross_del = await client.delete(f"/api/copilot/conversations/{c1_id}", headers=viewer_headers)
    assert cross_del.status_code == 404

    # Operator deletes c1
    ok_del = await client.delete(f"/api/copilot/conversations/{c1_id}", headers=operator_headers)
    assert ok_del.status_code == 200
    assert ok_del.json()["deleted"] is True

    # c2 must remain intact
    remaining = await client.get("/api/copilot/conversations", headers=operator_headers)
    rem_ids = [r["id"] for r in remaining.json()]
    assert c1_id not in rem_ids
    assert c2_id in rem_ids
