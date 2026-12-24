import asyncio
import json
from dataclasses import replace

import httpx
import pytest

import main
from queue_config import QueueSettings
from queue_scheduler import SECOND, Scheduler
from ravan_provider import BASE_URL, CREATE_PATH, DETAIL_PATH, RavanProvider, validate_live_settings
from test_queue import records, run, running, verify, wait_until

SESSION = "019eb7e0-075d-742b-91ea-94cddde0534a"
AGENT = "019eb7e0-075d-742b-91ea-94cddde0534b"
TEST_KEY = "fixture-ravan-key"
CONFIG = QueueSettings(mode="live", ravan_api_key=TEST_KEY, ravan_agent_id=AGENT,
                       ravan_from_phone="+14155550101", status_poll_interval=0.005)


def client_for(handler):
    return httpx.AsyncClient(base_url=BASE_URL, headers={"X-Api-Key": TEST_KEY},
                             transport=httpx.MockTransport(handler))


def accepted():
    return httpx.Response(200, json={"success": True, "message": "call created successfully",
                                     "data": {"access_token": "", "room_id": f"call_{SESSION}",
                                              "session_id": SESSION, "url": ""}})


def detail(status, session=SESSION):
    return httpx.Response(200, json={"success": True, "data": {"id": session, "status": status}})


@pytest.mark.parametrize("outcome", ["completed", "failed", "busy", "no_answer", "voicemail"])
def test_session_lifecycle_retains_slot_until_terminal(outcome):
    async def check():
        creation_started, accept_create = asyncio.Event(), asyncio.Event()
        polling, ongoing_checked, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()
        seen = []
        calls, events = records("AB"), []
        config = replace(CONFIG, concurrency=1)

        async def handle(request):
            seen.append(request)
            assert request.url.host == "api.ravan.ai" and request.headers["X-Api-Key"] == TEST_KEY
            if request.method == "POST":
                assert request.url.path == CREATE_PATH
                assert json.loads(request.content) == {
                    "type": "outbound_call", "agent_id": AGENT,
                    "from_phone_number": config.ravan_from_phone, "to_phone_number": "+123",
                }
                if not creation_started.is_set():
                    creation_started.set()
                    await accept_create.wait()
                return accepted()
            assert request.url.path == f"{DETAIL_PATH}/{SESSION}"
            gets = sum(req.method == "GET" for req in seen)
            if gets == 1:
                polling.set()
                return detail("dialing")
            if gets == 2:
                return detail("ringing")
            if gets == 3:
                return detail("connected")
            if gets == 4:
                return detail("ringing")
            ongoing_checked.set()
            await finish.wait()
            return detail(outcome)

        async with client_for(handle) as client:
            provider = RavanProvider(config, client)
            scheduler = Scheduler(calls, config, provider, observe=events.append)
            async with running(scheduler):
                await creation_started.wait()
                assert calls[0]["status"] == "active" and calls[1]["status"] == "queued"
                assert provider.session_ids == {}
                accept_create.set()
                await polling.wait()
                assert provider.session_ids == {1: SESSION}
                await ongoing_checked.wait()
                assert calls[0]["status"] == "active" and calls[0]["ended_at"] is None
                assert calls[1]["status"] == "queued"
                finish.set()
                await wait_until(lambda: calls[1]["status"] in {"completed", "failed"})
                ended = calls[0]["ended_at"]
                assert not scheduler.finalize(calls[0], outcome != "completed")
                assert calls[0]["ended_at"] == ended
        assert [call["status"] for call in calls] == ["completed" if outcome == "completed" else "failed"] * 2
        assert len(verify(events, config)) == 2
    run(check())


@pytest.mark.parametrize(("failure", "expected"), [
    ("invalid_key", "failed"), ("forbidden", "failed"), ("bad_request", "failed"),
    ("rate_limit", "failed"), ("server_error", "active"), ("connect", "active"),
    ("connect_timeout", "active"), ("read_timeout", "active"), ("deadline", "active"),
    ("missing_id", "active"), ("bad_id", "active"), ("bad_json", "active"),
])
def test_create_failures_are_classified_without_retry(failure, expected, caplog):
    async def check():
        requests = []
        calls = records("AB")
        config = replace(CONFIG, concurrency=1, request_timeout=0.025)
        statuses = {"invalid_key": 401, "forbidden": 403, "bad_request": 400,
                    "rate_limit": 429, "server_error": 503}
        errors = {"connect": httpx.ConnectError, "connect_timeout": httpx.ConnectTimeout,
                  "read_timeout": httpx.ReadTimeout}

        async def handle(request):
            requests.append(request)
            assert request.method == "POST"
            if failure in statuses:
                return httpx.Response(statuses[failure], text=TEST_KEY)
            if failure in errors:
                raise errors[failure](TEST_KEY, request=request)
            if failure == "deadline":
                await asyncio.sleep(5)
            if failure == "bad_json":
                return httpx.Response(200, text=TEST_KEY)
            body = {"success": True}
            if failure == "bad_id":
                body["session_id"] = "../outside"
            return httpx.Response(200, json=body)

        async with client_for(handle) as client:
            scheduler = Scheduler(calls, config, RavanProvider(config, client))
            async with running(scheduler):
                await wait_until(lambda: bool(requests) and not scheduler._workers)
                assert calls[0]["status"] == expected
                if expected == "active":
                    assert len(requests) == 1 and calls[1]["status"] == "queued"
                    assert calls[0]["ended_at"] is None
                else:
                    assert len(requests) == 2 and calls[1]["status"] == "failed"
    run(check())
    assert TEST_KEY not in caplog.text


