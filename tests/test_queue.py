import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from datetime import datetime

import httpx
import pytest

import main
from queue_config import QueueSettings
from queue_scheduler import SECOND, Scheduler, Simulator


def run(coroutine):
    return asyncio.run(asyncio.wait_for(coroutine, 12))


def records(users):
    return [{"id": i, "user_id": user, "phone": "+123", "status": "queued",
             "started_at": None, "ended_at": None}
            for i, user in enumerate(users, 1)]


async def wait_until(condition):
    async with asyncio.timeout(6):
        while not condition():
            await asyncio.sleep(0.002)


@asynccontextmanager
async def running(scheduler):
    task = asyncio.create_task(scheduler.run())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def verify(events, settings):
    starts = {}
    active = {}
    rows = {}
    for event in events:
        call_id, user, now = event.call_id, event.user_id, event.time_ns
        if event.status == "active":
            assert call_id not in rows, f"Duplicate dispatch {call_id}"
            active[call_id] = now
            recent = starts.setdefault(user, [])
            recent.append(now)
            cps = sum(now - SECOND < earlier <= now for earlier in recent)
            cap = settings.cps["ABC".index(user)]
            count = len(active)
            rows[call_id] = (user, now, cps, cap, count)
            assert cps <= cap and count <= settings.concurrency, (
                f"FAIL id={call_id} user={user} start_ns={now} cps={cps}/{cap} "
                f"active={count}/{settings.concurrency}"
            )
        else:
            start = active.pop(call_id)
            assert now >= start
            _, _, cps, cap, count = rows[call_id]
            print(f"PASS id={call_id} user={user} start_ns={start} end_ns={now} "
                  f"duration_ns={now-start} expected cps<={cap},active<={settings.concurrency} "
                  f"actual cps={cps},active={count} terminal={event.status}")
    assert not active, f"Unfinished calls in evidence: {active}"
    return [event for event in events if event.status == "active"]


@pytest.mark.parametrize(("users", "cps", "slots", "delay"), [
    pytest.param("AAA", (2, 2, 2), 1, 0.035, id="TC01-single-slot"),
    pytest.param("AAA", (1, 2, 2), 5, 0.035, id="TC02-spaced-starts"),
    pytest.param("AB", (1, 1, 2), 2, 0.035, id="TC03-independent-rates"),
    pytest.param("AA", (1, 2, 2), 1, 0.2, id="TC04-short-call"),
])
def test_real_simulation(users, cps, slots, delay):
    async def check():
        calls, events = records(users), []
        config = QueueSettings(cps=cps, concurrency=slots, simulation_delay=delay)
        scheduler = Scheduler(calls, config, Simulator(config), observe=events.append)
        async with running(scheduler):
            await wait_until(lambda: all(call["status"] == "completed" for call in calls))
        starts = verify(events, config)
        if users == "AB":
            assert starts[1].time_ns - starts[0].time_ns < SECOND
        elif cps[0] == 1:
            assert all(b.time_ns - a.time_ns >= SECOND for a, b in zip(starts, starts[1:]))
        if delay == 0.2:
            assert events[1].status == "completed" and events[1].time_ns < starts[1].time_ns
            assert events[1].time_ns - starts[0].time_ns >= 200_000_000
    run(check())


def test_TC06_TC07_TC10_mixed_durations():
    async def check():
        calls, events = records("AABC"), []
        config = QueueSettings()
        engines = {1: replace(config, simulation_delay=0.3),
                   2: replace(config, simulation_delay=0.04),
                   3: replace(config, simulation_delay=0.06),
                   4: replace(config, simulation_delay=0.25)}

        async def handle(call):
            return await Simulator(engines[call["id"]])(call)

        async with running(Scheduler(calls, config, handle, observe=events.append)):
            await wait_until(lambda: len(events) >= 3)
            assert [call["status"] for call in calls] == ["active", "queued", "active", "active"]
            await wait_until(lambda: calls[1]["status"] == "active")
            assert [call["status"] for call in calls] == ["active", "active", "completed", "active"]
            await wait_until(lambda: all(call["status"] == "completed" for call in calls))
        assert [event.call_id for event in verify(events, config)] == [1, 3, 4, 2]
    run(check())


def test_TC08_TC17_duplicate_and_conflicting_terminal_updates():
    calls, events = records("AB"), []
    settings = QueueSettings(concurrency=1)
    scheduler = Scheduler(calls, settings, Simulator(settings), clock=lambda: 0, observe=events.append)
    first = scheduler.claim_next()
    assert scheduler.finalize(first, False)
    ended = first["ended_at"]
    assert not scheduler.finalize(first, False)
    assert not scheduler.finalize(first, True)
    assert first["status"] == "failed" and first["ended_at"] == ended
    assert list(scheduler.starts["A"]) == [0]
    assert scheduler.claim_next() is calls[1]
    assert scheduler.finalize(calls[1], True)
    verify(events, settings)


def test_TC09_TC15_fairness_with_large_backlog():
    async def check():
        calls, events = records("A" * 100 + "BBCC"), []
        config = QueueSettings(cps=(100, 2, 2), concurrency=3, simulation_delay=0.001)
        async with running(Scheduler(calls, config, Simulator(config), observe=events.append)):
            await wait_until(lambda: all(call["status"] == "completed" for call in calls))
        starts = verify(events, config)
        assert [event.user_id for event in starts[:6]] == list("ABCABC")
        assert [event.call_id for event in starts if event.user_id == "A"] == list(range(1, 101))
        assert [call["id"] for call in calls] == list(range(1, 105))
    run(check())


