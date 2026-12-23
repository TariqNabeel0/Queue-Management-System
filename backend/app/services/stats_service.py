from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CallRequest, FAILURES, OCCUPYING, Status, User
from app.schemas import GlobalSummary, Summary, UserSummary


def _counts():
    return (
        func.count(CallRequest.id).filter(CallRequest.status != Status.INVALID).label("submitted"),
        func.count(CallRequest.id).filter(CallRequest.status == Status.QUEUED).label("queued"),
        func.count(CallRequest.id).filter(CallRequest.status.in_(OCCUPYING)).label("active"),
        func.count(CallRequest.id).filter(CallRequest.status == Status.COMPLETED).label("completed"),
        func.count(CallRequest.id).filter(CallRequest.status.in_(FAILURES)).label("failed"),
    )


def summary(db: Session, user_id: int) -> Summary:
    row = db.execute(select(*_counts()).where(CallRequest.user_id == user_id)).mappings().one()
    return Summary(**row)


def global_summary(db: Session) -> GlobalSummary:
    rows = db.execute(
        select(User.id.label("user_id"), *_counts()).outerjoin(CallRequest, CallRequest.user_id == User.id)
        .group_by(User.id).order_by(User.id)
    ).mappings()
    users = [UserSummary(**row) for row in rows]
    totals = {field: sum(getattr(user, field) for user in users) for field in Summary.model_fields}
    return GlobalSummary(**totals, per_user=users)


def queue_depth(db: Session, offset: int, limit: int):
    users = select(User.id).order_by(User.id).offset(offset).limit(limit)
    rows = db.execute(
        select(User, func.count(CallRequest.id))
        .outerjoin(CallRequest, (CallRequest.user_id == User.id) & (CallRequest.status == Status.QUEUED))
        .where(User.id.in_(users)).group_by(User.id).order_by(User.id)
    ).all()
    return rows