def test_lookup_failures_and_mismatched_sessions_cannot_release_slot():
    async def check():
        calls, events = records("A"), []
        lookups = 0
        checked, finish = asyncio.Event(), asyncio.Event()

        async def handle(request):
            nonlocal lookups
            if request.method == "POST":
                return accepted()
            lookups += 1
            if lookups == 1:
                return httpx.Response(404)
            if lookups == 2:
                raise httpx.ReadTimeout("fixture timeout")
            if lookups == 3:
                return detail("completed", AGENT)
            if lookups == 4:
                return httpx.Response(200, json={"success": True, "data": []})
            checked.set()
            await finish.wait()
            return detail("completed")

        async with client_for(handle) as client:
            async with running(Scheduler(calls, CONFIG, RavanProvider(CONFIG, client), observe=events.append)):
                await checked.wait()
                assert calls[0]["status"] == "active" and calls[0]["ended_at"] is None
                finish.set()
                await wait_until(lambda: calls[0]["status"] == "completed")
        verify(events, CONFIG)
    run(check())


def test_live_mode_through_fastapi_uses_same_limits(monkeypatch):
    monkeypatch.setattr(main, "calls", [])
    monkeypatch.setenv("QUEUE_MODE", "live")
    monkeypatch.setenv("QUEUE_CPS_A", "1")
    monkeypatch.setenv("QUEUE_CONCURRENCY", "2")
    monkeypatch.setenv("RAVAN_API_KEY", TEST_KEY)
    monkeypatch.setenv("RAVAN_AGENT_ID", AGENT)
    monkeypatch.setenv("RAVAN_FROM_PHONE", CONFIG.ravan_from_phone)
    monkeypatch.setenv("RAVAN_STATUS_POLL_INTERVAL", "0.005")
    provider_sessions = ["019eb7e0-075d-742b-91ea-94cddde0534" + digit for digit in "123"]
    requests = []
    created_clients = []

    async def provider(request):
        assert request.url.host == "api.ravan.ai" and request.headers["X-Api-Key"] == TEST_KEY
        if request.method == "POST":
            session = provider_sessions[len(requests)]
            requests.append(session)
            return httpx.Response(200, json={"success": True, "session_id": session})
        return detail("completed", request.url.path.rsplit("/", 1)[-1])

    def mocked_client(**options):
        client = httpx.AsyncClient(transport=httpx.MockTransport(provider), **options)
        created_clients.append(client)
        return client

    monkeypatch.setattr(main, "AsyncClient", mocked_client)

    async def check():
        events = []
        async with main.app.router.lifespan_context(main.app):
            scheduler = main.app.state.scheduler
            scheduler.observe = events.append
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                         base_url="http://test") as client:
                for user in "AAB":
                    response = await client.post("/calls", json={"user_id": user, "phone": "+14155550109"})
                    assert response.status_code == 200
                await wait_until(lambda: all(call["status"] == "completed" for call in main.calls))
                public = (await client.get("/calls")).json()
                assert all(set(call) == {"id", "user_id", "phone", "status", "started_at", "ended_at"}
                           for call in public)
            starts = verify(events, scheduler.settings)
            assert [event.user_id for event in starts] == list("ABA")
            assert starts[-1].time_ns - starts[0].time_ns >= SECOND
        assert len(requests) == 3 and len(set(requests)) == 3
        assert created_clients[0].is_closed
    run(check())


