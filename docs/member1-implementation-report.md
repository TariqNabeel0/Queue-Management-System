# Member 1 implementation report

The starting working tree contained only `IMPLEMENTATION_PLAN.md`. There was no
application, migration, agreed response schema, status service, scheduler, provider,
or dashboard. Implementation and test fixtures follow the plan's five-table
PostgreSQL design. The fixtures exercise Member 1 boundaries independently.

## Phase checklist

| Phase | Status | Verified work and remaining dependency |
| --- | --- | --- |
| 1. Setup | **Completed** | Clean Python environment, real HTTP startup, PostgreSQL health, CORS checks, Vite build, and Git exclusions |
| 2. Schema and auth | **Completed** | Alembic upgrade/downgrade, schema parity, settings seeds, authentication, role checks, and idempotent user seeding |
| 3. Submission and history | **Partially Completed** | Single and CSV submission, 500-row persistence, scoped history, batches, cancellation adapter, and PostgreSQL race tests. Member 2's status service must be connected to enable production cancellation |
| 4. Scheduler infrastructure | **Partially Completed** | Lifecycle, heartbeat, independent async sessions, local worker guard, queue depth, and query plans. The scheduler callback remains to be supplied by Member 2 |
| 5. Settings and statistics | **Partially Completed** | Strict limits, overrides, audit, statistics, concurrent settings edits, and usage response contract. Dispatch-rate, fairness, and capacity scenarios need the integrated scheduler and mock provider |
| 6. Provider boundary | **Partially Completed** | Shared-secret authentication, provider fields, event timeline, recent failures, redaction, and webhook rollback tests. Member 2 owns status mapping, deduplication, reconciliation, and provider behavior |
| 7. Dashboard API | **Partially Completed** | Error formats, scoped pages, independent aggregates, and three concurrent pollers. The actual React dashboard and its API expectations remain with Member 3 |
| 8. Verification and demo | **Partially Completed** | Automated Member 1 regression, migration, database recovery, and call integrity checks. The integrated mixed-duration and 500+ dispatch soak tests remain outstanding |

## Regression results

| Run | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Initial unit and API suite | 43 | 0 | 0 |
| First operations suite | 5 | 2 | 0 |
| Operations suite after Windows async loop correction | 7 | 0 | 0 |
| Full suite before Uvicorn loop factory correction | 55 | 1 | 0 |
| Final full suite | 56 | 0 | 0 |

The last run took 56.93 seconds. Pytest reported one Starlette deprecation warning
for the HTTP test client dependency.

## Verification commands

The regression ran on Windows with Python 3.12 and a disposable PostgreSQL
19.0 beta cluster listening on localhost. The test suite created a uniquely named
database under that cluster, validated Alembic schema parity, and removed that
database during teardown. It placed zero real calls.

- `uv venv --python 3.12 .venv` and
  `uv pip install --python .venv/Scripts/python.exe -r backend/requirements-dev.txt`.
- `python -m alembic -c backend/alembic.ini revision --autogenerate --rev-id 0001 -m "initial schema"`,
  against the isolated PostgreSQL cluster. The generated revision was reviewed and
  extended with the ten default settings. Pytest executed the upgrade, downgrade,
  re-upgrade, and Alembic schema check in the generated database.
- `python -m pytest -q -c backend/pytest.ini --tb=short`, with `TEST_DATABASE_URL`
  pointed at the disposable server. Workspace-specific cache and temp paths were
  supplied on the full run.
- `npm --prefix frontend install` and `npm --prefix frontend run build`.
- `git check-ignore -- backend/.env backend/.env.local frontend/.env .test-tools/pg-run-password .venv/Scripts/python.exe`.

## Phase 1 — Setup and architecture

**Completed.** Added the root README and Git rules, Python dependency manifests,
FastAPI factory and launcher, synchronous and asynchronous PostgreSQL connections,
the backend environment sample, and a minimal Vite/React shell. `GET /api/health`
returned 200 on a real Uvicorn server with PostgreSQL reachable and 503 when the
database was unavailable. Allowed origins passed preflight and a disallowed origin
received no CORS allow-origin header. Git ignored both environment files and test
credentials. A clean virtual environment installed the dependencies and the Vite
production build succeeded.

Files include `README.md`, `.gitignore`, `backend/requirements*.txt`,
`backend/.env.example`, `backend/app/{config,database,main,serve}.py`, and
`frontend/`. Phase 1 introduced no schema changes.

## Phase 2 — Schema and authentication

