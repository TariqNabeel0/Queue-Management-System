import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import sleep

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text

from app.config import Settings
from app.serve import loop_factory
from app.interfaces import Integrations
from app.main import create_app
from app.models import CallEvent
from conftest import JWT_SECRET, PROVIDER_SECRET, WEBHOOK_SECRET


def test_database_unavailable_and_cors():
    app = create_app(Settings(database_url="postgresql+psycopg://127.0.0.1:1/unavailable",
                              jwt_secret=JWT_SECRET, scheduler_enabled=False))
    with TestClient(app, backend_options={"loop_factory": loop_factory}) as client:
        response = client.get("/api/health")
        assert response.status_code == 503 and response.json()["database"] == "unreachable"
        for origin, status in (("http://localhost:5173", 200), ("http://other.example.com", 400)):
            headers = {"Origin": origin, "Access-Control-Request-Method": "POST",
                       "Access-Control-Request-Headers": "Authorization,Content-Type"}
            response = client.options("/api/calls", headers=headers)
            assert response.status_code == status
            assert response.headers.get("Access-Control-Allow-Origin") == (origin if status == 200 else None)


def test_scheduler_disabled_and_misconfigured(tmp_path):
    ran = Event()

    async def scheduler(sessions, heartbeat):
        ran.set()

    disabled = Settings(database_url="postgresql+psycopg://127.0.0.1:1/unused",
                        jwt_secret=JWT_SECRET, scheduler_enabled=False,
                        scheduler_lock_path=tmp_path / "scheduler.lock")
    with TestClient(create_app(disabled, Integrations(scheduler=scheduler))):
        assert not ran.is_set()
    enabled = disabled.model_copy(update={"scheduler_enabled": True})
    with pytest.raises(RuntimeError, match="registered scheduler"), TestClient(create_app(enabled)):
        pytest.fail("An enabled scheduler requires an adapter")


@pytest.mark.postgres
def test_scheduler_heartbeat_session_cleanup_and_second_worker(pg, tmp_path):
    url, _ = pg
    started, stopped = Event(), Event()
    invocations = []

    async def scheduler(sessions, heartbeat):
        invocations.append(1)
        try:
            async with sessions() as db:
                assert await db.scalar(text("SELECT 1")) == 1
                heartbeat()
                started.set()
                await asyncio.Event().wait()
        finally:
            stopped.set()

    settings = Settings(database_url=url.render_as_string(hide_password=False), jwt_secret=JWT_SECRET, scheduler_enabled=True,
                        scheduler_lock_path=tmp_path / "scheduler.lock")
    app = create_app(settings, Integrations(scheduler=scheduler))
    with TestClient(app, backend_options={"loop_factory": loop_factory}) as client:
        assert started.wait(5)
        assert app.state.database.background_engine.pool.checkedout() == 1
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["database"] == "reachable" and body["scheduler_running"]
        assert body["scheduler_last_tick_at"] is not None
        assert 0 <= body["scheduler_heartbeat_age_seconds"] < 5
        app.state.scheduler.start(scheduler, app.state.database)
        assert invocations == [1]
        rival = create_app(settings, Integrations(scheduler=scheduler))
        with pytest.raises(RuntimeError, match="already holds"), TestClient(rival):
            pytest.fail("A second worker must be rejected")
    assert stopped.is_set()
    assert app.state.database.background_engine.pool.checkedout() == 0
    assert not app.state.scheduler.running
    started.clear()
    with TestClient(app, backend_options={"loop_factory": loop_factory}):
        assert started.wait(5)
    assert invocations == [1, 1]


@pytest.mark.postgres
def test_webhook_boundary_and_rollback(pg, tmp_path, caplog):
    url, _ = pg

    async def handler(db, payload):
        db.add(CallEvent(provider_call_id=payload["id"], source="webhook", event_type="status_update"))
        await db.flush()
        if payload.get("fail"):
            raise ValueError(PROVIDER_SECRET)

    settings = Settings(database_url=url.render_as_string(hide_password=False), jwt_secret=JWT_SECRET, webhook_shared_secret=WEBHOOK_SECRET,
                        ravan_api_key=PROVIDER_SECRET, scheduler_enabled=False,
                        scheduler_lock_path=tmp_path / "test.scheduler.lock")
    app = create_app(settings, Integrations(webhook=handler))
    route = "/api/webhooks/call-status"
    with TestClient(app, backend_options={"loop_factory": loop_factory}) as client:
        for headers in ({}, {"X-Webhook-Secret": "wrong"}, {"Authorization": "Bearer example"}):
            assert client.post(route, headers=headers, json={"id": "rejected"}).status_code == 401
        headers = {"X-Webhook-Secret": WEBHOOK_SECRET, "Authorization": "Bearer malformed"}
        assert client.post(route, headers=headers, json={"id": "orphan"}).json() == {"received": True}
        assert client.post(route, headers=headers, json=[]).status_code == 422
        assert client.post(route, headers=headers, content=b"x" * (256 * 1024 + 1)).status_code == 413
        failure = client.post(route, headers=headers, json={"id": "rollback", "fail": True})
        assert failure.status_code == 503
        assert PROVIDER_SECRET not in failure.text and PROVIDER_SECRET not in caplog.text
        assert WEBHOOK_SECRET not in caplog.text
        with app.state.database.sessions() as db:
            assert db.scalars(select(CallEvent.provider_call_id)).all() == ["orphan"]


