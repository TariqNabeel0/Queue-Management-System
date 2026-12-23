from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, File, Path, Query, Request, UploadFile
from sqlalchemy import func, select

from app.errors import APIError
from app.models import Batch, CallEvent, CallRequest, Status
from app.schemas import (
    BatchOutput, CallDetail, CallOutput, CancelBatchOutput, CSVResult, EventOutput, Page, SubmitCall,
)
from app.security import CurrentUser, DB
from app.services import call_service as service
from app.services.csv_service import parse_csv
from app.services.presentation import call_output

router = APIRouter(tags=["calls and batches"])
ResourceID = Annotated[int, Path(ge=1, le=2_147_483_647)]
PageNumber = Annotated[int, Query(ge=1, le=1_000_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
BatchFilter = Annotated[int | None, Query(ge=1, le=2_147_483_647)]


@router.post("/calls", response_model=CallOutput, status_code=201)
def submit(payload: SubmitCall, user: CurrentUser, db: DB, request: Request):
    return call_output(request, service.submit_single(db, user.id, payload.phone_number))


@router.post("/calls/upload", response_model=CSVResult)
def upload(file: Annotated[UploadFile, File()], user: CurrentUser, db: DB):
    return service.submit_csv(db, user.id, parse_csv(file))


@router.get("/calls", response_model=Page[CallOutput])
def list_calls(
    user: CurrentUser, db: DB, request: Request, page: PageNumber = 1, page_size: PageSize = 25,
    status: Status | None = None, batch_id: BatchFilter = None,
    date_from: datetime | None = None, date_to: datetime | None = None,
):
    conditions = [CallRequest.user_id == user.id]
    if status is not None:
        conditions.append(CallRequest.status == status)
    if batch_id is not None:
        service.owned_batch(db, user.id, batch_id)
        conditions.append(CallRequest.batch_id == batch_id)
    for date in (date_from, date_to):
        if date is not None and date.utcoffset() is None:
            raise APIError(422, "invalid_date", "Date filters require a timezone")
    if date_from is not None and date_to is not None and date_from >= date_to:
        raise APIError(422, "invalid_date_range", "date_from must be before date_to")
    if date_from is not None:
        conditions.append(CallRequest.queued_at >= date_from)
    if date_to is not None:
        conditions.append(CallRequest.queued_at < date_to)
    total = db.scalar(select(func.count()).select_from(CallRequest).where(*conditions))
    rows = db.scalars(
        select(CallRequest).where(*conditions).order_by(CallRequest.queued_at.desc(), CallRequest.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )
    return Page[CallOutput](items=[call_output(request, row) for row in rows], total=total,
                            page=page, page_size=page_size)


@router.get("/calls/{call_id}", response_model=CallDetail)
def detail(call_id: ResourceID, user: CurrentUser, db: DB, request: Request):
    call = service.owned_call(db, user.id, call_id)
    events = db.scalars(
        select(CallEvent).where(CallEvent.call_request_id == call.id).order_by(CallEvent.received_at, CallEvent.id)
    )
    return CallDetail(**call_output(request, call).model_dump(),
                      events=[EventOutput.model_validate(event) for event in events])


@router.post("/calls/{call_id}/cancel", response_model=CallOutput)
def cancel(call_id: ResourceID, user: CurrentUser, db: DB, request: Request):
    call = service.owned_call(db, user.id, call_id, lock=True)
    if call.status == Status.CANCELED:
        return call_output(request, call)
    if call.status != Status.QUEUED:
        raise APIError(409, "call_not_queued", "Only queued calls can be canceled")
    service.cancel_queued(db, [call], request.app.state.integrations.transition)
    return call_output(request, call)


@router.get("/batches", response_model=Page[BatchOutput])
def list_batches(user: CurrentUser, db: DB, page: PageNumber = 1, page_size: PageSize = 25):
    total = db.scalar(select(func.count()).select_from(Batch).where(Batch.user_id == user.id))
    batches = db.scalars(
        select(Batch).where(Batch.user_id == user.id).order_by(Batch.created_at.desc(), Batch.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    counts = service.batch_status_counts(db, user.id, [batch.id for batch in batches])
    return Page[BatchOutput](
        items=[
            BatchOutput(id=batch.id, source=batch.source, file_name=batch.file_name,
                        total_rows=batch.total_rows, valid_rows=batch.valid_rows, invalid_rows=batch.invalid_rows,
                        created_at=batch.created_at, status_counts=counts.get(batch.id, {}))
            for batch in batches
        ],
        total=total, page=page, page_size=page_size,
    )


@router.post("/batches/{batch_id}/cancel", response_model=CancelBatchOutput)
def cancel_batch(batch_id: ResourceID, user: CurrentUser, db: DB, request: Request):
    service.owned_batch(db, user.id, batch_id)
    calls = db.scalars(
        select(CallRequest).where(CallRequest.batch_id == batch_id, CallRequest.user_id == user.id,
                                  CallRequest.status == Status.QUEUED)
        .order_by(CallRequest.id).with_for_update()
    ).all()
    count = service.cancel_queued(db, list(calls), request.app.state.integrations.transition)
    return CancelBatchOutput(batch_id=batch_id, canceled_count=count)

