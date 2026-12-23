from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Status(StrEnum):
    INVALID = "invalid"
    QUEUED = "queued"
    DISPATCHING = "dispatching"
    INITIATED = "initiated"
    RINGING = "ringing"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    BUSY = "busy"
    NO_ANSWER = "no_answer"
    CANCELED = "canceled"
    UNVERIFIED = "unverified"


OCCUPYING = (Status.DISPATCHING, Status.INITIATED, Status.RINGING, Status.IN_PROGRESS, Status.UNVERIFIED)
FAILURES = (Status.FAILED, Status.BUSY, Status.NO_ANSWER)
STATUSES_SQL = ", ".join(f"'{status.value}'" for status in Status)
TIMESTAMP = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'admin')", name="ck_users_role"),
        CheckConstraint("personal_cps_override >= 0", name="ck_users_cps"),
        CheckConstraint("email = lower(email)", name="ck_users_email_normalized"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    full_name: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, server_default="user")
    personal_cps_override: Mapped[int | None]
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())

    batches: Mapped[list["Batch"]] = relationship(back_populates="user")


class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (
        CheckConstraint("source IN ('single', 'csv')", name="ck_batches_source"),
        CheckConstraint("valid_rows >= 0 AND invalid_rows >= 0 AND total_rows = valid_rows + invalid_rows",
                        name="ck_batches_counts"),
        Index("ix_batches_user_created", "user_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    source: Mapped[str] = mapped_column(Text)
    file_name: Mapped[str | None] = mapped_column(Text)
    total_rows: Mapped[int]
    valid_rows: Mapped[int]
    invalid_rows: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())

    user: Mapped[User] = relationship(back_populates="batches")
    calls: Mapped[list["CallRequest"]] = relationship(back_populates="batch")


class CallRequest(Base):
    __tablename__ = "call_requests"
    __table_args__ = (
        CheckConstraint(f"status IN ({STATUSES_SQL})", name="ck_calls_status"),
        CheckConstraint("attempt_count >= 0 AND (duration_seconds IS NULL OR duration_seconds >= 0)",
                        name="ck_calls_counts"),
        Index("ix_calls_status_user_id", "status", "user_id", "id"),
        Index("ix_calls_dispatched", "dispatched_at"),
        Index("ix_calls_status", "status"),
        Index("ix_calls_user_queued", "user_id", "queued_at", "id"),
        Index("ix_calls_batch_status", "batch_id", "status", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    phone_number: Mapped[str] = mapped_column(Text)
    original_input: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=Status.QUEUED.value)
    invalid_reason: Mapped[str | None] = mapped_column(Text)
    provider_call_id: Mapped[str | None] = mapped_column(Text, unique=True)
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True, default=lambda: uuid4().hex)
    attempt_count: Mapped[int] = mapped_column(Integer, server_default="0")
    queued_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())
    claimed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    dispatched_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    answered_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    ended_at: Mapped[datetime | None] = mapped_column(TIMESTAMP)
    duration_seconds: Mapped[int | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now(), onupdate=func.now())

    user: Mapped[User] = relationship()
    batch: Mapped[Batch] = relationship(back_populates="calls")
    events: Mapped[list["CallEvent"]] = relationship(back_populates="call")


class CallEvent(Base):
    __tablename__ = "call_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_request_id: Mapped[int | None] = mapped_column(ForeignKey("call_requests.id"))
    provider_call_id: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    provider_status: Mapped[str | None] = mapped_column(Text)
    mapped_status: Mapped[str | None] = mapped_column(Text)
    provider_event_id: Mapped[str | None] = mapped_column(Text)
    raw_payload: Mapped[dict | None] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())

    call: Mapped[CallRequest | None] = relationship(back_populates="events")


Index("ix_events_call_received", CallEvent.call_request_id, CallEvent.received_at, CallEvent.id)
Index("ix_events_orphan", CallEvent.provider_call_id, postgresql_where=CallEvent.call_request_id.is_(None))
Index(
    "uq_events_provider_event", CallEvent.provider_call_id, CallEvent.provider_event_id, unique=True,
    postgresql_where=CallEvent.provider_event_id.is_not(None),
)
Index(
    "uq_events_call_status_second", CallEvent.call_request_id, CallEvent.provider_status,
    func.date_trunc("second", func.timezone("UTC", CallEvent.received_at)), unique=True,
    postgresql_where=CallEvent.provider_event_id.is_(None),
)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, server_default=func.now())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    updated_by_user: Mapped[User | None] = relationship()

