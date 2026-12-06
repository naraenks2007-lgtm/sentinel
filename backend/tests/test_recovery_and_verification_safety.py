"""Safety tests for 3-level risk recovery policy, human approval, verification, and MD/PDF/JSON reports."""

import httpx
import respx


async def test_three_level_risk_policy_recovery_and_reports(client, operator_headers):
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

    # 2. Reject invalid / arbitrary targets & actions
    bad_target = await client.post(
        "/api/recovery/proposals",
        headers=operator_headers,
        json={"incident_id": inc_id, "action_key": "restart_demo_api", "target_service": "production-payments-db"},
    )
    assert bad_target.status_code == 403

    bad_action = await client.post(
        "/api/recovery/proposals",
        headers=operator_headers,
        json={"incident_id": inc_id, "action_key": "rm_rf_root", "target_service": "demo-api"},
    )
    assert bad_action.status_code == 403

    # 3. LEVEL 1 LOW RISK pre-approved demo action -> auto-approved
    lvl1 = await client.post(
        "/api/recovery/proposals",
        headers=operator_headers,
        json={"incident_id": inc_id, "action_key": "restore_demo_config", "target_service": "demo-api"},
    )
    assert lvl1.status_code == 201
    assert lvl1.json()["risk_tier"] == 1
    assert lvl1.json()["status"] == "approved"

    # 4. LEVEL 3 HIGH RISK -> mandatory human approval, execution blocked until approved
    lvl3 = await client.post(
        "/api/recovery/proposals",
        headers=operator_headers,
        json={"incident_id": inc_id, "action_key": "recycle_demo_db_connections", "target_service": "demo-postgres"},
    )
    assert lvl3.status_code == 201
    assert lvl3.json()["risk_tier"] == 3
    assert lvl3.json()["status"] == "pending_approval"
    lvl3_id = lvl3.json()["id"]

    unapproved_exec = await client.post(f"/api/recovery/{lvl3_id}/execute", headers=operator_headers)
    assert unapproved_exec.status_code == 403

    # 5. Manually marking incident resolved WITHOUT verification must be blocked
    premature_resolve = await client.patch(f"/api/incidents/{inc_id}", headers=operator_headers, json={"status": "resolved"})
    assert premature_resolve.status_code == 409

    # 6. Approve Level 3 action and execute
    approve = await client.post(
        f"/api/recovery/{lvl3_id}/approve",
        headers=operator_headers,
        json={"comment": "Operator verified Level 3 action"},
    )
    assert approve.status_code == 200
    assert approve.json()["status"] == "approved"

    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="testserver").pass_through()
        mock.post("http://localhost:8001/_internal/control/reset").mock(
            return_value=httpx.Response(200, json={"status": "restored"})
        )
        mock.get("http://localhost:8001/health").mock(
            return_value=httpx.Response(200, json={"status": "healthy", "active_faults": {"api_latency_spike": False}})
        )
        mock.get("http://localhost:8001/health/db").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
        mock.get("http://localhost:8002/health").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
        mock.get("http://localhost:8474/proxies/demo_api/toxics").mock(return_value=httpx.Response(200, json=[]))
        mock.get("http://localhost:8474/version").mock(return_value=httpx.Response(200))
        mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))

        exec_resp = await client.post(f"/api/recovery/{lvl3_id}/execute", headers=operator_headers)
        assert exec_resp.status_code == 200
        assert exec_resp.json()["status"] == "executed"

        # 7. Independent verification -> VERIFIED resolves incident and updates reports
        ver_resp = await client.post(
            f"/api/incidents/{inc_id}/verify?recovery_execution_id={lvl3_id}",
            headers=operator_headers,
        )
        assert ver_resp.status_code == 200
        assert ver_resp.json()["status"] == "VERIFIED"
        assert ver_resp.json()["outcome"] == "successful"

    detail = await client.get(f"/api/incidents/{inc_id}", headers=operator_headers)
    assert detail.json()["incident"]["status"] == "resolved"
    assert detail.json()["incident"]["verification_status"] == "VERIFIED"

    # 8. Verify idempotent auto-updated report + PDF + JSON export
    reports_list = await client.get("/api/reports", headers=operator_headers)
    assert reports_list.status_code == 200
    assert len(reports_list.json()) >= 2  # markdown + pdf auto-generated/updated

    json_rep = await client.post(
        "/api/reports/generate",
        headers=operator_headers,
        json={"incident_id": inc_id, "report_format": "json"},
    )
    assert json_rep.status_code == 201
    dl_json = await client.get(f"/api/reports/{json_rep.json()['id']}/download?format=json", headers=operator_headers)
    assert dl_json.status_code == 200
    assert dl_json.json()["incident"]["status"] == "resolved"


