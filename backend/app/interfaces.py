from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from app.models import CallRequest, Status, User
from app.schemas import LiveStats


class Transition(Protocol):
    def __call__(self, db: Session, call: CallRequest, target: Status, *, source: str) -> None:
        """Apply and audit a transition inside the caller's transaction and row lock."""


Scheduler = Callable[[async_sessionmaker[AsyncSession], Callable[[], None]], Awaitable[None]]
WebhookHandler = Callable[[AsyncSession, dict], Awaitable[None]]
LiveUsage = Callable[[Session, User], LiveStats]


@dataclass(frozen=True)
class Integrations:
    transition: Transition | None = None
    scheduler: Scheduler | None = None
    webhook: WebhookHandler | None = None
    live_usage: LiveUsage | None = None

