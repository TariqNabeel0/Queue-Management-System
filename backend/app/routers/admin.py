from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.models import CallRequest, FAILURES, User
from app.routers.calls import PageNumber, PageSize, ResourceID
from app.schemas import Failure, OverrideInput, OverrideOutput, Page, QueueDepth, SettingsOutput, SettingsUpdate
from app.security import AdminUser, DB
from app.services import settings_admin, stats_service
from app.services.presentation import call_output

router = APIRouter(prefix="/admin", tags=["administration"])


@router.get("/settings", response_model=SettingsOutput)
def get_settings(admin: AdminUser, db: DB):
    return settings_admin.read_settings(db)


@router.put("/settings", response_model=SettingsOutput)
def put_settings(payload: SettingsUpdate, admin: AdminUser, db: DB):
    return settings_admin.update_settings(db, payload.model_dump(exclude_unset=True), admin.id)


@router.get("/users", response_model=Page[QueueDepth])
def users(admin: AdminUser, db: DB, page: PageNumber = 1, page_size: PageSize = 25):
    total = db.scalar(select(func.count()).select_from(User))
    rows = stats_service.queue_depth(db, (page - 1) * page_size, page_size)
    items = [QueueDepth(id=user.id, email=user.email, full_name=user.full_name, role=user.role,
                        created_at=user.created_at, is_active=user.is_active, queue_depth=depth,
                        personal_cps_override=user.personal_cps_override)
             for user, depth in rows]
    return Page[QueueDepth](items=items, total=total, page=page, page_size=page_size)


@router.put("/users/{user_id}/cps", response_model=OverrideOutput)
def override(user_id: ResourceID, payload: OverrideInput, admin: AdminUser, db: DB):
    user, effective = settings_admin.update_override(db, user_id, payload.personal_cps_override)
    return OverrideOutput(user_id=user.id, personal_cps_override=user.personal_cps_override,
                          effective_personal_cps=effective)


@router.get("/failures", response_model=Page[Failure])
def failures(admin: AdminUser, db: DB, request: Request, page: PageNumber = 1, page_size: PageSize = 25):
    conditions = CallRequest.status.in_(FAILURES)
    total = db.scalar(select(func.count()).select_from(CallRequest).where(conditions))
    rows = db.scalars(
        select(CallRequest).where(conditions).order_by(CallRequest.updated_at.desc(), CallRequest.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )
    items = [Failure(user_id=row.user_id, **call_output(request, row).model_dump()) for row in rows]
    return Page[Failure](items=items, total=total, page=page, page_size=page_size)

