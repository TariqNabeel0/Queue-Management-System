from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event

import jwt
import pytest
from sqlalchemy import func, inspect, select, text, update

from app.models import Batch, CallEvent, CallRequest, Status, User
from app.security import TOKEN_ISSUER
from app.seed import seed_user
from conftest import JWT_SECRET, PASSWORD, PROVIDER_SECRET

pytestmark = pytest.mark.postgres
PHONE = "+14155550101"


def submit(stack, headers, phone=PHONE):
    response = stack.client.post("/api/calls", headers=headers, json={"phone_number": phone})
    assert response.status_code == 201, response.text
    return response.json()


def csv_upload(stack, headers, payload, filename="test.csv"):
    return stack.client.post("/api/calls/upload", headers=headers, files={"file": (filename, payload, "text/csv")})


def test_schema_and_seed(pg_database):
    _, engine = pg_database
    schema = inspect(engine)
    assert set(schema.get_table_names()) == {
        "users", "batches", "call_requests", "call_events", "app_settings", "alembic_version",
    }
    indexes = {index["name"] for index in schema.get_indexes("call_requests")}
    assert {"ix_calls_status_user_id", "ix_calls_dispatched", "ix_calls_status", "ix_calls_user_queued",
            "ix_calls_batch_status"} <= indexes
    assert {constraint["column_names"][0] for constraint in schema.get_unique_constraints("call_requests")} == {
        "idempotency_key", "provider_call_id",
    }
    assert {constraint["referred_table"] for constraint in schema.get_foreign_keys("call_requests")} == {
        "users", "batches",
    }
    assert {constraint["name"] for constraint in schema.get_check_constraints("users")} == {
        "ck_users_role", "ck_users_email_normalized", "ck_users_cps",
    }
    event_indexes = {index["name"]: index for index in schema.get_indexes("call_events")}
    assert event_indexes["uq_events_provider_event"]["unique"]
    assert event_indexes["uq_events_call_status_second"]["unique"]


def test_auth_and_seed_idempotency(stack, create_user):
    user_id, user = create_user("operator")
    assert stack.client.get("/api/auth/me", headers=user).json()["effective_personal_cps"] == 2
    with stack.app.state.database.sessions.begin() as db:
        stored = db.get(User, user_id)
        hashed = stored.password_hash
        assert hashed.startswith("$argon2id$") and PASSWORD not in hashed
        assert seed_user(db, "OPERATOR@example.com", "replacement-123", "admin") is None
        assert db.get(User, user_id).role == "user"
        assert db.get(User, user_id).password_hash == hashed
    duplicate = stack.client.post("/api/auth/register",
                                 json={"email": "OPERATOR@example.com", "password": PASSWORD})
    assert duplicate.status_code == 409
    wrong = stack.client.post("/api/auth/login", json={"email": "operator@example.com", "password": "wrong"})
    missing = stack.client.post("/api/auth/login", json={"email": "absent@example.com", "password": "wrong"})
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json() == missing.json()
    with stack.app.state.database.sessions.begin() as db:
        db.get(User, user_id).is_active = False
    assert stack.client.get("/api/auth/me", headers=user).status_code == 401


