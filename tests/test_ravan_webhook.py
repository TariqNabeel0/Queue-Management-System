import asyncio
import logging
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
import pytest

import main
from ravan_provider import DETAIL_PATH
from test_queue import run, verify, wait_until
from test_ravan import BASE_URL, CONFIG, TEST_KEY, detail

PATH = "/webhooks/ravan"
SESSIONS = [str(UUID(int=i)) for i in range(1, 5)]
ORG = str(UUID(int=10))


def event(session=SESSIONS[0], status="completed", org=ORG):
    return {"event": "call.completed", "org_id": org,
            "data": {"call_session_id": session, "status": status}}


def live_event(session=SESSIONS[0], status="completed", org=ORG):
    return {
        "event": "call_completed",
        "call_type": "outbound",
        "agent_name": "Example agent",
        "call_session": {
            "id": session, "status": status, "organization_id": org,
            "disconnect_reason": "agent_hangup", "recording_url": "https://example.test/recording",
        },
        "post_call_analysis": None,
        "transcriptions": "Private fixture text",
    }


@asynccontextmanager
async def app_with_provider(monkeypatch, handler, *, interval="60", token="", cps_a="1", org=""):
    monkeypatch.setattr(main, "calls", [])
    for key, value in {
        "QUEUE_MODE": "live", "QUEUE_CONCURRENCY": "1", "QUEUE_CPS_A": cps_a,
        "QUEUE_CPS_B": "2", "QUEUE_CPS_C": "2", "RAVAN_API_KEY": TEST_KEY,
        "RAVAN_AGENT_ID": CONFIG.ravan_agent_id, "RAVAN_FROM_PHONE": CONFIG.ravan_from_phone,
        "RAVAN_STATUS_POLL_INTERVAL": interval, "RAVAN_WEBHOOK_TOKEN": token,
        "RAVAN_REQUEST_TIMEOUT": "4", "RAVAN_ORG_ID": org,
    }.items():
        monkeypatch.setenv(key, value)

    def provider_client(**options):
        assert options["base_url"] == BASE_URL
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **options)

    monkeypatch.setattr(main, "AsyncClient", provider_client)
    async with main.app.router.lifespan_context(main.app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://test") as client:
            yield client, main.app.state.scheduler


def accepted(session):
    return httpx.Response(200, json={"success": True, "data": {"session_id": session}})


async def enqueue(client, users):
    for user in users:
        result = await client.post("/calls", json={"user_id": user, "phone": "+14155550109"})
        assert result.status_code == 200


@pytest.mark.parametrize("status", ["completed", "failed", "busy", "no_answer", "voicemail"])
@pytest.mark.parametrize("payload", [event, live_event], ids=["documented", "live"])
def test_event_verifies_status_and_dispatches_next_eligible_call(monkeypatch, status, payload):
    async def check():
        creates, lookups, events = [], [], []

        async def provider(request):
            assert request.headers["X-Api-Key"] == TEST_KEY
            if request.method == "POST":
                session = SESSIONS[len(creates)]
                creates.append(session)
                return accepted(session)
            session = request.url.path.removeprefix(DETAIL_PATH + "/")
            lookups.append(session)
            return detail(status, session)

        async with app_with_provider(monkeypatch, provider) as (client, scheduler):
            scheduler.observe = events.append
            await enqueue(client, "AAB")
            await wait_until(lambda: scheduler.handler.session_ids == {1: SESSIONS[0]})
            assert [row["status"] for row in main.calls] == ["active", "queued", "queued"]
            assert (await client.post(PATH, json=payload(status=status))).status_code == 200
            await wait_until(lambda: scheduler.handler.session_ids == {3: SESSIONS[1]})
            assert main.calls[0]["status"] == ("completed" if status == "completed" else "failed")
            assert main.calls[1]["status"] == "queued"
            ended = main.calls[0]["ended_at"]
            assert (await client.post(PATH, json=payload(status="failed"))).status_code == 200
            assert (await client.post(PATH, json=payload(SESSIONS[1], status))).status_code == 200
            await wait_until(lambda: main.calls[2]["ended_at"] is not None)
            await wait_until(lambda: scheduler.handler.session_ids == {2: SESSIONS[2]})
            assert (await client.post(PATH, json=payload(SESSIONS[2], status))).status_code == 200
            await wait_until(lambda: main.calls[1]["ended_at"] is not None)
            assert main.calls[0]["ended_at"] == ended
            assert lookups == SESSIONS[:3]
            assert [item.call_id for item in verify(events, scheduler.settings)] == [1, 3, 2]

    run(check())


def test_live_webhook_releases_one_slot_after_authenticated_confirmation(monkeypatch, caplog):
    caplog.set_level(logging.INFO)

    async def check():
        lookup_started, confirm_status = asyncio.Event(), asyncio.Event()
        created = []

        async def provider(request):
            assert request.headers["X-Api-Key"] == TEST_KEY
            if request.method == "POST":
                session = SESSIONS[len(created)]
                created.append(session)
                return accepted(session)
            assert request.url.path == f"{DETAIL_PATH}/{SESSIONS[0]}"
            lookup_started.set()
            await confirm_status.wait()
            return detail("completed", SESSIONS[0])

        async with app_with_provider(monkeypatch, provider) as (client, scheduler):
            await enqueue(client, "AB")
            await wait_until(lambda: scheduler.handler.session_ids == {1: SESSIONS[0]})
            assert [row["status"] for row in main.calls] == ["active", "queued"]
            payload = live_event(status="failed")
            assert (await client.post(PATH, json=payload)).json() == {"received": True}
            await asyncio.wait_for(lookup_started.wait(), timeout=3)
            assert (await client.post(PATH, json=payload)).status_code == 200
            assert [row["status"] for row in main.calls] == ["active", "queued"]
            confirm_status.set()
            await wait_until(lambda: scheduler.handler.session_ids == {2: SESSIONS[1]})
            assert [row["status"] for row in main.calls] == ["completed", "active"]
            assert main.calls[1]["started_at"] >= main.calls[0]["ended_at"]
            assert caplog.text.count(
                "provider_terminal_confirmed call_id=1 trigger=webhook provider_status=completed"
            ) == 1
            assert "Private fixture text" not in caplog.text
            assert TEST_KEY not in caplog.text

    run(check())


@pytest.mark.parametrize(
    ("payload", "session_field", "id_field"),
    [(event, "data", "call_session_id"), (live_event, "call_session", "id")],
    ids=["documented", "live"],
)
def test_invalid_unauthorized_and_unknown_hints_do_not_query_provider(
    monkeypatch, payload, session_field, id_field,
):
    async def check():
        lookups = []

        async def provider(request):
            if request.method == "POST":
                return accepted(SESSIONS[0])
            lookups.append(request)
            assert request.headers["X-Api-Key"] == TEST_KEY
            return httpx.Response(200, json={"success": True, "data": {
                "id": SESSIONS[0], "status": "completed", "organization_id": ORG,
            }})

        async with app_with_provider(monkeypatch, provider, token="fixture-token", org=ORG) as (
            client, scheduler,
        ):
            await enqueue(client, "A")
            await wait_until(lambda: bool(scheduler.handler.session_ids))
            assert (await client.post(PATH, json=payload())).status_code == 401
            wrong = {"X-Ravan-Webhook-Token": "wrong"}
            assert (await client.post(PATH, json=payload(), headers=wrong)).status_code == 401
            headers = {"X-Ravan-Webhook-Token": "fixture-token"}
            missing_id = payload()
            del missing_id[session_field][id_field]
            invalid_event = {**payload(), "event": "room_started"}
            conflicting_id = {**payload(), "call_session_id": SESSIONS[1]}
            for invalid in (
                missing_id, payload("invalid"), payload(status="ringing"), invalid_event,
                conflicting_id, payload(org="invalid"),
            ):
                result = await client.post(PATH, json=invalid, headers=headers)
                assert result.status_code == 422
                assert "Private fixture text" not in result.text
                assert "input" not in result.text
            bad_json = await client.post(PATH, content='{"transcriptions":"Private fixture text"', headers={
                **headers, "Content-Type": "application/json",
            })
            assert bad_json.status_code == 422 and "Private fixture text" not in bad_json.text
            assert (await client.post(PATH, json=payload(org=SESSIONS[1]), headers=headers)).status_code == 403
            assert (await client.post(PATH, json=payload(SESSIONS[1]), headers=headers)).status_code == 200
            assert main.calls[0]["status"] == "active" and not lookups
            assert (await client.post(PATH, json=payload(), headers=headers)).status_code == 200
            await wait_until(lambda: main.calls[0]["status"] == "completed")
            assert len(lookups) == 1

    run(check())


def test_early_hint_is_correlated_after_create_acknowledgement(monkeypatch):
    async def check():
        creating, acknowledge = asyncio.Event(), asyncio.Event()

        async def provider(request):
            if request.method == "POST":
                creating.set()
                await acknowledge.wait()
                return accepted(SESSIONS[0])
            assert request.url.path == f"{DETAIL_PATH}/{SESSIONS[0]}"
            return detail("busy", SESSIONS[0])

        async with app_with_provider(monkeypatch, provider) as (client, scheduler):
            await enqueue(client, "A")
            await creating.wait()
            assert (await client.post(PATH, json=event())).status_code == 200
            assert scheduler.handler.session_ids == {} and main.calls[0]["status"] == "active"
            acknowledge.set()
            await wait_until(lambda: main.calls[0]["status"] == "failed")

    run(check())


def test_inflight_poll_races_with_duplicate_hints_and_finalizes_once(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="ravan_provider")

    async def check():
        polling, finish = asyncio.Event(), asyncio.Event()
        lookups, events = [], []

        async def provider(request):
            if request.method == "POST":
                return accepted(SESSIONS[0])
            lookups.append(request)
            polling.set()
            await finish.wait()
            return detail("no_answer", SESSIONS[0])

        async with app_with_provider(monkeypatch, provider, interval="0.01") as (client, scheduler):
            scheduler.observe = events.append
            await enqueue(client, "A")
            await polling.wait()
            responses = await asyncio.gather(*(client.post(PATH, json=live_event()) for _ in range(5)))
            assert all(response.status_code == 200 for response in responses)
            assert main.calls[0]["status"] == "active"
            finish.set()
            await wait_until(lambda: main.calls[0]["status"] == "failed")
            assert len(lookups) == 1
            assert [item.status for item in events] == ["active", "failed"]
            assert "provider_terminal_confirmed call_id=1 trigger=polling provider_status=no_answer" in caplog.text

    run(check())


def test_missing_webhook_completes_through_polling(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="ravan_provider")

    async def check():
        async def provider(request):
            assert request.headers["X-Api-Key"] == TEST_KEY
            if request.method == "POST":
                return accepted(SESSIONS[0])
            assert request.url.path == f"{DETAIL_PATH}/{SESSIONS[0]}"
            return detail("completed", SESSIONS[0])

        async with app_with_provider(monkeypatch, provider, interval="0.01") as (client, _):
            await enqueue(client, "A")
            await wait_until(lambda: main.calls[0]["status"] == "completed")
            assert "provider_terminal_confirmed call_id=1 trigger=polling provider_status=completed" in caplog.text

    run(check())


@pytest.mark.parametrize("trigger", ["webhook", "polling"])
@pytest.mark.parametrize(("status", "reason", "expected"), [
    ("completed", "user_hangup", "completed"),
    ("completed", "customer_hangup", "completed"),
    ("no_answer", "dial_no_answer", "failed"),
])
def test_recipient_hangup_and_unanswered_call_outcomes(monkeypatch, trigger, status, reason, expected):
    async def check():
        async def provider(request):
            assert request.headers["X-Api-Key"] == TEST_KEY
            if request.method == "POST":
                return accepted(SESSIONS[0])
            assert request.url.path == f"{DETAIL_PATH}/{SESSIONS[0]}"
            return httpx.Response(200, json={"success": True, "data": {
                "id": SESSIONS[0], "status": status, "disconnect_reason": reason,
            }})

        interval = "60" if trigger == "webhook" else "0.02"
        async with app_with_provider(monkeypatch, provider, interval=interval) as (client, scheduler):
            await enqueue(client, "A")
            if trigger == "webhook":
                await wait_until(lambda: bool(scheduler.handler.session_ids))
                assert (await client.post(PATH, json=live_event())).status_code == 200
            await wait_until(lambda: main.calls[0]["ended_at"] is not None)
            assert main.calls[0]["status"] == expected

    run(check())


@pytest.mark.parametrize("first_reply", ["timeout", "wrong_session", "wrong_org", "ongoing"])
def test_unconfirmed_hint_keeps_slot_until_fallback_poll(monkeypatch, first_reply):
    async def check():
        second_lookup, finish = asyncio.Event(), asyncio.Event()
        lookups = 0

        async def provider(request):
            nonlocal lookups
            if request.method == "POST":
                return accepted(SESSIONS[0])
            lookups += 1
            if lookups == 1:
                if first_reply == "timeout":
                    raise httpx.ReadTimeout("fixture")
                if first_reply == "wrong_session":
                    return detail("completed", SESSIONS[1])
                if first_reply == "wrong_org":
                    return httpx.Response(200, json={"success": True, "data": {
                        "id": SESSIONS[0], "status": "completed", "organization_id": SESSIONS[1],
                    }})
                return detail("connected", SESSIONS[0])
            second_lookup.set()
            await finish.wait()
            return httpx.Response(200, json={"success": True, "data": {
                "id": SESSIONS[0], "status": "completed", "organization_id": ORG,
            }})

        org = ORG if first_reply == "wrong_org" else ""
        async with app_with_provider(monkeypatch, provider, interval="0.1", org=org) as (client, scheduler):
            await enqueue(client, "A")
            await wait_until(lambda: bool(scheduler.handler.session_ids))
            assert (await client.post(PATH, json=live_event())).status_code == 200
            await second_lookup.wait()
            assert main.calls[0]["status"] == "active"
            finish.set()
            await wait_until(lambda: main.calls[0]["status"] == "completed")
            assert lookups == 2

    run(check())