def test_TC11_TC16_TC19_exact_boundary_and_cursor():
    calls, events = records("AABCC"), []
    settings = QueueSettings(cps=(1, 1, 1), concurrency=1)
    now = 0
    scheduler = Scheduler(calls, settings, Simulator(settings), clock=lambda: now, observe=events.append)
    assert scheduler.claim_next() is calls[0]
    assert scheduler.claim_next() is None and scheduler.cursor == 1
    scheduler.finalize(calls[0], True)
    assert scheduler.claim_next() is calls[2]
    scheduler.finalize(calls[2], True)
    assert scheduler.claim_next() is calls[3]
    scheduler.finalize(calls[3], False)
    now = SECOND - 1
    assert scheduler.claim_next() is None
    now = SECOND
    assert scheduler.claim_next() is calls[1]
    scheduler.finalize(calls[1], True)
    assert scheduler.claim_next() is calls[4]
    scheduler.finalize(calls[4], True)
    verify(events, settings)


def test_TC12_TC13_TC18_idle_errors_and_shutdown():
    async def check():
        calls, events = [], []
        checks = 0

        def clock():
            nonlocal checks
            checks += 1
            return 0

        async def handler(call):
            if call["id"] == 1:
                raise RuntimeError("fixture failure")
            await asyncio.Event().wait()

        settings = QueueSettings(concurrency=1, poll_interval=0.025)
        scheduler = Scheduler(calls, settings, handler, clock=clock, observe=events.append)
        async with running(scheduler):
            await asyncio.sleep(0.085)
            assert 1 <= checks <= 5
            with pytest.raises(RuntimeError, match="already running"):
                await scheduler.run()
            calls.extend(records("AB"))
            scheduler.notify()
            await wait_until(lambda: calls[1]["status"] == "active")
            assert calls[0]["status"] == "failed"
        assert not scheduler._workers and not scheduler._running
        assert calls[1]["status"] == "failed"
        verify(events, settings)
    run(check())


def test_TC05_TC14_TC15_TC20_TC21_http_routes(monkeypatch):
    monkeypatch.setenv("QUEUE_MODE", "simulation")
    monkeypatch.setenv("QUEUE_CPS_A", "1")
    monkeypatch.setenv("QUEUE_CPS_B", "8")
    monkeypatch.setenv("QUEUE_CONCURRENCY", "5")
    monkeypatch.setenv("QUEUE_SIMULATION_DELAY", "0.025")
    monkeypatch.setattr(main, "calls", [])

    async def check():
        async with main.app.router.lifespan_context(main.app):
            scheduler = main.app.state.scheduler
            with pytest.raises(RuntimeError, match="already running"):
                async with main.app.router.lifespan_context(main.app):
                    pytest.fail("The same app must reject overlapping lifespans")
            events = []
            scheduler.observe = events.append
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                         base_url="http://test") as client:
                assert (await client.get("/calls")).json() == []
                one = await client.post("/calls", json={"user_id": "A", "phone": " +123 "})
                assert one.json() == {"id": 1, "user_id": "A", "phone": "+123", "status": "queued",
                                      "started_at": None, "ended_at": None}
                upload = await client.post("/calls/upload", data={"user_id": "A"},
                                           files={"file": ("test.csv", "phone\n+456\nbad\n\n")})
                assert upload.json() == {"accepted": 1, "skipped": 1}
                responses = await asyncio.gather(*[
                    client.post("/calls", json={"user_id": "B", "phone": str(i)})
                    for i in range(8)
                ])
                assert sorted(response.json()["id"] for response in responses) == list(range(3, 11))
                assert (await client.post("/calls", json={"user_id": "Z", "phone": "123"})).status_code == 400
                assert (await client.post("/calls", json={"user_id": "A", "phone": "bad"})).status_code == 400
                for invalid in ("wrong\n123", "phone\nbad"):
                    response = await client.post("/calls/upload", data={"user_id": "C"},
                                                 files={"file": ("bad.csv", invalid)})
                    assert response.status_code == 400
                await wait_until(lambda: all(call["status"] == "completed" for call in main.calls))
                rows = (await client.get("/calls")).json()
                assert [call["id"] for call in rows] == list(range(1, 11))
                for call in rows:
                    start, end = call["started_at"], call["ended_at"]
                    assert len(start) == len(end) == 24 and start.endswith("Z") and end.endswith("Z")
                    assert datetime.fromisoformat(start) <= datetime.fromisoformat(end)
            starts = verify(events, scheduler.settings)
            a = [event.time_ns for event in starts if event.user_id == "A"]
            assert len(a) == 2 and a[1] - a[0] >= SECOND
            assert isinstance(scheduler.handler, Simulator)
        assert main.app.state.scheduler is None
    run(check())


@pytest.mark.parametrize("changes", [
    {"cps": (1, -1, 1)}, {"concurrency": -1}, {"poll_interval": float("nan")},
    {"simulation_delay": 0}, {"mode": "other"}, {"request_timeout": float("inf")},
])
def test_settings_reject_invalid_values(changes):
    with pytest.raises(ValueError):
        QueueSettings(**changes)


def test_settings_environment(monkeypatch):
    monkeypatch.setenv("QUEUE_CPS_C", "0")
    monkeypatch.setenv("QUEUE_SIMULATION_SUCCESS", "false")
    monkeypatch.setenv("RAVAN_API_KEY", "fixture-secret")
    settings = QueueSettings.from_env()
    assert settings.cps == (2, 2, 0) and not settings.simulation_success
    assert "fixture-secret" not in repr(settings)