@pytest.mark.parametrize("payload", [
    {"email": "invalid", "password": PASSWORD},
    {"email": "operator@example.com", "password": "weak"},
    {"email": "operator@example.com"},
    {"email": "operator@example.com", "password": PASSWORD, "role": "admin"},
])
def test_registration_validation(stack, payload):
    response = stack.client.post("/api/auth/register", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert PASSWORD not in response.text


def test_token_validation_and_admin_matrix(stack, create_user):
    user_id, user = create_user("viewer")
    now = datetime.now(UTC)
    expired = jwt.encode({"sub": str(user_id), "iss": TOKEN_ISSUER, "iat": now - timedelta(minutes=2),
                          "exp": now - timedelta(minutes=1)}, JWT_SECRET, algorithm="HS256")
    for headers in ({}, {"Authorization": "Bearer malformed"}, {"Authorization": f"Bearer {expired}"}):
        assert stack.client.get("/api/auth/me", headers=headers).status_code == 401
    for method, route, body in (
        ("GET", "/api/admin/settings", None),
        ("PUT", "/api/admin/settings", {"global_cps": 2}),
        ("GET", "/api/admin/users", None),
        ("PUT", f"/api/admin/users/{user_id}/cps", {"personal_cps_override": None}),
        ("GET", "/api/admin/failures", None),
        ("GET", "/api/stats/global", None),
    ):
        assert stack.client.request(method, route, headers=user, json=body).status_code == 403


def test_csv_500_row_submission_and_aggregates(stack, create_user):
    user_id, headers = create_user("bulk")
    payload = "phone_number\n" + "\n".join(f"+1415555{line:04d}" for line in range(500)) + "\ninvalid\n"
    response = csv_upload(stack, headers, payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert (result["queued_count"], result["rejected_count"], result["duplicate_count"]) == (500, 1, 0)
    assert result["rejections"][0]["row"] == 502
    with stack.app.state.database.sessions() as db:
        batch = db.get(Batch, result["batch_id"])
        assert (batch.user_id, batch.total_rows, batch.valid_rows, batch.invalid_rows) == (user_id, 501, 500, 1)
        rows = db.scalars(select(CallRequest).where(CallRequest.batch_id == batch.id)).all()
        assert len({row.idempotency_key for row in rows}) == 501
        assert all(row.dispatched_at is None and row.provider_call_id is None for row in rows)
        invalid = [row for row in rows if row.status == Status.INVALID]
        assert len(invalid) == 1 and invalid[0].invalid_reason
        assert db.scalar(select(func.count()).select_from(CallEvent)) == 0
    page = stack.client.get("/api/calls", headers=headers, params={"page_size": 3, "status": "queued",
                                                                   "batch_id": result["batch_id"]}).json()
    assert page["total"] == 500 and len(page["items"]) == 3
    assert stack.client.get("/api/stats/summary", headers=headers).json() == {
        "submitted": 500, "queued": 500, "active": 0, "completed": 0, "failed": 0,
    }
    page2 = stack.client.get("/api/calls", headers=headers, params={"page_size": 3, "page": 2,
                                                                    "status": "queued"}).json()
    assert {row["id"] for row in page["items"]}.isdisjoint(row["id"] for row in page2["items"])
    batch_page = stack.client.get("/api/batches", headers=headers).json()
    assert batch_page["items"][0]["status_counts"] == {"queued": 500, "invalid": 1}


def test_persistence_of_rejected_and_duplicate_uploads(stack, create_user):
    _, headers = create_user("duplicates")
    bad = csv_upload(stack, headers, b'phone_number\n"unterminated')
    assert bad.status_code == 422
    with stack.app.state.database.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Batch)) == 0
    ok = csv_upload(stack, headers, "phone_number\n+14155550101\n+1(415)555-0101\n")
    assert (ok.json()["queued_count"], ok.json()["duplicate_count"]) == (2, 1)
    for value in ("bad", "+111"):
        response = stack.client.post("/api/calls", headers=headers, json={"phone_number": value})
        assert response.json()["error"]["code"] == "invalid_phone_number"


def test_history_and_cancellation_ownership(stack, create_user):
    uid, owner = create_user("owner")
    _, outsider = create_user("outsider")
    call = submit(stack, owner, " +1 (415) 555-0101 ")
    other = submit(stack, owner)
    assert call["phone_number"] == PHONE
    call_route = f"/api/calls/{call['id']}"
    batch_route = f"/api/batches/{call['batch_id']}/cancel"
    assert stack.client.get(call_route, headers=outsider).status_code == 404
    assert stack.client.post(call_route + "/cancel", headers=outsider).status_code == 404
    assert stack.client.post(batch_route, headers=outsider).status_code == 404
    assert stack.client.get("/api/calls", headers=outsider, params={"batch_id": call["batch_id"]}).status_code == 404
    assert stack.client.get("/api/calls", headers=outsider).json()["total"] == 0
    assert stack.client.get("/api/batches", headers=outsider).json()["total"] == 0
    assert stack.client.get("/api/calls", headers=owner, params={"page_size": 101}).status_code == 422
    assert stack.client.get("/api/calls", headers=owner, params={"date_from": "2020-01-01T00:00:00"}).status_code == 422
    for _ in range(2):
        assert stack.client.post(call_route + "/cancel", headers=owner).json()["status"] == "canceled"
    assert len(stack.client.get(call_route, headers=owner).json()["events"]) == 1
    assert stack.client.post(batch_route, headers=owner).json()["canceled_count"] == 0
    depth = stack.client.get("/api/admin/users", headers=stack.admin).json()
    assert next(row["queue_depth"] for row in depth["items"] if row["id"] == uid) == 1
    assert stack.client.post(f"/api/batches/{other['batch_id']}/cancel", headers=owner).json()["canceled_count"] == 1