@pytest.mark.postgres
def test_unwired_adapters_are_visible(stack, create_user):
    _, headers = create_user("unwired")
    call = stack.client.post("/api/calls", headers=headers, json={"phone_number": "+14155550101"}).json()
    stack.app.state.integrations = Integrations()
    assert stack.client.get("/api/stats/live", headers=headers).status_code == 503
    assert stack.client.post(f"/api/calls/{call['id']}/cancel", headers=headers).status_code == 503
    assert stack.client.get(f"/api/calls/{call['id']}", headers=headers).json()["status"] == "queued"
    response = stack.client.post("/api/webhooks/call-status", headers={"X-Webhook-Secret": WEBHOOK_SECRET},
                                 json={"id": "orphan"})
    assert response.status_code == 503


@pytest.mark.postgres
def test_three_users_poll_every_two_seconds(stack, create_user):
    users = [create_user(f"browser{i}") for i in range(3)]
    for count, (_, headers) in enumerate(users, start=1):
        for _ in range(count):
            assert stack.client.post("/api/calls", headers=headers, json={"phone_number": "+14155550101"}).status_code == 201

    def poll(count, headers):
        for cycle in range(3):
            summary = stack.client.get("/api/stats/summary", headers=headers)
            page = stack.client.get("/api/calls", headers=headers, params={"page_size": 1})
            assert summary.json()["queued"] == page.json()["total"] == count
            assert len(page.json()["items"]) == 1
            if cycle < 2:
                sleep(2)

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(poll, count, headers) for count, (_, headers) in enumerate(users, start=1)]
        for future in futures:
            future.result(15)
    assert stack.client.get("/api/stats/global", headers=stack.admin).json()["queued"] == 6


@pytest.mark.postgres
def test_real_explain_plans(stack, create_user):
    user_id, _ = create_user("planner")
    with stack.engine.begin() as conn:
        batch_id = conn.scalar(text(
            "INSERT INTO batches (user_id,source,total_rows,valid_rows,invalid_rows)"
            " VALUES (:id,'csv',20000,20000,0) RETURNING id"
        ), {"id": user_id})
        conn.execute(text(
            "INSERT INTO call_requests (user_id,batch_id,phone_number,status,idempotency_key,dispatched_at)"
            " SELECT :uid,:batch,'+14155550101',"
            " CASE WHEN n <= 10 THEN 'queued' WHEN n <= 15 THEN 'dispatching' ELSE 'completed' END,"
            " 'plan-' || n, CASE WHEN n > 10 THEN now() - (n - 11) * interval '1 second' END"
            " FROM generate_series(1,20000) AS n"
        ), {"uid": user_id, "batch": batch_id})
        conn.execute(text("ANALYZE call_requests"))
        queries = [
            ("FIFO", "EXPLAIN (ANALYZE, BUFFERS) SELECT id FROM call_requests WHERE status='queued'"
             " AND user_id=:id ORDER BY id LIMIT 1 FOR UPDATE", "ix_calls_status_user_id"),
            ("concurrency", "EXPLAIN (ANALYZE, BUFFERS) SELECT count(*) FROM call_requests"
             " WHERE status IN ('dispatching','initiated','ringing','in_progress','unverified')", "ix_calls_status"),
            ("CPS", "EXPLAIN (ANALYZE, BUFFERS) SELECT count(*) FROM call_requests"
             " WHERE dispatched_at >= now() - interval '1 second'", "ix_calls_dispatched"),
        ]
        for label, query, expected_index in queries:
            plan = "\n".join(conn.execute(text(query), {"id": user_id}).scalars())
            print(f"{label}\n{plan}")
            assert expected_index in plan


@pytest.mark.postgres
def test_uvicorn_serves_real_http(pg, tmp_path):
    import os
    import socket
    import subprocess
    import sys
    from pathlib import Path
    from time import monotonic
    from urllib.error import URLError
    from urllib.request import urlopen

    url, _ = pg
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = os.environ | {"DATABASE_URL": url.render_as_string(hide_password=False), "JWT_SECRET": JWT_SECRET,
                        "SCHEDULER_ENABLED": "false"}
    backend = Path(__file__).resolve().parents[1]
    log = tmp_path / "uvicorn.log"
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--workers", "1",
             "--loop", "app.serve:loop_factory", "--host", "127.0.0.1", "--port", str(port)],
            cwd=backend, env=env, stdout=output, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        try:
            deadline = monotonic() + 10
            while monotonic() < deadline and process.poll() is None:
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
                        assert response.status == 200 and b'"database":"reachable"' in response.read()
                        return
                except URLError:
                    sleep(0.1)
            pytest.fail("Uvicorn failed to serve health: " + log.read_text(encoding="utf-8"))
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
