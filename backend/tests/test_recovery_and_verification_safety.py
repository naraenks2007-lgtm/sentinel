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


async def test_demo_postgres_down_selection_and_verification_failure(client, operator_headers):
    from app.investigation.orchestrator import _select_grounded_recovery_action

    pg_down_bundle = {
        "backtracking": {
            "graph": {"nodes": [{"slug": "demo-api", "status": "healthy"}, {"slug": "demo-postgres", "status": "down"}]},
            "suspected_origin": {"service_slug": "demo-postgres"},
        },
        "alerts": [
            {
                "metric_name": "service_health_status",
                "observed_value": 0.0,
                "message": "Service 'demo-postgres' reported status 'down' during health probe.",
            }
        ],
    }
    assert (
        _select_grounded_recovery_action(
            pg_down_bundle, "restore_demo_config", {"restore_demo_config", "recycle_demo_db_connections"}
        )
        == "recycle_demo_db_connections"
    )

    # Even with a stale firing demo-api alert, live healthy demo-api + down demo-postgres must pick DB recovery
    stale_api_alert_bundle = {
        "backtracking": {
            "graph": {"nodes": [{"slug": "demo-api", "status": "healthy"}, {"slug": "demo-postgres", "status": "down"}]},
            "suspected_origin": {"service_slug": "demo-postgres"},
        },
        "alerts": [
            {"metric_name": "service_health_status", "observed_value": 0.0, "message": "Service 'demo-api' reported status 'down' during health probe."},
            {"metric_name": "service_health_status", "observed_value": 0.0, "message": "Service 'demo-postgres' reported status 'down' during health probe."},
        ],
    }
    assert (
        _select_grounded_recovery_action(
            stale_api_alert_bundle,
            None,
            {"restore_demo_config", "restart_demo_api", "recycle_demo_db_connections"},
        )
        == "recycle_demo_db_connections"
    )

    inc = await client.post(
        "/api/incidents",
        headers=operator_headers,
        json={
            "title": "Demo PostgreSQL stopped",
            "description": "TCP 5432 unreachable",
            "severity": "critical",
            "primary_service_slug": "demo-postgres",
            "affected_services": ["demo-postgres"],
            "provenance": "real",
        },
    )
    inc_id = inc.json()["id"]

    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="testserver").pass_through()
        mock.get("http://localhost:8001/health").mock(
            return_value=httpx.Response(200, json={"status": "healthy", "active_faults": {}})
        )
        # /health/db fails (503) because demo-postgres container is down
        mock.get("http://localhost:8001/health/db").mock(
            return_value=httpx.Response(503, json={"status": "down"})
        )
        mock.get("http://localhost:8002/health").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
        mock.get("http://localhost:8474/version").mock(return_value=httpx.Response(200))
        mock.get("http://localhost:8474/proxies/demo_api/toxics").mock(return_value=httpx.Response(200, json=[]))
        mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
        mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))

        ver = await client.post(f"/api/incidents/{inc_id}/verify", headers=operator_headers)
        assert ver.status_code == 200
        assert ver.json()["status"] == "FAILED"
        assert ver.json()["outcome"] == "failed"


async def test_db_password_1234_auto_solve_toggle_and_notifications(client, operator_headers, monkeypatch):
    monkeypatch.setenv("DB_RECOVERY_PASSWORD_ENABLED", "true")
    from app.core.config import get_settings
    get_settings.cache_clear()

    try:
        # 1. Auto-solve toggle GET / PUT
        t_get = await client.get("/api/incidents/auto-solve", headers=operator_headers)
        assert t_get.status_code == 200
        t_on = await client.put("/api/incidents/auto-solve", headers=operator_headers, json={"enabled": True})
        assert t_on.status_code == 200 and t_on.json()["enabled"] is True
        t_off = await client.put("/api/incidents/auto-solve", headers=operator_headers, json={"enabled": False})
        assert t_off.status_code == 200 and t_off.json()["enabled"] is False

        # 2. DB incident requires developer consent + password 1234
        db_inc = await client.post(
            "/api/incidents",
            headers=operator_headers,
            json={
                "title": "Demo PostgreSQL connection error",
                "description": "demo-postgres unreachable",
                "severity": "critical",
                "primary_service_slug": "demo-postgres",
                "affected_services": ["demo-postgres"],
                "provenance": "real",
            },
        )
        db_inc_id = db_inc.json()["id"]

        # Notifications include the open DB incident
        notif = await client.get("/api/notifications", headers=operator_headers)
        assert notif.status_code == 200
        assert any(n["incident_id"] == db_inc_id and n["requires_developer_password"] is True for n in notif.json()["notifications"])

        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="testserver").pass_through()
            mock.get("http://localhost:8001/health").mock(return_value=httpx.Response(200, json={"status": "healthy", "active_faults": {}}))
            mock.get("http://localhost:8001/health/db").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
            mock.post("http://localhost:8001/_internal/control/reset").mock(return_value=httpx.Response(200, json={"status": "restored"}))
            mock.get("http://localhost:8002/health").mock(return_value=httpx.Response(200, json={"status": "healthy"}))
            mock.get("http://localhost:8474/version").mock(return_value=httpx.Response(200))
            mock.get("http://localhost:8474/proxies/demo_api/toxics").mock(return_value=httpx.Response(200, json=[]))
            mock.get("http://localhost:9090/-/ready").mock(return_value=httpx.Response(503))
            mock.get("http://localhost:3100/ready").mock(return_value=httpx.Response(503))
            mock.get("http://localhost:3200/ready").mock(return_value=httpx.Response(503))

            # Missing password -> 403 developer_password_required
            no_pw = await client.post(f"/api/incidents/{db_inc_id}/recover", headers=operator_headers)
            assert no_pw.status_code == 403
            assert no_pw.json()["error"] == "developer_password_required"

            # Wrong password -> 403
            bad_pw = await client.post(
                f"/api/incidents/{db_inc_id}/recover",
                headers=operator_headers,
                json={"developer_password": "wrong", "developer_concern_acknowledged": True},
            )
            assert bad_pw.status_code == 403

            # Correct password 1234 + consent -> succeeds
            ok_pw = await client.post(
                f"/api/incidents/{db_inc_id}/recover",
                headers=operator_headers,
                json={"developer_password": "1234", "developer_concern_acknowledged": True},
            )
            assert ok_pw.status_code == 200
            assert ok_pw.json()["recovery"]["status"] == "executed"
            assert ok_pw.json()["incident_status"] == "resolved"
    finally:
        monkeypatch.setenv("DB_RECOVERY_PASSWORD_ENABLED", "false")
        get_settings.cache_clear()