def test_missing_credentials_refuse_live_start_and_sim_never_opens_http_client(monkeypatch):
    monkeypatch.setattr(main, "calls", [])
    monkeypatch.setenv("QUEUE_MODE", "live")
    monkeypatch.delenv("RAVAN_API_KEY", raising=False)

    def forbidden_client(**options):
        pytest.fail("External client must not be constructed")

    monkeypatch.setattr(main, "AsyncClient", forbidden_client)

    async def check():
        with pytest.raises(ValueError, match="RAVAN_API_KEY"):
            async with main.app.router.lifespan_context(main.app):
                pytest.fail("Missing key must prevent live activation")
        monkeypatch.setenv("QUEUE_MODE", "simulation")
        monkeypatch.setenv("QUEUE_SIMULATION_DELAY", "0.01")
        monkeypatch.setenv("QUEUE_SIMULATION_SUCCESS", "false")
        async with main.app.router.lifespan_context(main.app):
            call = main.add_call("A", "+123")
            await wait_until(lambda: call["status"] == "failed")
    run(check())


@pytest.mark.parametrize(("agent", "caller", "error"), [
    ("invalid", "+14155550101", "RAVAN_AGENT_ID"),
    (AGENT, "14155550101", "RAVAN_FROM_PHONE"),
])
def test_invalid_live_config(agent, caller, error):
    with pytest.raises(ValueError, match=error):
        validate_live_settings(replace(CONFIG, ravan_agent_id=agent, ravan_from_phone=caller))


def test_local_live_destination_validation_uses_no_transport():
    async def check():
        calls = records("A")
        calls[0]["phone"] = "123"

        def unexpected(request):
            pytest.fail("Invalid destination must not reach the provider")

        async with client_for(unexpected) as client:
            assert await RavanProvider(CONFIG, client)(calls[0]) is False
    run(check())


def test_webhook_finishes_call_without_polling(monkeypatch):
    monkeypatch.setattr(main, "calls", [])
    monkeypatch.setenv("QUEUE_MODE", "live")
    monkeypatch.setenv("RAVAN_API_KEY", TEST_KEY)
    monkeypatch.setenv("RAVAN_AGENT_ID", AGENT)
    monkeypatch.setenv("RAVAN_FROM_PHONE", CONFIG.ravan_from_phone)
    monkeypatch.setenv("RAVAN_WEBHOOK_TOKEN", "hook-secret")
    monkeypatch.setenv("RAVAN_STATUS_POLL_INTERVAL", "60")
    lookups = []

    async def provider(request):
        if request.method == "POST":
            return accepted()
        lookups.append(request)
        return detail("in_progress")

    monkeypatch.setattr(main, "AsyncClient",
                        lambda **options: httpx.AsyncClient(transport=httpx.MockTransport(provider), **options))

    def completed(session, status="busy"):
        return {"event": "call.completed", "org_id": "org",
                "data": {"call_session_id": session, "status": status}}

    async def check():
        async with main.app.router.lifespan_context(main.app):
            ravan = main.app.state.provider
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                         base_url="http://test") as client:
                await client.post("/calls", json={"user_id": "A", "phone": "+14155550109"})
                await wait_until(lambda: SESSION in ravan.waiters)
                assert main.calls[0]["status"] == "active"

                bad = await client.post("/webhooks/ravan?token=wrong", json=completed(SESSION))
                assert bad.status_code == 401 and main.calls[0]["status"] == "active"
                other = await client.post("/webhooks/ravan?token=hook-secret",
                                          json=completed("019eb7e0-075d-742b-91ea-94cddde05300"))
                assert other.json() == {"received": True, "updated": False}
                started = {"event": "call.started", "data": {"call_session_id": SESSION}}
                assert (await client.post("/webhooks/ravan?token=hook-secret", json=started)).json()["updated"] is False
                assert main.calls[0]["status"] == "active"

                camel_case = {"event": "call.completed", "data": {"callSessionId": SESSION, "status": "Busy"}}
                good = await client.post("/webhooks/ravan?token=hook-secret", json=camel_case)
                assert good.json() == {"received": True, "updated": True}
                await wait_until(lambda: main.calls[0]["status"] == "failed")
                ended = main.calls[0]["ended_at"]
                again = await client.post("/webhooks/ravan?token=hook-secret", json=completed(SESSION, "completed"))
                assert again.status_code == 200 and again.json()["updated"] is False
                assert main.calls[0]["status"] == "failed" and main.calls[0]["ended_at"] == ended
        assert lookups == []
    run(check())


def test_webhook_delivery_reasons():
    async def check():
        provider = RavanProvider(CONFIG, None)
        provider.session_ids[1] = SESSION
        provider.waiters[SESSION] = asyncio.get_running_loop().create_future()
        assert provider.deliver("019eb7e0-075d-742b-91ea-94cddde05300", "completed") == "unknown_session"
        assert provider.deliver(None, "completed") == "unknown_session"
        assert provider.deliver(SESSION, "in_progress") == "status_not_final"
        assert provider.deliver(SESSION.upper(), " No-Answer ") == "updated"
        assert provider.waiters[SESSION].result() is False
        del provider.waiters[SESSION]
        assert provider.deliver(SESSION, "completed") == "already_finished"
    run(check())
