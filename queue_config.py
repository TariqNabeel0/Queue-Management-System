"""Environment configuration for the single-process call scheduler."""

from dataclasses import dataclass, field
from math import isfinite
from os import environ
from uuid import UUID


@dataclass(frozen=True)
class QueueSettings:
    cps: tuple[int, int, int] = (2, 2, 2)
    concurrency: int = 3
    poll_interval: float = 0.025
    simulation_delay: float = 2.0
    simulation_success: bool = True
    mode: str = "simulation"
    ravan_api_key: str = field(default="", repr=False)
    ravan_from_phone: str = ""
    ravan_agent_id: str = ""
    request_timeout: float = 10.0
    status_poll_interval: float = 2.0
    ravan_webhook_token: str = field(default="", repr=False)
    ravan_org_id: UUID | None = None

    def __post_init__(self):
        if len(self.cps) != 3 or any(type(rate) is not int or rate < 0 for rate in self.cps):
            raise ValueError("Set one non-negative integer CPS for each demo user")
        if type(self.concurrency) is not int or self.concurrency < 0:
            raise ValueError("QUEUE_CONCURRENCY must be a non-negative integer")
        for name in ("poll_interval", "simulation_delay", "request_timeout", "status_poll_interval"):
            value = getattr(self, name)
            if type(value) not in (float, int) or not isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive finite number")
        if type(self.simulation_success) is not bool:
            raise ValueError("Simulation outcome must be a boolean")
        if self.mode not in {"simulation", "live"}:
            raise ValueError("QUEUE_MODE must be simulation or live")

    @classmethod
    def from_env(cls):
        def number(name, default, parse):
            try:
                return parse(environ.get(name, str(default)))
            except ValueError:
                raise ValueError(f"{name} must be a valid number") from None

        success = environ.get("QUEUE_SIMULATION_SUCCESS", "true").strip().lower()
        if success not in {"true", "false"}:
            raise ValueError("QUEUE_SIMULATION_SUCCESS must be true or false")
        org_id = environ.get("RAVAN_ORG_ID", "").strip()
        try:
            ravan_org_id = UUID(org_id) if org_id else None
        except ValueError:
            raise ValueError("RAVAN_ORG_ID must be an organization UUID") from None
        return cls(
            cps=tuple(number(f"QUEUE_CPS_{user}", 2, int) for user in "ABC"),
            concurrency=number("QUEUE_CONCURRENCY", 3, int),
            poll_interval=number("QUEUE_POLL_INTERVAL", 0.025, float),
            simulation_delay=number("QUEUE_SIMULATION_DELAY", 2.0, float),
            simulation_success=success == "true",
            mode=environ.get("QUEUE_MODE", "simulation").strip().lower(),
            ravan_api_key=environ.get("RAVAN_API_KEY", "").strip(),
            ravan_from_phone=environ.get("RAVAN_FROM_PHONE", "").strip(),
            ravan_agent_id=environ.get("RAVAN_AGENT_ID", "").strip(),
            request_timeout=number("RAVAN_REQUEST_TIMEOUT", 10.0, float),
            status_poll_interval=number("RAVAN_STATUS_POLL_INTERVAL", 2.0, float),
            ravan_webhook_token=environ.get("RAVAN_WEBHOOK_TOKEN", "").strip(),
            ravan_org_id=ravan_org_id,
        )