async def test_grounded_action_selection_and_live_probe_verification(client, operator_headers):
    from app.investigation.orchestrator import _select_grounded_recovery_action

    bundle_down = {
        "backtracking": {"graph": {"nodes": [{"slug": "demo-api", "status": "down"}]}, "suspected_origin": {"service_slug": "demo-api"}},
        "alerts": [{"metric_name": "DemoApiTargetDown", "observed_value": 1.0, "message": "Demo API target down"}],
    }
    assert _select_grounded_recovery_action(bundle_down, "restore_demo_config", {"restore_demo_config", "restart_demo_api"}) == "restart_demo_api"

    inc = await client.post(
        "/api/incidents",
        headers=operator_headers,
        json={
            "title": "Post-recovery stale 1m Prometheus window",
            "description": "Verify live probe passes after config reset",
            "severity": "high",
            "primary_service_slug": "demo-api",
            "affected_services": ["demo-api"],
            "provenance": "simulated",
        },
    )
    inc_id = inc.json()["id"]

    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="testserver").pass_through()
        mock.get("http://localhost:8001/health").mock(
            return_value=httpx.Response(200, json={"status": "healthy", "active_faults": {"http_5xx_spike": False}})
        )
        mock.get("http://localhost:8001/health/db").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
        mock.get("http://localhost:8001/orders").mock(return_value=httpx.Response(200, json={"orders": []}))
        mock.get("http://localhost:8002/health").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
        mock.get("http://localhost:8474/version").mock(return_value=httpx.Response(200))
        mock.get("http://localhost:8474/proxies/demo_api/toxics").mock(return_value=httpx.Response(200, json=[]))
        mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(200))
        mock.get("http://localhost:9090/api/v1/targets").mock(return_value=httpx.Response(200, json={"data": {"activeTargets": []}}))
        # Simulate stale 1m Prometheus rate showing 35% errors even though /health & /orders are now clean
        def _prom_query(request):
            q = request.url.params.get("query", "")
            val = "35.0" if "5.." in q else "10.0"
            return httpx.Response(200, json={"status": "success", "data": {"result": [{"value": [1700000000, val]}]}})
        mock.get("http://localhost:9090/api/v1/query").mock(side_effect=_prom_query)

        ver = await client.post(f"/api/incidents/{inc_id}/verify", headers=operator_headers)
        assert ver.status_code == 200
        assert ver.json()["status"] == "VERIFIED"
        assert ver.json()["outcome"] == "successful"


async def test_one_click_ai_recover_endpoint(client, operator_headers):
    inc = await client.post(
        "/api/incidents",
        headers=operator_headers,
        json={
            "title": "Demo API simulated latency",
            "description": "One-click AI recover test",
            "severity": "high",
            "primary_service_slug": "demo-api",
            "affected_services": ["demo-api"],
            "provenance": "simulated",
        },
    )
    inc_id = inc.json()["id"]

    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="testserver").pass_through()
        mock.get("http://localhost:8001/health").mock(
            return_value=httpx.Response(200, json={"status": "healthy", "active_faults": {"api_latency_spike": False}})
        )
        mock.get("http://localhost:8001/health/db").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
        mock.post("http://localhost:8001/_internal/control/reset").mock(
            return_value=httpx.Response(200, json={"status": "restored"})
        )
        mock.get("http://localhost:8002/health").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
        mock.get("http://localhost:8474/version").mock(return_value=httpx.Response(200))
        mock.get("http://localhost:8474/proxies/demo_api/toxics").mock(return_value=httpx.Response(200, json=[]))
        mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))

        rec = await client.post(f"/api/incidents/{inc_id}/recover", headers=operator_headers)
        assert rec.status_code == 200
        body = rec.json()
        assert body["recovery"]["status"] == "executed"
        assert body["verification"]["status"] == "VERIFIED"
        assert body["incident_status"] == "resolved"