**Completed.** Added `users`, `batches`, `call_requests`, `call_events`, and
`app_settings` with foreign keys, indexes, checks, and ten default settings. Call
history uses `queued_at` as its creation timestamp. PostgreSQL's unique provider-ID
constraint supplies its lookup index. The event indexes support deduplication by
provider event ID and by linked call/status/UTC second. Alembic discovered no schema
drift after migration. The upgrade/downgrade round trip ran within the disposable
database.

Files include `backend/app/{models,security,schemas,seed,setting_defaults}.py`,
`backend/app/routers/auth.py`, `backend/alembic.ini`, and `backend/alembic/`.
Implemented `POST /api/auth/register`, `POST /api/auth/login` and `GET /api/auth/me`.
Tests observed the Argon2id hash in PostgreSQL, verified user and admin access,
rejected malformed, expired and absent credentials, and confirmed duplicate seeding
preserved the existing role and hash.

## Phase 3 — Submission, history, and cancellation

**Partially Completed.** Implemented `POST /api/calls`,
`POST /api/calls/upload`, `GET /api/calls`, `GET /api/calls/{id}`,
`POST /api/calls/{id}/cancel`, `GET /api/batches`, and
`POST /api/batches/{id}/cancel`. Files include `backend/app/routers/calls.py`,
`backend/app/request_limits.py`, and the `call_service`, `csv_service`, and
`phone_validation` modules. Submission uses the Phase 2 schema with no additional DDL.

The 501-row upload produced 500 queued rows, one invalid row at CSV line 502, and 501
unique idempotency keys. The test queried PostgreSQL to verify the batch and call
records and confirmed there were zero dispatch timestamps, provider IDs, or
provider events. Tests covered wrong MIME, bad encoding, malformed records, size and
row limits, duplicate counts, pagination, filters, and cross-user 404s.

A transaction fixture proved that the same row cannot both be claimed and canceled.
Claim-first returned a 409 for cancellation. Cancel-first left the claim update with
zero affected rows. Repeated cancellation wrote one event. The production route
delegates to Member 2's transition adapter and returns 503 for a queued cancellation
until it is registered.

## Phase 4 — Scheduler infrastructure

**Partially Completed.** `backend/app/scheduler_runtime.py`,
`backend/app/interfaces.py`, `backend/app/main.py`, and the admin route connect
scheduler startup, heartbeat, shutdown, separate session pools, and
`GET /api/admin/users`. Lifecycle tests used a scheduler callback with a real async
PostgreSQL session. They verified disabled startup, rejection of missing
configuration, heartbeat age, idempotent task start, local duplicate-worker
rejection, and cancellation releasing the checked-out connection.

