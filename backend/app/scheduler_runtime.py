import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from filelock import FileLock, Timeout

from app.database import Database
from app.interfaces import Scheduler

logger = logging.getLogger(__name__)


class SchedulerRuntime:
    def __init__(self, enabled: bool, lock_path: Path):
        self.enabled = enabled
        self.task: asyncio.Task | None = None
        self.last_tick_at: datetime | None = None
        self._last_tick_monotonic: float | None = None
        self._lock = FileLock(str(lock_path.resolve()), timeout=0)

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    @property
    def heartbeat_age(self) -> float | None:
        return None if self._last_tick_monotonic is None else monotonic() - self._last_tick_monotonic

    def heartbeat(self) -> None:
        self.last_tick_at = datetime.now(UTC)
        self._last_tick_monotonic = monotonic()

    def start(self, scheduler: Scheduler | None, database: Database) -> None:
        if not self.enabled or self.running:
            return
        if scheduler is None:
            raise RuntimeError("SCHEDULER_ENABLED requires a registered scheduler")
        if self.task is not None:
            raise RuntimeError("Stop the previous scheduler task before starting again")
        try:
            self._lock.acquire()
        except Timeout:
            raise RuntimeError("A scheduler already holds the local deployment lock") from None
        self.last_tick_at = None
        self._last_tick_monotonic = None
        try:
            self.task = asyncio.create_task(self._run(scheduler, database), name="call-scheduler")
        except BaseException:
            self._lock.release()
            raise

    async def _run(self, scheduler: Scheduler, database: Database) -> None:
        try:
            await scheduler(database.background_sessions, self.heartbeat)
        except Exception as exc:
            logger.error("Scheduler stopped with an error", extra={"error_type": type(exc).__name__})
        else:
            logger.error("Scheduler exited unexpectedly")

    async def stop(self) -> None:
        if self.task is None:
            return
        try:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        finally:
            self.task = None
            self._lock.release()

