from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import Status


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RegisterInput(LoginInput):
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=200)

    @field_validator("password")
    @classmethod
    def password_strength(cls, value: str) -> str:
        if not any(char.isalpha() for char in value) or not any(char.isdigit() for char in value):
            raise ValueError("Use at least one letter and one digit")
        return value


class UserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str | None
    role: str
    created_at: datetime


class CurrentUserOutput(UserOutput):
    personal_cps_override: int | None
    effective_personal_cps: int


class TokenOutput(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class SubmitCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone_number: str = Field(max_length=128)


class CallOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    batch_id: int
    phone_number: str
    original_input: str | None
    status: Status
    invalid_reason: str | None
    provider_call_id: str | None
    attempt_count: int
    queued_at: datetime
    claimed_at: datetime | None
    dispatched_at: datetime | None
    answered_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int | None
    last_error: str | None
    updated_at: datetime


class EventOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    event_type: str
    mapped_status: str | None
    received_at: datetime


class CallDetail(CallOutput):
    events: list[EventOutput]


class Rejection(BaseModel):
    row: int
    reason: str


class CSVResult(BaseModel):
    batch_id: int
    queued_count: int
    rejected_count: int
    duplicate_count: int
    rejections: list[Rejection]


class BatchOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    file_name: str | None
    total_rows: int
    valid_rows: int
    invalid_rows: int
    created_at: datetime
    status_counts: dict[Status, int]


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class CancelBatchOutput(BaseModel):
    batch_id: int
    canceled_count: int


class Summary(BaseModel):
    submitted: int
    queued: int
    active: int
    completed: int
    failed: int


class UserSummary(Summary):
    user_id: int


class GlobalSummary(Summary):
    per_user: list[UserSummary]


class QueueDepth(UserOutput):
    is_active: bool
    personal_cps_override: int | None
    queue_depth: int


class Failure(CallOutput):
    user_id: int


CPS = Annotated[int, Field(strict=True, ge=0, le=1000)]
Capacity = Annotated[int, Field(strict=True, ge=0, le=10000)]
Duration = Annotated[int, Field(strict=True, ge=1, le=86400)]
Percentage = Annotated[int, Field(strict=True, ge=0, le=100)]


class SettingsValues(BaseModel):
    model_config = ConfigDict(extra="forbid")

    global_cps: CPS
    personal_cps: CPS
    global_concurrency: Capacity
    scheduler_enabled: bool = Field(strict=True)
    provider_mode: Literal["mock", "live"]
    mock_min_duration_seconds: Duration
    mock_max_duration_seconds: Duration
    mock_failure_rate_percent: Percentage
    stale_call_timeout_seconds: Duration
    dispatch_claim_timeout_seconds: Duration


class OverrideInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    personal_cps_override: CPS | None


class OverrideOutput(OverrideInput):
    user_id: int
    effective_personal_cps: int


class SettingAudit(BaseModel):
    updated_at: datetime
    updated_by: int | None


class SettingsOutput(SettingsValues):
    audit: dict[str, SettingAudit]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["reachable", "unreachable"]
    scheduler_enabled: bool
    scheduler_running: bool
    scheduler_last_tick_at: datetime | None
    scheduler_heartbeat_age_seconds: float | None


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    global_cps: CPS | None = None
    personal_cps: CPS | None = None
    global_concurrency: Capacity | None = None
    scheduler_enabled: Annotated[bool, Field(strict=True)] | None = None
    provider_mode: Literal["mock", "live"] | None = None
    mock_min_duration_seconds: Duration | None = None
    mock_max_duration_seconds: Duration | None = None
    mock_failure_rate_percent: Percentage | None = None
    stale_call_timeout_seconds: Duration | None = None
    dispatch_claim_timeout_seconds: Duration | None = None

class Usage(BaseModel):
    used: int = Field(ge=0)
    limit: int = Field(ge=0)


class LiveStats(BaseModel):
    global_cps: Usage
    personal_cps: Usage
    global_concurrency: Usage
    scheduler_running: bool
    scheduler_last_tick_at: datetime | None = None
    scheduler_paused: bool = False
    provider_mode: Literal["mock", "live"]