On a 20,000-row fixture with PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)`, the FIFO
lookup used `ix_calls_status_user_id`, occupied-slot count used
`ix_calls_status`, and the dispatch timestamp range used `ix_calls_dispatched`.
These representative queries used the Phase 2 indexes. No additional index was
needed for the measured plans. Real tick/dispatch behavior remains with Member 2.

## Phase 5 — Limits and statistics

**Partially Completed.** Added `GET/PUT /api/admin/settings`,
`PUT /api/admin/users/{id}/cps`, `GET /api/stats/summary`,
`GET /api/stats/global`, and the typed adapter for `GET /api/stats/live`. The
settings write path is in `backend/app/services/settings_admin.py`, admin and stats
routes are in `backend/app/routers/`, and aggregate SQL is in
`backend/app/services/stats_service.py`. No new tables were needed.

Tests rejected negative, fractional, boolean, string, and over-limit CPS values.
They verified audit fields, conflicting override rejection, clearing overrides,
serialized concurrent edits, and persisted zero settings leaving requests queued.
Stats fixtures checked counts independently of pagination. Live usage used a
fixture to check shared global fields, per-user fields, and mode-independent response
shape. Enforcement of all six dispatch scenarios, per-user rate and fairness, and
the scheduler's response to live settings changes still require Member 2.

## Phase 6 — Provider and lifecycle

**Partially Completed.** Added the provider fields and ordered timeline to
`GET /api/calls/{id}`, `GET /api/admin/failures`, and the HTTP/authentication
boundary at `POST /api/webhooks/call-status`. Files include
`backend/app/routers/{calls,admin,webhooks}.py`,
`backend/app/services/presentation.py`, and `backend/app/interfaces.py`. The
implementation uses the Phase 2 event schema.

With a fixture callback, valid shared-secret authentication succeeded without a
valid JWT, rejected credentials wrote no event, a callback exception rolled back
its event, and credentials were absent from the tested responses and logs. Raw
provider payload stayed out of the timeline response. The real provider contract,
duplicate/out-of-order transition handling, and mock/live provider parity remain
integration checks. No call to Ravan was made.

## Phase 7 — Dashboard API

**Partially Completed.** Standardized errors via `backend/app/errors.py`,
documented shapes in `docs/member1-api.md`, and returned capped paginated results
and separately aggregated counts. Queue depths and batch status counts use grouped
queries for the page. The global counts and per-user breakout come from one grouped
query. The polling test ran three user sessions on a two-second cadence for three
cycles and checked each user's queue total against their page and the admin global
total. Tests covered expired tokens and every implemented admin authorization path.
No additional schema migration was needed. The starter frontend has no dashboard
consumers to compare with OpenAPI yet.

## Phase 8 — Testing, debugging, and demo

**Partially Completed.** The automated suites are in
`backend/tests/{test_unit,test_api_postgres,test_operations}.py`; PostgreSQL and
auth fixtures are in `backend/tests/conftest.py`. Tests cover unit boundaries,
real HTTP, API integration, PostgreSQL DDL and rows, race behavior, multi-user
polling, and recovery of a pooled connection terminated by PostgreSQL.

The 500-row submission test verifies queue intake and is distinct from the
requested 500+ dispatch soak. The 5 min / 30 s / 4 min scenario at CPS 2 and
concurrency 2 and the 500+ three-user dispatch soak were not run. They depend on
Member 2's scheduler and configurable mock provider. Run the dashboard acceptance
and demonstration after Member 3's client is available.

## Bugs and fixes

| Finding | Fix and verification |
| --- | --- |
| Windows' default Proactor loop caused asynchronous PostgreSQL failures in scheduler and webhook tests | Configured a Selector loop in the launcher and async test harness on Windows. Fixed the Uvicorn custom factory to return a loop instance. Re-ran real HTTP startup, database sessions, callback commit, rollback, and shutdown |
| Multipart parsing could receive a large request before the CSV parser applied its file limit | Added a streaming HTTP upload cap ahead of multipart parsing and verified a rejected oversized request leaves no batch |
| Tests could expose the temporary database DSN in a failing fixture's representation | Retained SQLAlchemy's masked URL object in the fixture and only rendered the full DSN at the connection/configuration boundary |
| Concurrent global and personal settings changes could otherwise validate against stale values | Lock settings in consistent order before changing a global limit or a user override. A simultaneous-update test confirmed the final invariant |
| The Windows sandbox blocked PostgreSQL's restricted process token and localhost connections | Ran the disposable PostgreSQL server and database test commands with approved escalation |

## Integration decisions

Pending team review, the CSV contract uses `phone_number`, UTF-8, a 2 MiB file
cap, and 10,000 rows. Duplicate valid numbers are reported and retained. The
proposed webhook header is `X-Webhook-Secret`. The application validation ceilings,
polling structures, and hook signatures are in `docs/member1-api.md`.

Member 2 needs to supply the shared status transition, scheduler loop, live usage
handler, and webhook processor and align provider-mode precedence. Confirm the
provider webhook contract and crash recovery/idempotency before enabling real
dispatch. Member 3 needs to validate the React API client against OpenAPI and
complete the full browser run.


## API and data evidence

| Request or assertion | Observed in the automated run |
| --- | --- |
| Healthy/unavailable database | `GET /api/health` returned 200 with `database=reachable` and 503 with `database=unreachable` |
| Register and authenticate | Registration returned 201, duplicate email 409, bad and expired credentials 401, and non-admin access 403 |
| Upload 500 valid rows plus one invalid row | HTTP 200, `queued_count=500`, `rejected_count=1`, rejection on line 502 |
| Page of size 3 from the uploaded queue | Three page items, `total=500` and a separate summary reporting 500 submitted and 500 queued |
| Read or cancel across accounts | HTTP 404 and unchanged call/batch data |
| Cancel a row already claimed | HTTP 409 and zero cancellation events for the claim-first case |
| Lower global CPS below an existing user override | HTTP 409, with the original settings intact |
| Provider callback with invalid credentials | HTTP 401 with no event written |
| Valid provider callback using the fixture without a bearer token | HTTP 200 with `received=true` |
| Provider callback fixture raises after inserting an event | HTTP 503, rolled-back insert, and no provider test secret in logs or response |
