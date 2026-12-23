# Voice Agent Call Queue

FastAPI stores individual and CSV outbound call requests in PostgreSQL. The Member 1
backend provides authentication, submission, history, administration, reporting, and
the lifecycle and HTTP boundaries for the Member 2 scheduler and provider.

## Local setup

Use Python 3.12 and PostgreSQL 15 or newer. Create a PostgreSQL database and role for
the application. Give the role ownership of the application's database for local
development so it can run Alembic. Use a different database for testing.

Run these PowerShell commands from the repository root.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env
```

Set `DATABASE_URL` in `backend/.env` to
`postgresql+psycopg://<user>:<password>@localhost:5432/<database>`.
Percent-encode special characters in the URL credentials. Set `JWT_SECRET` to a
random secret of at least 32 bytes. Leave `SCHEDULER_ENABLED=false` for this checkout.
Use `CORS_ORIGINS` to change the configured Vite origins.

```powershell
.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
Set-Location backend
..\.venv\Scripts\python.exe -m app.seed admin@example.com --role admin
..\.venv\Scripts\python.exe -m app.seed operator@example.com
..\.venv\Scripts\python.exe -m app.serve
```

The seed command prompts for the password. Repeating it leaves the existing account
and role unchanged. Open [the API reference](http://127.0.0.1:8000/docs) or check
[health](http://127.0.0.1:8000/api/health). Registration and login take JSON. Use the
returned access token as `Authorization: Bearer <token>`. The optional [Vite shell](frontend/README.md)
runs separately.

## Submissions and dashboard

Enter an international number starting with `+`. Spaces, parentheses, periods, and
hyphens are removed before validation. CSV uploads use the multipart field `file`
and a UTF-8 CSV with a `phone_number` header. The limits are 2 MiB and 10,000 data
rows. Valid rows queue, invalid numbers are recorded with a reason, and duplicate
valid numbers are retained and counted. A malformed document creates no batch.

History and batch pages use `page` and `page_size`, defaulting to 1 and 25, with a
page-size limit of 100. Call history filters include `status`, `batch_id`, and
timezone-aware `date_from` (inclusive) and `date_to` (exclusive). Users see their own
history, batch progress, and summary. Global summary, failure history, queue depth,
and settings require an admin token. See [backend contracts](docs/member1-api.md)
for response fields and integration hooks.

## Scheduler and provider

Use **one backend process with one scheduler, one worker, and one replica** when
dispatching is enabled. The launcher uses one worker and the scheduler acquires a
local file lock at startup. Processes launched from the same backend directory share
that lock. Separate hosts, independent filesystems, and separate deployment
directories require the operator to keep exactly one scheduler enabled.

The default is API-only with provider mode `mock`. Member 2 registers the scheduler,
status transitions, live usage, and webhook handler through the application factory.
Set `SCHEDULER_ENABLED=true` only in the integrated application. Settings changes are
stored in PostgreSQL for the scheduler to read on its next tick. To pause dispatch
without changing existing rate settings, use `scheduler_enabled=false` in the admin
settings or set concurrency to zero. To set global CPS to zero, also bring default
personal CPS and any overrides down to zero or clear the overrides.

In the integrated application, select `mock` or `live` through the admin settings.
The environment setting `CALL_PROVIDER_MODE` is available to the Member 2 adapter.
Live operation requires the confirmed Ravan contract and backend credentials
`RAVAN_API_KEY`, `RAVAN_BASE_URL`, and `RAVAN_AGENT_ID`. The webhook boundary uses
`WEBHOOK_SHARED_SECRET`. The adapter must reconcile any precedence between
deployment defaults and the persisted provider mode before live mode is enabled.

## Tests

From the repository root, install development requirements and run pytest.

```powershell
.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
$env:TEST_DATABASE_URL = 'postgresql+psycopg://<test-user>:<test-password>@localhost:5432/postgres'
.venv\Scripts\python.exe -m pytest -q -c backend/pytest.ini
```

Point `TEST_DATABASE_URL` to a dedicated test server with a role authorized to
create databases. The suite creates and drops a uniquely named database for that
run. Tests requiring PostgreSQL skip if the variable is absent. Tests place no
phone calls. The [implementation report](docs/member1-implementation-report.md)
records actual results and remaining integration checks.