@pytest.mark.parametrize("claim_first", [True, False])
def test_claim_cancel_race(stack, create_user, claim_first):
    _, headers = create_user("racer")
    call = submit(stack, headers)
    call_id = call["id"]
    lock_taken, release, contender_ready = Event(), Event(), Event()
    cancel_url = f"/api/calls/{call_id}/cancel"

    def claim(hold=False):
        with stack.app.state.database.sessions.begin() as db:
            if not hold:
                contender_ready.set()
            statement = update(CallRequest).where(CallRequest.id == call_id, CallRequest.status == Status.QUEUED)
            won = db.execute(statement.values(status=Status.DISPATCHING, claimed_at=func.now())).rowcount
            if hold:
                lock_taken.set()
                assert release.wait(10)
            return won

    if not claim_first:
        transition = stack.app.state.integrations.transition

        def held_transition(*args, **kwargs):
            lock_taken.set()
            assert release.wait(10)
            transition(*args, **kwargs)

        from app.interfaces import Integrations
        stack.app.state.integrations = Integrations(transition=held_transition)

    with ThreadPoolExecutor(max_workers=2) as pool:
        if claim_first:
            claim_result = pool.submit(claim, True)
            assert lock_taken.wait(5)
            cancel_result = pool.submit(stack.client.post, cancel_url, headers=headers)
        else:
            cancel_result = pool.submit(stack.client.post, cancel_url, headers=headers)
            assert lock_taken.wait(5)
            claim_result = pool.submit(claim)
            assert contender_ready.wait(5)
        release.set()
        cancel_status = cancel_result.result(10).status_code
        claim_count = claim_result.result(10)
    assert (claim_count, cancel_status) == ((1, 409) if claim_first else (0, 200))
    with stack.app.state.database.sessions() as db:
        assert db.get(CallRequest, call_id).status == (Status.DISPATCHING if claim_first else Status.CANCELED)
        assert db.scalar(select(func.count()).select_from(CallEvent)) == (0 if claim_first else 1)


def test_settings_audits_and_override_consistency(stack, create_user):
    user_id, headers = create_user("override")
    settings = "/api/admin/settings"
    override = f"/api/admin/users/{user_id}/cps"
    assert stack.client.get(settings, headers=stack.admin).json()["global_cps"] == 5
    for payload in ({"global_cps": -1}, {"global_cps": 1.3}, {"global_cps": 1001},
                    {"global_cps": "5"}, {"global_cps": True}, {"global_cps": None},
                    {"personal_cps": 6}, {"mock_min_duration_seconds": 301}, {"unexpected": 2}):
        assert stack.client.put(settings, headers=stack.admin, json=payload).status_code == 422
    assert stack.client.put(override, headers=stack.admin, json={"personal_cps_override": 6}).status_code == 422
    assert stack.client.put(override, headers=stack.admin, json={"personal_cps_override": 4}).status_code == 200
    assert stack.client.get("/api/auth/me", headers=headers).json()["effective_personal_cps"] == 4
    assert stack.client.put(settings, headers=stack.admin, json={"global_cps": 3}).status_code == 409
    cleared = stack.client.put(override, headers=stack.admin, json={"personal_cps_override": None})
    assert cleared.json()["effective_personal_cps"] == 2
    call = submit(stack, headers)
    changed = stack.client.put(settings, headers=stack.admin, json={"global_cps": 0, "personal_cps": 0,
                                                                    "global_concurrency": 0})
    assert changed.status_code == 200, changed.text
    result = changed.json()
    assert result["global_cps"] == result["personal_cps"] == result["global_concurrency"] == 0
    assert result["audit"]["global_cps"]["updated_by"] == stack.admin_id
    assert result["audit"]["mock_failure_rate_percent"]["updated_by"] is None
    assert datetime.fromisoformat(result["audit"]["global_cps"]["updated_at"]) <= datetime.now(UTC)
    assert stack.client.get(f"/api/calls/{call['id']}", headers=headers).json()["status"] == "queued"


def test_failure_timeline_redaction_and_status_totals(stack, create_user):
    user_id, owner = create_user("timeline")
    _, outsider = create_user("bystander")
    failed, active, completed = [submit(stack, owner) for _ in range(3)]
    now = datetime.now(UTC)
    with stack.app.state.database.sessions.begin() as db:
        row = db.get(CallRequest, failed["id"])
        row.status, row.duration_seconds, row.attempt_count = Status.FAILED, 23, 2
        row.provider_call_id = "provider-01"
        row.last_error = f"Provider rejected credential {PROVIDER_SECRET}"
        db.add_all([
            CallEvent(call=row, source="poll", event_type="terminal", mapped_status=Status.FAILED,
                      raw_payload={"key": PROVIDER_SECRET}, received_at=now),
            CallEvent(call=row, source="scheduler", event_type="dispatch_attempt", mapped_status=Status.DISPATCHING,
                      received_at=now - timedelta(seconds=1)),
        ])
        db.get(CallRequest, active["id"]).status = Status.UNVERIFIED
        db.get(CallRequest, completed["id"]).status = Status.COMPLETED
    detail = stack.client.get(f"/api/calls/{failed['id']}", headers=owner)
    assert detail.status_code == 200 and PROVIDER_SECRET not in detail.text
    data = detail.json()
    assert (data["provider_call_id"], data["duration_seconds"], data["attempt_count"]) == ("provider-01", 23, 2)
    assert [event["event_type"] for event in data["events"]] == ["dispatch_attempt", "terminal"]
    assert all("raw_payload" not in event for event in data["events"])
    assert stack.client.get(f"/api/calls/{failed['id']}", headers=outsider).status_code == 404
    failures = stack.client.get("/api/admin/failures", headers=stack.admin)
    assert failures.json()["items"][0]["last_error"].endswith("[redacted]")
    assert PROVIDER_SECRET not in failures.text
    summary = stack.client.get("/api/stats/summary", headers=owner).json()
    assert summary == {"submitted": 3, "queued": 0, "active": 1, "completed": 1, "failed": 1}
    global_data = stack.client.get("/api/stats/global", headers=stack.admin).json()
    assert {key: global_data[key] for key in summary} == summary
    assert next(row for row in global_data["per_user"] if row["user_id"] == user_id)["active"] == 1



