from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
import os

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import Settings
from app.interfaces import Integrations
from app.main import create_app
from app.models import CallEvent, Status
from app.seed import seed_user
from app.setting_defaults import DEFAULT_SETTINGS

BACKEND_DIR = Path(__file__).resolve().parents[1]
PASSWORD = "test-password-47"
JWT_SECRET = "disposable-test-signing-secret-with-enough-length"
WEBHOOK_SECRET = "disposable-webhook-token-27384"
PROVIDER_SECRET = "disposable-provider-token-92374"


@pytest.fixture(scope="session")
def pg_database():
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("TEST_DATABASE_URL required for real PostgreSQL tests")
    url = make_url(dsn)
    if url.drivername != "postgresql+psycopg":
        pytest.fail("TEST_DATABASE_URL must use postgresql+psycopg")
    name = f"queue_member1_{uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT", hide_parameters=True,
                          connect_args={"connect_timeout": 3})
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    test_url = url.set(database=name)
    engine = create_engine(test_url, hide_parameters=True)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            command.check(config)
        yield test_url, engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def pg(pg_database):
    url, engine = pg_database
    with engine.begin() as connection:
        if connection.scalar(text("SELECT current_database()")).startswith("queue_member1_"):
            connection.execute(text("TRUNCATE call_events, call_requests, batches, app_settings, users RESTART IDENTITY"))
            connection.execute(
                text("INSERT INTO app_settings (key, value) VALUES (:key, :value)"),
                [{"key": key, "value": str(value).lower() if isinstance(value, bool) else str(value)}
                 for key, value in DEFAULT_SETTINGS.items()],
            )
        else:
            pytest.fail("Refusing to reset fixtures outside a generated test database")
    return url, engine


def fixture_transition(db, call, target, *, source):
    # Fixture for the Member 2 transaction boundary. It makes no provider calls.
    assert call.status == Status.QUEUED and target == Status.CANCELED
    call.status = target
    db.add(CallEvent(call=call, source=source, event_type="status_update", mapped_status=target))


@dataclass
class Stack:
    client: TestClient
    app: object
    engine: object
    admin_id: int
    admin: dict


@pytest.fixture
def stack(pg, tmp_path):
    url, engine = pg
    settings = Settings(database_url=url.render_as_string(hide_password=False), jwt_secret=JWT_SECRET, webhook_shared_secret=WEBHOOK_SECRET,
                        ravan_api_key=PROVIDER_SECRET, scheduler_enabled=False,
                        scheduler_lock_path=tmp_path / "test.scheduler.lock")
    app = create_app(settings, Integrations(transition=fixture_transition))
    with TestClient(app) as client:
        with app.state.database.sessions.begin() as db:
            admin_id = seed_user(db, "admin@example.com", PASSWORD, "admin")
        token = login(client, "admin@example.com")
        yield Stack(client, app, engine, admin_id, token)


def login(client, email, password=PASSWORD):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def create_user(stack):
    def create(alias):
        email = f"{alias}@example.com"
        response = stack.client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
        assert response.status_code == 201, response.text
        return response.json()["id"], login(stack.client, email)
    return create

