from fastapi import APIRouter, Request

from app.errors import APIError
from app.schemas import GlobalSummary, LiveStats, Summary
from app.security import AdminUser, CurrentUser, DB
from app.services import stats_service

router = APIRouter(prefix="/stats", tags=["statistics"])


@router.get("/summary", response_model=Summary)
def summary(user: CurrentUser, db: DB):
    return stats_service.summary(db, user.id)


@router.get("/global", response_model=GlobalSummary)
def global_summary(admin: AdminUser, db: DB):
    return stats_service.global_summary(db)


@router.get("/live", response_model=LiveStats)
def live(user: CurrentUser, db: DB, request: Request):
    adapter = request.app.state.integrations.live_usage
    if adapter is None:
        raise APIError(503, "live_usage_unavailable", "Scheduler usage is unavailable")
    return adapter(db, user)

