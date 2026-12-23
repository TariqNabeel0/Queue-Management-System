from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.errors import APIError
from app.interfaces import Transition
from app.models import Batch, CallRequest, Status
from app.schemas import CSVResult, Rejection
from app.services.csv_service import ParsedCSV
from app.services.phone_validation import normalize_phone


def submit_single(db: Session, user_id: int, original: str) -> CallRequest:
    try:
        phone = normalize_phone(original)
    except ValueError as error:
        raise APIError(422, "invalid_phone_number", str(error)) from None
    batch = Batch(user_id=user_id, source="single", total_rows=1, valid_rows=1, invalid_rows=0)
    call = CallRequest(user_id=user_id, batch=batch, phone_number=phone, original_input=original,
                       status=Status.QUEUED)
    db.add(call)
    db.commit()
    return call


def submit_csv(db: Session, user_id: int, parsed: ParsedCSV) -> CSVResult:
    rejections = [Rejection(row=row.row, reason=row.reason) for row in parsed.rows if row.reason is not None]
    queued_count = len(parsed.rows) - len(rejections)
    batch = Batch(user_id=user_id, source="csv", file_name=parsed.filename, total_rows=len(parsed.rows),
                  valid_rows=queued_count, invalid_rows=len(rejections))
    db.add(batch)
    db.flush()
    db.execute(insert(CallRequest), [
        {"user_id": user_id, "batch_id": batch.id, "phone_number": row.normalized or "",
         "original_input": row.original, "invalid_reason": row.reason,
         "status": Status.QUEUED if row.reason is None else Status.INVALID}
        for row in parsed.rows
    ])
    db.commit()
    return CSVResult(batch_id=batch.id, queued_count=queued_count, rejected_count=len(rejections),
                     duplicate_count=parsed.duplicate_count, rejections=rejections)


def owned_call(db: Session, user_id: int, call_id: int, *, lock: bool = False) -> CallRequest:
    query = select(CallRequest).where(CallRequest.id == call_id, CallRequest.user_id == user_id)
    call = db.scalar(query.with_for_update() if lock else query)
    if call is None:
        raise APIError(404, "call_not_found", "Call not found")
    return call


def owned_batch(db: Session, user_id: int, batch_id: int) -> Batch:
    batch = db.scalar(select(Batch).where(Batch.id == batch_id, Batch.user_id == user_id))
    if batch is None:
        raise APIError(404, "batch_not_found", "Batch not found")
    return batch


def cancel_queued(db: Session, calls: list[CallRequest], transition: Transition | None) -> int:
    if calls and transition is None:
        raise APIError(503, "status_service_unavailable", "Call status service is unavailable")
    if transition is not None:
        for call in calls:
            transition(db, call, Status.CANCELED, source="user")
    db.commit()
    return len(calls)


def batch_status_counts(db: Session, user_id: int, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    rows = db.execute(
        select(CallRequest.batch_id, CallRequest.status, func.count())
        .where(CallRequest.user_id == user_id, CallRequest.batch_id.in_(ids))
        .group_by(CallRequest.batch_id, CallRequest.status)
    )
    result: dict[int, dict] = {}
    for batch_id, status, count in rows:
        result.setdefault(batch_id, {})[status] = count
    return result