def test_upload_request_size_limit(stack, create_user):
    _, headers = create_user("oversize")
    payload = b"phone_number\n" + b"x" * (3 * 1024 * 1024)
    response = csv_upload(stack, headers, payload)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"
    assert stack.client.get("/api/batches", headers=headers).json()["total"] == 0


def test_concurrent_global_and_override_updates(stack, create_user):
    from threading import Barrier

    user_id, _ = create_user("simultaneous")
    start = Barrier(2)

    def put(path, payload):
        start.wait(timeout=5)
        response = stack.client.put(path, headers=stack.admin, json=payload)
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        global_update = pool.submit(put, "/api/admin/settings", {"global_cps": 3})
        user_update = pool.submit(put, f"/api/admin/users/{user_id}/cps", {"personal_cps_override": 4})
        results = (global_update.result(10), user_update.result(10))
    assert results in {(200, 422), (409, 200)}
    with stack.app.state.database.sessions() as db:
        user = db.get(User, user_id)
        observed_cps = stack.client.get("/api/admin/settings", headers=stack.admin).json()["global_cps"]
        assert user.personal_cps_override is None or user.personal_cps_override <= observed_cps


def test_pool_recovers_after_postgres_connection_terminated(stack):
    pool = stack.app.state.database.engine
    with pool.connect() as conn:
        backend = conn.scalar(text("SELECT pg_backend_pid()"))
    with stack.engine.begin() as conn:
        assert conn.scalar(text("SELECT pg_terminate_backend(:backend)"), {"backend": backend})
    response = stack.client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["database"] == "reachable"


def test_migration_seed_and_round_trip(pg_database):
    from alembic import command
    from alembic.config import Config
    from conftest import BACKEND_DIR
    from app.setting_defaults import DEFAULT_SETTINGS

    _, engine = pg_database
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    # PostgreSQL rolls back this test's DDL and data changes together.
    with engine.connect() as conn, conn.begin() as transaction:
        config.attributes["connection"] = conn
        command.downgrade(config, "base")
        assert "users" not in inspect(conn).get_table_names()
        command.upgrade(config, "head")
        rows = dict(conn.execute(text("SELECT key, value FROM app_settings")).tuples().all())
        expected = {key: str(value).lower() if isinstance(value, bool) else str(value)
                    for key, value in DEFAULT_SETTINGS.items()}
        assert rows == expected
        command.check(config)
        transaction.rollback()


def test_live_usage_adapter_contract(stack, create_user):
    from app.interfaces import Integrations
    from app.schemas import LiveStats, Usage
    from app.services.settings_admin import read_settings

    first_id, first = create_user("first")
    _, second = create_user("second")

    def live(db, user):
        settings = read_settings(db)
        return LiveStats(
            global_cps=Usage(used=2, limit=settings.global_cps),
            personal_cps=Usage(used=int(user.id == first_id), limit=settings.personal_cps),
            global_concurrency=Usage(used=2, limit=settings.global_concurrency),
            scheduler_running=True,
            provider_mode=settings.provider_mode,
        )

    stack.app.state.integrations = Integrations(live_usage=live)
    for mode in ("mock", "live"):
        assert stack.client.put("/api/admin/settings", headers=stack.admin, json={"provider_mode": mode}).status_code == 200
        a = stack.client.get("/api/stats/live", headers=first).json()
        b = stack.client.get("/api/stats/live", headers=second).json()
        assert a.keys() == b.keys()
        assert a["global_cps"] == b["global_cps"] == {"used": 2, "limit": 5}
        assert (a["personal_cps"]["used"], b["personal_cps"]["used"]) == (1, 0)
        assert a["provider_mode"] == b["provider_mode"] == mode
