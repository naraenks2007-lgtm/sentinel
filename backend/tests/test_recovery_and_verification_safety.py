"""Safety tests for recovery policy enforcement, human approval, verification, and reports."""

import httpx
import respx


async def test_recovery_safety_gates_and_report_generation(client, operator_headers):
    # 1. Create an incident
    inc_resp = await client.post(
        "/api/incidents",
        headers=operator_headers,
        json={
            "title": "Demo API latency spike",
            "description": "Simulated latency above 1000ms",
            "severity": "high",
            "primary_service_slug": "demo-api",
            "affected_services": ["demo-api"],
            "provenance": "simulated",
        },
    )
    assert inc_resp.status_code == 201
    inc_id = inc_resp.json()["id"]

    # 2. Reject invalid / arbitrary targets
    bad_target = await client.post(
        "/api/recovery/proposals",
        headers=operator_headers,
        json={
            "incident_id": inc_id,
            "action_key": "restart_demo_api",
            "target_service": "production-payments-db",
        },
    )
    assert bad_target.status_code == 403

    # 3. Reject arbitrary / unregistered action keys
    bad_action = await client.post(
        "/api/recovery/proposals",
        headers=operator_headers,
        json={
            "incident_id": inc_id,
            "action_key": "rm_rf_root",
            "target_service": "demo-api",
        },
    )
    assert bad_action.status_code == 403

    # 4. Propose valid allowlisted action
    prop = await client.post(
        "/api/recovery/proposals",
        headers=operator_headers,
        json={
            "incident_id": inc_id,
            "action_key": "restore_demo_config",
            "target_service": "demo-api",
            "rationale": "Reset simulated fault config",
        },
    )
    assert prop.status_code == 201
    exec_id = prop.json()["id"]
    assert prop.json()["status"] == "pending_approval"

    # 5. Executing WITHOUT approval must be blocked
    unapproved_exec = await client.post(
        f"/api/recovery/{exec_id}/execute",
        headers=operator_headers,
    )
    assert unapproved_exec.status_code == 403

    # 6. Manually marking incident resolved WITHOUT verification must be blocked
    premature_resolve = await client.patch(
        f"/api/incidents/{inc_id}",
        headers=operator_headers,
        json={"status": "resolved"},
    )
    assert premature_resolve.status_code == 409

    # 7. Approve recovery
    approve = await client.post(
        f"/api/recovery/{exec_id}/approve",
        headers=operator_headers,
        json={"comment": "Operator verified safe to reset demo config"},
    )
    assert approve.status_code == 200
    assert approve.json()["status"] == "approved"

    # 8. Execute approved recovery against mocked demo-api control endpoint
    with respx.mock(assert_all_called=False) as mock:
        mock.post("http://localhost:8001/_internal/control/reset").mock(
            return_value=httpx.Response(200, json={"status": "restored"})
        )
        mock.get("http://localhost:8001/health").mock(
            return_value=httpx.Response(
                200,
                json={"status": "healthy", "active_faults": {"api_latency_spike": False}},
            )
        )
        mock.get("http://localhost:8001/health/db").mock(
            return_value=httpx.Response(200, json={"status": "healthy"})
        )
        mock.get("http://localhost:8002/health").mock(
            return_value=httpx.Response(200, json={"status": "healthy"})
        )
        mock.get("http://localhost:8474/proxies/demo_api/toxics").mock(
            return_value=httpx.Response(200, json=[])
        )
        mock.get("http://localhost:8474/version").mock(return_value=httpx.Response(200))
        mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))

        exec_resp = await client.post(f"/api/recovery/{exec_id}/execute", headers=operator_headers)
        assert exec_resp.status_code == 200
        assert exec_resp.json()["status"] == "executed"

        # 9. Verify recovery -> resolves incident when health check passes
        ver_resp = await client.post(
            f"/api/incidents/{inc_id}/verify?recovery_execution_id={exec_id}",
            headers=operator_headers,
        )
        assert ver_resp.status_code == 200
        assert ver_resp.json()["outcome"] == "successful"

    detail = await client.get(f"/api/incidents/{inc_id}", headers=operator_headers)
    assert detail.json()["incident"]["status"] == "resolved"

    # 10. Generate Markdown and PDF reports
    md_rep = await client.post(
        "/api/reports/generate",
        headers=operator_headers,
        json={"incident_id": inc_id, "report_format": "markdown"},
    )
    assert md_rep.status_code == 201
    assert "## 1. Incident Summary" in md_rep.json()["markdown_content"]

    pdf_rep = await client.post(
        "/api/reports/generate",
        headers=operator_headers,
        json={"incident_id": inc_id, "report_format": "pdf"},
    )
    assert pdf_rep.status_code == 201
    dl = await client.get(f"/api/reports/{pdf_rep.json()['id']}/download", headers=operator_headers)
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("application/pdf")
