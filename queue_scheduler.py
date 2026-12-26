"""Round-robin dispatch and lifecycle for the in-memory call list."""

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic_ns

from queue_config import QueueSettings

logger = logging.getLogger(__name__)
USERS = ("A", "B", "C")
SECOND = 1_000_000_000
Handler = Callable[[dict], Awaitable[bool | None]]


def utc_timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class CallEvent:
    call_id: int
    user_id: str
    status: str
    time_ns: int


class Simulator:
    def __init__(self, settings: QueueSettings):
        self.delay = settings.simulation_delay
        self.success = settings.simulation_success

    async def __call__(self, call: dict) -> bool:
        deadline = monotonic_ns() + int(self.delay * SECOND)
        while (remaining := deadline - monotonic_ns()) > 0:
            await asyncio.sleep(remaining / SECOND)
        return self.success


class Scheduler:
    """All queue mutations are synchronous on the application's event loop."""

    def __init__(self, calls: list[dict], settings: QueueSettings, handler: Handler,
                 *, clock: Callable[[], int] = monotonic_ns,
                 observe: Callable[[CallEvent], None] | None = None,
                 on_change: Callable[[dict], None] | None = None):
        self.calls = calls
        self.settings = settings
        self.handler = handler
        self.clock = clock
        self.observe = observe
        self.on_change = on_change
        self.heartbeat = None
        self.starts = {user: deque() for user in USERS}
        self.cursor = 0
        self._wake = asyncio.Event()
        self._workers: set[asyncio.Task] = set()
        self._running = False
        self._waiting: str | None = None
        self._capped: set[str] = set()

    def notify(self) -> None:
        self._wake.set()

    def _emit(self, call: dict, time_ns: int) -> None:
        if self.on_change is not None:
            self.on_change(call)
        if self.observe is not None:
            self.observe(CallEvent(call["id"], call["user_id"], call["status"], time_ns))

    def _wait_reason(self, reason: str | None) -> None:
        if reason == "concurrency" and self._waiting != reason:
            logger.info("dispatch_wait reason=global_concurrency")
        self._waiting = reason

    def _prune_starts(self, now: int) -> None:
        for history in self.starts.values():
            while history and now - history[0] >= SECOND:
                history.popleft()

    def snapshot(self):
        """Read scheduler state without claiming slots or moving the cursor."""
        now = self.clock()
        active = [call for call in self.calls if call["status"] == "active"]
        queued = [call for call in self.calls if call["status"] == "queued"]
        available = max(0, self.settings.concurrency - len(active))
        cps = {user: {"used": sum(now - start < SECOND for start in self.starts[user]),
                      "limit": self.settings.cps[index]} for index, user in enumerate(USERS)}
        eligible = []
        for offset in range(len(USERS)):
            user = USERS[(self.cursor + offset) % len(USERS)]
            first = next((call for call in queued if call["user_id"] == user), None)
            if first and cps[user]["used"] < cps[user]["limit"]:
                eligible.append(first["id"])
        working = {task.get_name() for task in self._workers if not task.done()}
        return {"active": active, "queued": queued, "occupied": len(active),
                "capacity": self.settings.concurrency, "available": available, "cps": cps,
                "next_eligible": eligible[:available], "running": self._running,
                "heartbeat": self.heartbeat, "waiting_reason": self._waiting,
                "unverified": [call["id"] for call in active if f"call-{call['id']}" not in working]}

    def claim_next(self) -> dict | None:
        if sum(call["status"] == "active" for call in self.calls) >= self.settings.concurrency:
            self._prune_starts(self.clock())
            self._wait_reason("concurrency")
            return None

        oldest = {}
        for call in self.calls:
            if call["status"] == "queued":
                oldest.setdefault(call["user_id"], call)
                if len(oldest) == len(USERS):
                    break
        now = self.clock()
        self._prune_starts(now)
        for offset in range(len(USERS)):
            index = (self.cursor + offset) % len(USERS)
            user = USERS[index]
            history = self.starts[user]
            if user not in oldest:
                self._capped.discard(user)
                continue
            if len(history) >= self.settings.cps[index]:
                if user not in self._capped:
                    logger.info("dispatch_skip user_id=%s reason=personal_cps", user)
                self._capped.add(user)
                continue
            self._capped.discard(user)
            call = oldest[user]
            call["status"] = "active"
            call["started_at"] = utc_timestamp()
            history.append(now)
            self.cursor = (index + 1) % len(USERS)
            self._wait_reason(None)
            self._emit(call, now)
            logger.info("call_dispatched call_id=%s user_id=%s", call["id"], user)
            return call
        self._wait_reason("unavailable")
        return None

    def finalize(self, call: dict, success: bool) -> bool:
        if call["status"] != "active":
            logger.info("terminal_update_ignored call_id=%s status=%s", call["id"], call["status"])
            return False
        call["status"] = "completed" if success else "failed"
        call["ended_at"] = utc_timestamp()
        self._emit(call, self.clock())
        logger.info("call_finalized call_id=%s user_id=%s status=%s",
                    call["id"], call["user_id"], call["status"])
        self.notify()
        return True

    async def _execute(self, call: dict) -> None:
        try:
            success = await self.handler(call)
        except Exception as error:
            logger.warning("call_handler_error call_id=%s error_type=%s", call["id"], type(error).__name__)
            success = False if self.settings.mode == "simulation" else None
        if success is None:
            logger.warning("provider_outcome_uncertain call_id=%s slot_retained=true", call["id"])
        else:
            self.finalize(call, success)

    async def run(self) -> None:
        if self._running:
            raise RuntimeError("A scheduler is already running for this queue")
        self._running = True
        try:
            while True:
                self.heartbeat = utc_timestamp()
                self._wake.clear()
                while (call := self.claim_next()) is not None:
                    worker = asyncio.create_task(self._execute(call), name=f"call-{call['id']}")
                    self._workers.add(worker)
                    worker.add_done_callback(self._workers.discard)
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=self.settings.poll_interval)
                except TimeoutError:
                    pass
        finally:
            for worker in self._workers:
                worker.cancel()
            await asyncio.gather(*self._workers, return_exceptions=True)
            self._workers.clear()
            if self.settings.mode == "simulation":
                for call in self.calls:
                    if call["status"] == "active":
                        self.finalize(call, False)
            self._running = False
