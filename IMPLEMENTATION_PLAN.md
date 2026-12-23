# Voice Agent Call Queue Management Platform — Implementation Plan

A simple, functional platform that accepts outbound call requests from multiple users, queues them in PostgreSQL, and dispatches them to the Ravan AI calling API under three configurable limits (global CPS, personal CPS, global concurrency) using Round Robin fairness.

**Team size:** 3 developers
**Architecture:** modular monolith — one FastAPI process containing both the HTTP API and a single background asyncio scheduler
**Document purpose:** a phase-by-phase build guide. No code is included; every task is written so the responsible member knows what to build, in what order, and how it connects to the others.

---

## Table of Contents

1. [Goals and Non-Goals](#1-goals-and-non-goals)
2. [Tech Stack](#2-tech-stack)
3. [System Architecture](#3-system-architecture)
4. [Complete Request Flow](#4-complete-request-flow)
5. [Project Folder Structure](#5-project-folder-structure)
6. [Database Design](#6-database-design)
7. [API Endpoints](#7-api-endpoints)
8. [Call Status Lifecycle](#8-call-status-lifecycle)
9. [CPS and Concurrency — Rules and Worked Examples](#9-cps-and-concurrency--rules-and-worked-examples)
10. [Round Robin Scheduling — Rules and Worked Examples](#10-round-robin-scheduling--rules-and-worked-examples)
11. [Mixed Call Duration Example (5 min / 30 s / 4 min)](#11-mixed-call-duration-example-5-min--30-s--4-min)
12. [Ravan AI Integration Notes and Open Questions](#12-ravan-ai-integration-notes-and-open-questions)
13. [Edge Cases and Expected Behaviour](#13-edge-cases-and-expected-behaviour)
14. [Team Distribution](#14-team-distribution)
15. [Implementation Phases](#15-implementation-phases)
    - [Phase 1 — Project Setup and Architecture Planning](#phase-1--project-setup-and-architecture-planning)
    - [Phase 2 — Database Design and Authentication](#phase-2--database-design-and-authentication)
    - [Phase 3 — Individual Call Requests and CSV Uploads](#phase-3--individual-call-requests-and-csv-uploads)
    - [Phase 4 — Queue Management and Round Robin Scheduling](#phase-4--queue-management-and-round-robin-scheduling)
    - [Phase 5 — CPS and Concurrency Management](#phase-5--cps-and-concurrency-management)
    - [Phase 6 — Ravan AI Integration and Call Lifecycle](#phase-6--ravan-ai-integration-and-call-lifecycle)
    - [Phase 7 — Frontend Dashboard and Backend Integration](#phase-7--frontend-dashboard-and-backend-integration)
    - [Phase 8 — Testing, Debugging, and Final Demonstration](#phase-8--testing-debugging-and-final-demonstration)
16. [Final End-to-End Testing Checklist](#16-final-end-to-end-testing-checklist)
17. [Glossary](#17-glossary)

---

## 1. Goals and Non-Goals

### Learning goals

The point of this project is to genuinely understand four things:

1. **Queue management** — accepting work instantly, storing it durably, and releasing it slowly.
2. **CPS (Calls Per Second)** — a *rate* limit. It controls how fast calls start.
3. **Concurrency** — a *capacity* limit. It controls how many calls exist at once.
4. **Fair distribution** — multiple users sharing one limited resource without one user starving the others.

The single most important idea in this project: **CPS and concurrency are independent limits, and a call must satisfy both before it is dispatched.**

### In scope

- Registration and login for multiple users.
- Single-number call submission and CSV bulk upload.
- Durable queue in PostgreSQL; submissions are always accepted regardless of current load.
- One background scheduler enforcing global CPS, personal CPS, and global concurrency.
- Round Robin distribution across users; FIFO within each user.
- Ravan AI call initiation, status tracking, and concurrency slot release on terminal statuses.
- A mock calling mode so the whole system can be demonstrated without placing real phone calls.
- A clean dashboard with live counters (via polling), call history, and admin-editable limits.

### Out of scope (deliberately)

| Excluded | Why |
|---|---|
| Redis, Kafka, RabbitMQ, Celery | PostgreSQL alone handles our queue and limits at this scale |
| Microservices, Kubernetes | One process is easier to reason about and to demo |
| Distributed locking | Single scheduler process means single-writer; no distributed coordination needed |
| WebSockets / SSE | Polling every 2 seconds is enough for a dashboard |
| Retry/backoff strategies, call recordings, analytics, billing | Not needed to demonstrate queueing and limits |
| Horizontal scaling of the scheduler | Explicitly a single-instance design; see the note below |

> **Important architectural constraint:** correctness of CPS and concurrency in this design depends on **exactly one scheduler instance running**. Running two backend processes would double the effective CPS. This is an accepted, documented limitation of the simple version. The plan notes where this assumption is relied upon so a future version can lift it.

---

## 2. Tech Stack

| Layer | Choice | Notes |
|---|---|---|
| Backend framework | Python + FastAPI | Async-native, which the scheduler needs |
| Database | PostgreSQL | Also serves as the queue |
| ORM | SQLAlchemy | Plain models, no advanced patterns |
| Migrations | Alembic | Optional for Phase 2; a single schema-creation step is acceptable for the first version |
| Background processing | Python asyncio | One scheduler loop started on application startup |
| HTTP client | httpx (async) | Needed for non-blocking Ravan AI calls |
| Auth | JWT bearer tokens + password hashing | Simple, stateless |
| Frontend | React + Vite | Plain function components and hooks |
| Frontend data fetching | fetch or axios + polling interval | No state-management library required |
| Styling | Plain CSS or one lightweight utility setup | Clean and functional only |

### Environment variables (names and purpose only)

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `JWT_SECRET` | Token signing secret |
| `JWT_EXPIRY_MINUTES` | Session lifetime |
| `RAVAN_API_KEY` | Value sent in the `X-Api-Key` header |
| `RAVAN_BASE_URL` | Ravan AI API base address |
| `RAVAN_AGENT_ID` | Voice agent identifier used when creating a call |
| `CALL_PROVIDER_MODE` | `mock` or `live` — selects the calling backend |
| `WEBHOOK_SHARED_SECRET` | Value used to verify inbound status callbacks |
| `SCHEDULER_ENABLED` | Allows starting the API without the scheduler during development |

Credentials live only in the backend environment. The frontend never holds or sees the Ravan AI key.

---

## 3. System Architecture

```mermaid
graph TB
    subgraph Browser["Browser — React + Vite"]
        UI_Forms["Single call form<br/>CSV upload"]
        UI_Dash["Dashboard counters<br/>polls every 2 s"]
        UI_Hist["Call history table"]
        UI_Admin["Admin limits panel"]
    end

    subgraph Backend["FastAPI — single process"]
        API_Auth["Auth routes<br/>register / login / me"]
        API_Calls["Call routes<br/>submit / upload / list / cancel"]
        API_Stats["Stats routes<br/>dashboard counters"]
        API_Admin["Admin routes<br/>read / update limits"]
        API_Hook["Webhook route<br/>provider status callbacks"]

        subgraph Sched["Background scheduler — asyncio, one loop"]
            Tick["Tick every 1 second"]
            Limits["Read limits<br/>global CPS / personal CPS / concurrency"]
            RR["Round Robin selector<br/>FIFO inside each user"]
            Dispatch["Dispatch worker tasks"]
            Reconcile["Reconciler<br/>poll stale calls, free stuck slots"]
        end

        Provider["Calling provider interface"]
        Mock["Mock provider"]
        Live["Ravan AI provider"]
    end

    DB[("PostgreSQL<br/>users · call_requests · call_events<br/>batches · app_settings")]
    Ravan["Ravan AI<br/>POST /api/v1/calling/create-call"]

    UI_Forms --> API_Calls
    UI_Dash --> API_Stats
    UI_Hist --> API_Calls
    UI_Admin --> API_Admin
    UI_Forms -.login.-> API_Auth

    API_Auth --> DB
    API_Calls --> DB
    API_Stats --> DB
    API_Admin --> DB
    API_Hook --> DB

    Tick --> Limits --> RR --> Dispatch
    RR <--> DB
    Dispatch --> Provider
    Reconcile <--> DB
    Reconcile --> Provider

    Provider --> Mock
    Provider --> Live
    Live --> Ravan
    Ravan -.status callback.-> API_Hook
    Mock -.simulated status.-> DB
    Dispatch --> DB
```

**Reading the diagram:** the API only ever *writes queue rows* and *reads counters*. It never places a call. The scheduler is the only component that places calls. That separation is what makes the limits enforceable.

---

## 4. Complete Request Flow

### 4.1 Submission to dispatch to completion

```mermaid
sequenceDiagram
    autonumber
    participant U as User (browser)
    participant F as React frontend
    participant A as FastAPI routes
    participant D as PostgreSQL
    participant S as Scheduler loop
    participant P as Provider layer
    participant R as Ravan AI

    U->>F: Submit number or CSV
    F->>A: POST with JWT
    A->>A: Validate numbers, reject bad rows
    A->>D: Insert batch + call_requests as queued
    A-->>F: Accepted — counts of valid and invalid
    Note over A,F: Accepted immediately, regardless of CPS or concurrency

    loop Every 1 second
        S->>D: Count active calls (concurrency in use)
        S->>D: Count calls dispatched in this second (CPS used)
        S->>D: Read configured limits
        S->>D: List users that have queued rows
        S->>S: Walk users in Round Robin order
        S->>D: Claim oldest queued row for eligible user<br/>(queued to dispatching, conditional update)
        S->>P: Hand the claimed row to a dispatch task
    end

    P->>R: POST /api/v1/calling/create-call with X-Api-Key
    R-->>P: Accepted + provider call id
    P->>D: Save provider_call_id, status = initiated

    R-->>A: Status callback — ringing / in_progress
    A->>D: Append call_events, update status

    R-->>A: Status callback — completed / failed / busy / no_answer
    A->>D: Terminal transition, store duration, free concurrency slot
    Note over A,D: Transition is idempotent — a repeat callback changes nothing

    F->>A: GET stats (every 2 s)
    A->>D: Aggregate counters
    A-->>F: Queued / active / completed / failed / CPS / concurrency
    F-->>U: Dashboard refresh
```

### 4.2 Flow in words

1. The user submits one number or a CSV. The API validates and stores rows as `queued`. **Submission never blocks and never fails because limits are full** — that is the entire purpose of the queue.
2. Once per second the scheduler asks three questions: *How many slots are free? How much CPS is left this second? Which users are waiting?*
3. It walks the waiting users in Round Robin order, taking the oldest unsent row for each eligible user, until either the CPS budget or the concurrency capacity runs out.
4. Each selected row is atomically claimed (`queued` → `dispatching`) so it can never be dispatched twice, then handed to a background task that calls the provider. The loop does not wait for the HTTP response.
5. The provider reports progress. Webhooks (or polling, if webhooks are not available) advance the row through its lifecycle.
6. When a row reaches a terminal status, its concurrency slot is released and the next tick can use it.
7. The dashboard polls aggregate counters every two seconds and renders them.

---

## 5. Project Folder Structure

```
queue-management-system/
├── IMPLEMENTATION_PLAN.md
├── README.md
├── .gitignore
│
├── backend/
│   ├── .env.example                 # variable names only, never real secrets
│   ├── requirements.txt
│   ├── alembic/                     # optional in v1
│   └── app/
│       ├── main.py                  # FastAPI app, router mounting, startup/shutdown of scheduler
│       ├── config.py                # reads environment variables
│       ├── database.py              # engine + session dependency
│       ├── models.py                # SQLAlchemy models for all tables
│       ├── schemas.py               # Pydantic request/response models
│       ├── security.py              # password hashing, JWT create/verify, current-user dependency
│       │
│       ├── routers/
│       │   ├── auth.py              # register, login, me
│       │   ├── calls.py             # single call, CSV upload, list, detail, cancel
│       │   ├── stats.py             # dashboard counters, live usage
│       │   ├── admin.py             # read/update limits (admin only)
│       │   └── webhooks.py          # provider status callbacks
│       │
│       ├── services/
│       │   ├── phone_validation.py  # normalisation and validation of numbers
│       │   ├── csv_service.py       # parse CSV, split valid/invalid rows
│       │   ├── call_service.py      # create queue rows, list, cancel
│       │   ├── status_service.py    # the single idempotent status-transition function
│       │   ├── settings_service.py  # read/write app_settings with caching
│       │   └── stats_service.py     # counter aggregation queries
│       │
│       ├── scheduler/
│       │   ├── loop.py              # the one-second tick loop
│       │   ├── limits.py            # CPS and concurrency budget calculations
│       │   ├── round_robin.py       # user ordering and pointer handling
│       │   ├── dispatcher.py        # claim a row, call the provider, record outcome
│       │   └── reconciler.py        # poll stale calls, recover stuck rows
│       │
│       └── providers/
│           ├── base.py              # provider interface: create_call, get_call_status
│           ├── ravan.py             # real Ravan AI implementation
│           └── mock.py              # simulated provider with configurable durations
│
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   ├── .env.example                 # API base URL only
│   └── src/
│       ├── main.jsx
│       ├── App.jsx                  # routes + auth guard
│       ├── api/
│       │   ├── client.js            # fetch wrapper, token header, error normalisation
│       │   ├── auth.js
│       │   ├── calls.js
│       │   ├── stats.js
│       │   └── admin.js
│       ├── context/
│       │   └── AuthContext.jsx      # token + current user
│       ├── hooks/
│       │   └── usePolling.js        # interval fetch with cleanup
│       ├── pages/
│       │   ├── Login.jsx
│       │   ├── Register.jsx
│       │   ├── Dashboard.jsx
│       │   ├── CallHistory.jsx
│       │   └── AdminSettings.jsx
│       └── components/
│           ├── StatCard.jsx
│           ├── SingleCallForm.jsx
│           ├── CsvUploadForm.jsx
│           ├── UsageMeter.jsx       # CPS and concurrency usage
│           ├── CallTable.jsx
│           ├── StatusBadge.jsx
│           └── LimitsForm.jsx
│
└── docs/
    ├── api-notes.md                 # confirmed Ravan AI request/response fields
    └── test-plan.md                 # manual test scenarios and results
```

---

## 6. Database Design

Five tables. Nothing more is required.

### 6.1 `users`

| Field | Type | Notes |
|---|---|---|
| `id` | integer, primary key | |
| `email` | text, unique, not null | Login identifier |
| `password_hash` | text, not null | Never store plain passwords |
| `full_name` | text | Display name |
| `role` | text, not null | `user` or `admin`; default `user` |
| `personal_cps_override` | integer, nullable | When set, overrides the global personal-CPS setting for this user |
| `is_active` | boolean, not null | Default true |
| `created_at` | timestamp with time zone | Default now |

### 6.2 `batches`

One row per submission event — a single call is a batch of one. Gives the UI something to group history by.

| Field | Type | Notes |
|---|---|---|
| `id` | integer, primary key | |
| `user_id` | integer, foreign key → `users.id`, not null | |
| `source` | text, not null | `single` or `csv` |
| `file_name` | text, nullable | Original CSV filename |
| `total_rows` | integer, not null | Rows found in the submission |
| `valid_rows` | integer, not null | Rows queued |
| `invalid_rows` | integer, not null | Rows rejected |
| `created_at` | timestamp with time zone | |

### 6.3 `call_requests` — the queue itself

| Field | Type | Notes |
|---|---|---|
| `id` | integer, primary key | Also the FIFO tie-breaker within a user |
| `user_id` | integer, foreign key → `users.id`, not null | Round Robin key |
| `batch_id` | integer, foreign key → `batches.id`, not null | |
| `phone_number` | text, not null | Stored normalised, E.164 style |
| `original_input` | text, nullable | Exactly what the user typed or uploaded |
| `status` | text, not null | See the lifecycle section; default `queued` |
| `invalid_reason` | text, nullable | Filled for rows stored with status `invalid` |
| `provider_call_id` | text, nullable, unique | Ravan AI's identifier; the webhook lookup key |
| `idempotency_key` | text, unique, not null | Generated at insert; sent to the provider if supported, and used to prevent double dispatch |
| `attempt_count` | integer, not null | Default 0; incremented at each dispatch attempt |
| `queued_at` | timestamp with time zone, not null | Insert time |
| `claimed_at` | timestamp with time zone, nullable | Moment the scheduler took the row |
| `dispatched_at` | timestamp with time zone, nullable | **CPS is measured from this column** |
| `answered_at` | timestamp with time zone, nullable | |
| `ended_at` | timestamp with time zone, nullable | |
| `duration_seconds` | integer, nullable | Reported by the provider, or derived from timestamps |
| `last_error` | text, nullable | Short message from the last failure |
| `updated_at` | timestamp with time zone, not null | |

**Indexes required** (these are what keep the per-second scheduler queries cheap):

- `(status, user_id, id)` — the claim query: oldest queued row per user.
- `(dispatched_at)` — the CPS window count.
- `(status)` — the concurrency count and dashboard counters.
- `(provider_call_id)` — webhook lookups.
- `(user_id, created_at)` — the user's call history.

### 6.4 `call_events`

An append-only audit trail. It makes idempotency possible and makes debugging far easier during the demo.

| Field | Type | Notes |
|---|---|---|
| `id` | integer, primary key | |
| `call_request_id` | integer, foreign key → `call_requests.id`, nullable | Null if a callback arrives before the row is linked |
| `provider_call_id` | text, nullable | Used to link orphan events later |
| `source` | text, not null | `webhook`, `poll`, `scheduler`, `mock` |
| `event_type` | text, not null | e.g. `dispatch_attempt`, `status_update`, `terminal` |
| `provider_status` | text, nullable | Raw status string from the provider |
| `mapped_status` | text, nullable | Our internal status after mapping |
| `provider_event_id` | text, nullable | If the provider sends one; part of the dedup key |
| `raw_payload` | JSON | Entire body received, stored for inspection |
| `received_at` | timestamp with time zone, not null | |

**Uniqueness for dedup:** a unique constraint over `(provider_call_id, provider_event_id)` when `provider_event_id` is present; otherwise dedup on `(call_request_id, provider_status, received_at)` at second granularity. Duplicate events are dropped silently.

### 6.5 `app_settings`

A tiny key/value table so an admin can change limits without redeploying.

| Field | Type | Notes |
|---|---|---|
| `key` | text, primary key | |
| `value` | text, not null | Stored as text, parsed on read |
| `updated_at` | timestamp with time zone | |
| `updated_by` | integer, foreign key → `users.id`, nullable | |

Seeded keys and their default values:

| Key | Default | Meaning |
|---|---|---|
| `global_cps` | 5 | Calls started per second across all users |
| `personal_cps` | 2 | Calls started per second by one user |
| `global_concurrency` | 10 | Simultaneously active calls across all users |
| `scheduler_enabled` | true | Master pause switch |
| `provider_mode` | mock | `mock` or `live` |
| `mock_min_duration_seconds` | 20 | Mock provider call-length floor |
| `mock_max_duration_seconds` | 300 | Mock provider call-length ceiling |
| `mock_failure_rate_percent` | 10 | Share of mock calls ending as failed/busy/no_answer |
| `stale_call_timeout_seconds` | 900 | Force-terminal timeout for calls that never report an end |
| `dispatch_claim_timeout_seconds` | 60 | Recovery window for rows stuck in `dispatching` |

> These are **application settings, not confirmed Ravan AI provider limits.** The team must separately confirm the provider's real rate limits before switching `provider_mode` to `live`, and set `global_cps` to the lower of our value and theirs.

### 6.6 Entity relationships

```mermaid
erDiagram
    USERS ||--o{ BATCHES : submits
    USERS ||--o{ CALL_REQUESTS : owns
    BATCHES ||--o{ CALL_REQUESTS : contains
    CALL_REQUESTS ||--o{ CALL_EVENTS : logs
    USERS ||--o{ APP_SETTINGS : updates
```

---

## 7. API Endpoints

Every route except registration, login, health, and the webhook requires a JWT bearer token.

### Authentication

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/register` | Create a user account; returns the user record |
| POST | `/api/auth/login` | Verify credentials; returns a JWT |
| GET | `/api/auth/me` | Return the current user, including role and effective personal CPS |

### Call submission and history

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/calls` | Queue a single number; returns the created request |
| POST | `/api/calls/upload` | Accept a CSV; returns queued count, rejected count, per-row rejection reasons |
| GET | `/api/calls` | The caller's own calls; filters for status, batch, date range; paginated |
| GET | `/api/calls/{id}` | One call with its event timeline |
| POST | `/api/calls/{id}/cancel` | Cancel a call — **only allowed while still `queued`** |
| GET | `/api/batches` | The caller's submissions with per-batch progress |
| POST | `/api/batches/{id}/cancel` | Cancel all still-queued rows in a batch |

### Dashboard

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/stats/summary` | Caller's counters: submitted, queued, active, completed, failed |
| GET | `/api/stats/live` | Current global CPS usage, personal CPS usage, concurrency used vs limit, scheduler state |
| GET | `/api/stats/global` | Admin only: the same counters across all users, broken down per user |

### Administration

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/admin/settings` | Read all configurable limits |
| PUT | `/api/admin/settings` | Update one or more limits; validated and effective on the next tick |
| GET | `/api/admin/users` | List users with queue depth per user |
| PUT | `/api/admin/users/{id}/cps` | Set or clear a per-user CPS override |

### Provider and operations

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/webhooks/call-status` | Receive provider status callbacks; verified by shared secret; always returns 200 quickly |
| GET | `/api/health` | Liveness, database reachability, scheduler heartbeat age |

**Response conventions:** errors return a consistent shape with a machine-readable code and a human message. Validation failures on CSV upload return 200 with a per-row report — not an error — because a partially valid file is a normal outcome.

---

## 8. Call Status Lifecycle

```mermaid
stateDiagram-v2
    [*] --> invalid: validation rejected
    [*] --> queued: accepted

    queued --> canceled: user cancels
    queued --> dispatching: scheduler claims the row

    dispatching --> initiated: provider accepted, call id stored
    dispatching --> failed: provider rejected the request
    dispatching --> unverified: timeout, outcome unknown

    unverified --> initiated: reconciler found the call
    unverified --> failed: reconciler confirmed no call exists

    initiated --> ringing: provider reports ringing
    initiated --> in_progress: provider reports answered
    initiated --> failed: provider reports failure
    initiated --> busy: line busy
    initiated --> no_answer: not answered

    ringing --> in_progress: answered
    ringing --> busy: busy
    ringing --> no_answer: not answered
    ringing --> failed: failure

    in_progress --> completed: call ended normally
    in_progress --> failed: dropped or error

    completed --> [*]
    failed --> [*]
    busy --> [*]
    no_answer --> [*]
    canceled --> [*]
    invalid --> [*]
```

### Status reference

| Status | Occupies a concurrency slot? | Counts toward CPS? | Meaning |
|---|---|---|---|
| `invalid` | No | No | Rejected at submission; never queued for dialing |
| `queued` | No | No | Waiting in the queue |
| `dispatching` | **Yes** | **Yes** (at the moment of claim) | Claimed by the scheduler, provider call in flight |
| `initiated` | Yes | No (already counted) | Provider accepted; call id stored |
| `ringing` | Yes | No | Phone is ringing |
| `in_progress` | Yes | No | Conversation is active |
| `completed` | No | No | Terminal — ended normally |
| `failed` | No | No | Terminal — error, rejection, or dropped |
| `busy` | No | No | Terminal — line busy |
| `no_answer` | No | No | Terminal — rang out |
| `canceled` | No | No | Terminal — user canceled while queued |
| `unverified` | **Yes** | Yes | Timeout with unknown outcome; holds a slot on purpose until resolved |

**Two rules that must never be broken:**

1. **One transition function.** Every status change in the entire system — from the scheduler, the webhook route, the reconciler, or the mock provider — goes through a single function. It refuses to move a row out of a terminal status and refuses invalid transitions. This is what makes repeated webhooks harmless and prevents a concurrency slot from being released twice.
2. **Slot occupancy is derived, never counted by hand.** Concurrency in use is always a live query — the number of rows whose status is in the occupying set. There is no separate counter to drift out of sync, and therefore no double-release bug.

> **Why `dispatching` occupies a slot:** the slot is reserved the moment the row is claimed, before the HTTP request is even sent. If it were reserved only after the provider replied, the scheduler could claim more rows than there is capacity for while the first requests were still in flight.

> **Why `unverified` occupies a slot:** if a request timed out, a real call may well be live. Holding the slot is the conservative choice; releasing it risks exceeding the real concurrency limit.

---

## 9. CPS and Concurrency — Rules and Worked Examples

### 9.1 The two limits, stated precisely

| | CPS | Concurrency |
|---|---|---|
| Unit | calls **per second** | calls **at once** |
| Question it answers | "How fast may calls start?" | "How many calls may exist?" |
| Measured from | `dispatched_at` within the last 1 second | count of rows in occupying statuses |
| Freed by | the clock — a new second resets the budget | a call reaching a terminal status |
| Has a global form | yes — `global_cps` | yes — `global_concurrency` |
| Has a per-user form | yes — `personal_cps` | no in v1 (intentionally kept simple) |

### 9.2 The dispatch decision

A row is dispatched only when **all four** conditions hold at that instant:

1. `concurrency_in_use < global_concurrency`
2. `global_dispatched_this_second < global_cps`
3. `user_dispatched_this_second < effective_personal_cps(user)`
4. the row is the oldest `queued` row for that user, and the conditional claim succeeded

If condition 1 fails, the tick ends — nothing more can start this second. If condition 2 fails, the tick ends. If only condition 3 fails, **that user is skipped and the next user in the ring is tried** — this is the key fairness behaviour.

### 9.3 Scheduler tick

```mermaid
flowchart TD
    Start([Tick begins]) --> Heartbeat[Write heartbeat timestamp]
    Heartbeat --> Enabled{scheduler_enabled?}
    Enabled -- no --> Sleep([Sleep until next tick])
    Enabled -- yes --> Read[Read limits from app_settings]
    Read --> Conc[Count occupying rows = concurrency in use]
    Conc --> Slots{Free slots > 0?}
    Slots -- no --> Sleep
    Slots -- yes --> Budget[Global CPS budget = limit minus dispatches this second]
    Budget --> HaveBudget{Budget > 0?}
    HaveBudget -- no --> Sleep
    HaveBudget -- yes --> Users[Load users holding queued rows,<br/>plus their dispatch count this second]
    Users --> Any{Any eligible user?}
    Any -- no --> Sleep
    Any -- yes --> Pick[Take next user from Round Robin pointer]
    Pick --> PCPS{User under personal CPS?}
    PCPS -- no --> Skip[Skip user, advance pointer]
    Skip --> Any
    PCPS -- yes --> Claim[Claim oldest queued row:<br/>queued to dispatching, conditional]
    Claim --> Won{Claim succeeded?}
    Won -- no --> Any
    Won -- yes --> Fire[Start dispatch task, do not await]
    Fire --> Dec[Decrement slot and CPS budgets,<br/>advance pointer]
    Dec --> Slots
```

The loop never awaits the provider HTTP call. Dispatch runs as a separate task so one slow API response cannot stall the whole queue.

### 9.4 Worked example A — concurrency 1, CPS 2

Settings: `global_cps = 2`, `global_concurrency = 1`. One user with 5 queued calls. Call duration 10 s.

| Second | Free slots | CPS budget | Dispatched | Active after tick | Explanation |
|---|---|---|---|---|---|
| 0 | 1 | 2 | call 1 | 1 | CPS allowed 2, but only 1 slot existed |
| 1 | 0 | 2 | — | 1 | CPS available, capacity is not |
| 2–9 | 0 | 2 | — | 1 | Queue waits on the call, not on the clock |
| 10 | 1 | 2 | call 2 | 1 | Call 1 ended, slot freed, next call starts |
| 20 | 1 | 2 | call 3 | 1 | Same pattern |

**Lesson:** with concurrency 1, exactly one call runs at a time no matter how generous CPS is. *Concurrency is the ceiling; CPS is only the staircase.*

### 9.5 Worked example B — concurrency 10, CPS 2

Settings: `global_cps = 2`, `global_concurrency = 10`. One user, 20 queued calls, duration 60 s.

| Second | Dispatched this second | Total started | Active | Note |
|---|---|---|---|---|
| 0 | 2 | 2 | 2 | CPS allows 2 |
| 1 | 2 | 4 | 4 | |
| 2 | 2 | 6 | 6 | |
| 3 | 2 | 8 | 8 | |
| 4 | 2 | 10 | 10 | Concurrency now full |
| 5 | 0 | 10 | 10 | CPS budget unused — capacity exhausted |
| …–59 | 0 | 10 | 10 | Waiting for the first calls to end |
| 60 | 2 | 12 | 10 | Calls 1 and 2 ended; 2 slots freed, CPS allows exactly 2 |
| 61 | 2 | 14 | 10 | |

**Lesson:** the system ramps at CPS until concurrency saturates, then the throughput is governed entirely by how fast calls end. This is exactly the behaviour described in the requirements.

### 9.6 Worked example C — both limits binding, three users

Settings: `global_cps = 5`, `personal_cps = 2`, `global_concurrency = 10`. Users A, B, C each have many queued calls. Duration 60 s.

| Second | Ring walk | Dispatched | Active | Reason the tick stopped |
|---|---|---|---|---|
| 0 | A, B, C, A, B → C skipped? no | A1 B1 C1 A2 B2 | 5 | Global CPS budget of 5 exhausted (A and B each hit personal CPS 2, C had used only 1) |
| 1 | C, A, B, C, A | C2 A3 B3 C3 A4 | 10 | Global CPS exhausted *and* concurrency now full |
| 2 | — | none | 10 | No free slots |
| 3–59 | — | none | 10 | No free slots |
| 60 | resumes from pointer | 2 calls | 10 | Only 2 slots freed; CPS allowed 5 but capacity allowed 2 |

Notice at second 0 the ring produced `A1 B1 C1 A2 B2` — five dispatches — and C only received one. The pointer therefore **resumes at C** on the next tick, which is what keeps the distribution fair across seconds rather than only within a second.

### 9.7 Measuring the CPS window

Two acceptable approaches; pick one and write it down:

- **Wall-clock second (recommended, simpler):** count rows whose `dispatched_at` falls in the current whole second. Resets sharply at each boundary and is trivial to verify in the database during the demo.
- **Rolling one-second window:** count rows dispatched in the last 1.000 seconds. Smoother, slightly harder to reason about.

Whichever is chosen, the dashboard's "current CPS usage" must use the same definition as the scheduler, or the numbers shown will not match the behaviour observed.

---

## 10. Round Robin Scheduling — Rules and Worked Examples

### 10.1 Rules

1. **Two levels of ordering.** Between users: Round Robin. Within one user: strict FIFO by `id`.
2. **The ring contains only users with at least one `queued` row.** Users with an empty queue are not in the ring and do not consume turns.
3. **The pointer persists across ticks.** If a tick ends mid-ring, the next tick resumes at the next user — not back at the first. Without this, the first user in the list is systematically favoured.
4. **A user blocked by personal CPS is skipped, not waited for.** The turn passes to the next eligible user immediately.
5. **A user who joins mid-run enters the ring at the pointer's current position** and starts receiving turns on the next pass.
6. **The pointer lives in scheduler memory.** On restart it begins from the lowest user id. This is acceptable: a restart costs at most one slightly unfair pass.

> **Implementation note:** keep the pointer as the *last served user id*, not a list index. User ids are stable; list positions shift when a user's queue empties, which silently skips users.

### 10.2 The canonical example from the requirements

User A uploads 100 numbers, B uploads 50, C uploads 30. With ample limits, the initiation order is:

```
A1 → B1 → C1 → A2 → B2 → C2 → A3 → B3 → C3 → …
```

```mermaid
graph LR
    subgraph Queues["Per-user FIFO queues"]
        A["User A<br/>A1 A2 A3 … A100"]
        B["User B<br/>B1 B2 B3 … B50"]
        C["User C<br/>C1 C2 C3 … C30"]
    end
    A --> RR{{"Round Robin<br/>pointer"}}
    B --> RR
    C --> RR
    RR --> Gate["CPS + concurrency gate"]
    Gate --> Out["Dispatch order:<br/>A1 B1 C1 A2 B2 C2 …"]
```

### 10.3 What happens as queues empty

Continuing that example with no limit pressure:

| Pass range | Ring membership | Order produced |
|---|---|---|
| Passes 1–30 | A, B, C | A B C A B C … (90 calls: 30 each) |
| Passes 31–50 | A, B | A B A B … (C has finished its 30) |
| Passes 51–100 | A | A A A … (B has finished its 50) |

Total 180 calls. C finishes first, then B, then A — the natural consequence of fair turn-taking with unequal queue sizes. **Round Robin equalises opportunities, not completion times.**

### 10.4 Personal CPS skip, step by step

Settings: `global_cps = 5`, `personal_cps = 2`, plenty of concurrency. A has 10 queued, B has 1 queued, C has 10 queued.

| Step in second 0 | User considered | Decision | Running counts |
|---|---|---|---|
| 1 | A | dispatch A1 | A=1, global=1 |
| 2 | B | dispatch B1 | B=1, global=2 |
| 3 | C | dispatch C1 | C=1, global=3 |
| 4 | A | dispatch A2 | A=2, global=4 |
| 5 | B | **skip** — B's queue is now empty, B leaves the ring | global=4 |
| 6 | C | dispatch C2 | C=2, global=5 |
| 7 | A | **skip** — A is at personal CPS 2 | — |
| 8 | — | tick ends — global CPS 5 reached | |

Second 1 resumes the ring after C, with all per-second counters reset: the order becomes `A3 C3 A4 C4 A5`.

### 10.5 Single user in the queue

If only user A has work, A is bounded by `personal_cps`, not `global_cps`. With `personal_cps = 2` and `global_cps = 5`, A starts 2 calls per second and **3 units of global CPS go unused every second.** This is correct and intended — personal CPS exists precisely to stop one user consuming the entire global rate. Make sure the team expects this before the demo, because it looks like a bug if you have not thought it through.

---

## 11. Mixed Call Duration Example (5 min / 30 s / 4 min)

This is the scenario to rehearse for the final demonstration, because it exercises everything at once.

**Setup:** `global_cps = 5`, `personal_cps = 2`, `global_concurrency = 10`.

| User | Queue | Call duration |
|---|---|---|
| A | 20 numbers | 300 s (5 minutes) |
| B | 20 numbers | 30 seconds |
| C | 20 numbers | 240 s (4 minutes) |

### Phase 1 — ramp (t = 0 s to 1 s)

| t | Ring walk | Dispatched | Active | Limiting factor |
|---|---|---|---|---|
| 0 | A B C A B | A1 B1 C1 A2 B2 | 5 | global CPS 5 |
| 1 | C A B C A | C2 A3 B3 C3 A4 | 10 | global CPS 5, then concurrency full |

Active mix at t = 1 s: A1 A2 A3 A4 (end at 300/300/301/301), B1 B2 B3 (end at 30/30/31), C1 C2 C3 (end at 240/241/241).

### Phase 2 — concurrency saturated (t = 2 s to 29 s)

Nothing is dispatched. The CPS budget is fully available every second and completely unused. **Concurrency is the binding constraint.** The dashboard should show `CPS usage 0/5` and `concurrency 10/10` — this is the most instructive screenshot in the whole project.

### Phase 3 — short calls recycle slots (t = 30 s onward)

| t | Calls ending | Slots freed | Dispatched (ring order from pointer at B) | Note |
|---|---|---|---|---|
| 30 | B1, B2 | 2 | B4, C4 | CPS allowed 5; only 2 slots existed |
| 31 | B3 | 1 | A5 | Pointer had reached A |
| 60 | B4 | 1 | B5 | B's 30 s call recycles its own slot |
| 61 | — | 0 | — | |
| 90 | B5 | 1 | C5 | **The slot B freed goes to C, not back to B** |

That last row is the important teaching point: **a freed slot belongs to the global pool and is handed to whoever the Round Robin pointer reaches next.** User B does not get a private claim on the slot its own call released.

### Phase 4 — long calls release in a burst (t = 240 s onward)

| t | Event | Slots freed | Effect |
|---|---|---|---|
| 240 | C1 ends | 1 | 1 dispatch |
| 241 | C2, C3 end | 2 | 2 dispatches |
| 300 | A1, A2 end | 2 | 2 dispatches |
| 301 | A3, A4 end | 2 | 2 dispatches |

Even when 5 slots free up across adjacent seconds, no more than `global_cps = 5` can start in any one second, and no more than `personal_cps = 2` per user. If 8 slots were ever freed in the same second, 5 would start immediately and 3 would wait for the next second — **CPS smooths the burst that concurrency would otherwise allow.** This interaction is the single best thing to demonstrate.

### Observable outcome

- B (30 s calls) finishes its 20 numbers long before the others, because its calls return slots to the pool quickly.
- A (5-minute calls) finishes last, holding slots the longest.
- All three received **identical initiation opportunities**. Fairness here means equal turns at the dispatch gate, not equal talk time. Say this out loud during the demo — it is the distinction the project is meant to teach.

---

## 12. Ravan AI Integration Notes and Open Questions

### 12.1 What we know and will use

- Endpoint: `POST https://api.ravan.ai/api/v1/calling/create-call`
- Authentication: the `X-Api-Key` request header
- Calls are initiated from the backend only; the key is never exposed to the browser

### 12.2 What must be confirmed before writing the live provider

Do not guess at any of these. Member 2 confirms each from the official documentation or a controlled test call, and records the answer in `docs/api-notes.md`. **Until these are answered, build against the mock provider only.**

- [ ] Exact request body field names (destination number, agent identifier, metadata, callback URL)
- [ ] Required number format (E.164 with `+`, country code handling)
- [ ] Response shape on success, and the field holding the provider's call identifier
- [ ] Error response shapes and HTTP codes for: invalid key, malformed number, rate limited, insufficient balance
- [ ] Whether status webhooks are supported; if so, the event names, payload shape, and any signature/verification scheme
- [ ] Whether a callback URL is set per-call in the request or configured once in the dashboard
- [ ] Whether a call-status read endpoint exists for polling, and its rate limits
- [ ] The provider's own CPS and concurrency limits, and the exact response when they are exceeded
- [ ] Whether an idempotency key or client reference is accepted on create-call
- [ ] The complete set of terminal status strings, so our mapping table is exhaustive

### 12.3 Design that survives either answer

Build the provider layer behind one small interface with two operations — *create a call* and *read a call's status* — and three implementations' worth of behaviour planned:

| Mode | Behaviour |
|---|---|
| `mock` | Returns a generated call id immediately, then drives the row through ringing → in_progress → a terminal status on a schedule drawn from the mock duration settings, with a configurable failure share. Used for all development and most testing. |
| `live` + webhooks | Real create-call; status advanced by inbound callbacks; reconciler acts only as a safety net for missed events. |
| `live` + polling | Real create-call; the reconciler polls non-terminal calls on an interval. Chosen automatically if webhooks turn out to be unsupported. |

The scheduler, the status service, and the whole frontend are identical in all three modes. **If the integration question is still open on demo day, the mock mode means the project is still fully demonstrable.**

### 12.4 Status mapping

Maintain one explicit mapping table from provider status strings to our internal statuses, in a single place. Any unrecognised provider status is logged to `call_events` and mapped to a safe non-terminal state — never silently dropped, and never guessed into "completed".

### 12.5 Error handling at dispatch

| Situation | Action |
|---|---|
| 4xx for a bad number | Terminal `failed` with the reason; the slot is freed; no retry |
| 401 / 403 | Terminal `failed`; **and** after 3 consecutive auth failures, pause the scheduler and raise a visible dashboard warning rather than burning the whole queue |
| 429 rate limited | Return the row to `queued`, free the slot, and let the next tick retry; log the event |
| 5xx | Return the row to `queued` once (`attempt_count` + 1); after 3 attempts mark terminal `failed` |
| Timeout / no response | Status `unverified`, slot held, reconciler resolves it |

**Never blind-retry a create-call after a timeout.** A timeout means the outcome is unknown, and a retry can place a second real call to a real person. Resolve through lookup or the idempotency key instead.

---

## 13. Edge Cases and Expected Behaviour

### Submission and validation

| # | Case | Expected behaviour |
|---|---|---|
| 1 | Empty CSV, or headers only | Reject with a clear message; no batch created |
| 2 | Missing or misnamed phone column | Reject the file; the error names the expected column |
| 3 | Mixed valid and invalid rows | Queue the valid rows, store the invalid ones as `invalid` with reasons, return both counts |
| 4 | Duplicate numbers within one file | Queue all by default; show a duplicate count. If dedup is enabled, keep the first and mark the rest `invalid` with reason "duplicate in file" |
| 5 | Same number in two different batches | Allowed — a user may legitimately call back |
| 6 | Non-numeric text, letters, emoji in the number column | `invalid` with reason "not a valid number" |
| 7 | Number with spaces, dashes, brackets | Normalise, then validate; do not reject formatting |
| 8 | Very large CSV (10,000+ rows) | Enforce a documented row cap; reject above it with a message naming the cap |
| 9 | Non-CSV file, or wrong MIME type | Reject before parsing |
| 10 | Submission while all limits are saturated | **Accepted and queued.** This must never fail — it is the core promise of the queue |

### Scheduling and limits

| # | Case | Expected behaviour |
|---|---|---|
| 11 | Concurrency full, CPS free | No dispatches; dashboard shows CPS usage 0 and concurrency at limit |
| 12 | CPS exhausted, slots free | No further dispatches until the next second |
| 13 | Every user blocked by personal CPS while global CPS remains | Global CPS is left unused — correct and intended |
| 14 | Limits lowered by admin mid-run | Effective at the next tick. **Already-active calls are never aborted**; the system drifts down to the new limit as calls end |
| 15 | Limits raised mid-run | The next tick immediately uses the extra capacity |
| 16 | Any limit set to 0 | Dispatching pauses cleanly; the queue holds; nothing is lost |
| 17 | A user's queue empties mid-ring | The user leaves the ring without consuming a turn |
| 18 | A new user uploads during a saturated run | Joins the ring and receives turns on the next pass — it does not wait for existing queues to drain |
| 19 | Only one user has work | Bounded by personal CPS, not global CPS |
| 20 | Nothing queued at all | The tick is cheap and silent; no busy-spinning |

### Provider and lifecycle

| # | Case | Expected behaviour |
|---|---|---|
| 21 | Duplicate webhook for the same event | Second one is deduplicated and changes nothing |
| 22 | Out-of-order webhooks (`completed` arrives before `in_progress`) | Terminal status wins; the late non-terminal event is recorded in `call_events` but does not reopen the row |
| 23 | Webhook for an unknown call id | Stored as an orphan event; the reconciler links it once the id is persisted; responds 200 so the provider does not retry forever |
| 24 | Webhook arriving while the create-call response is still being written | Handled by the orphan-event path; never crashes |
| 25 | Webhook with a bad or missing shared secret | Rejected; logged; no state change |
| 26 | Call never reports a terminal status | After `stale_call_timeout_seconds`, forced terminal `failed` with reason "timeout"; slot freed; logged for review |
| 27 | Scheduler crash leaving rows in `dispatching` | On startup, rows claimed longer ago than `dispatch_claim_timeout_seconds` with no `provider_call_id` return to `queued`; rows **with** a provider id go to `unverified` for the reconciler. **Never blind-requeue a row that may have placed a real call** |
| 28 | Cancel requested for an already-dispatched call | Rejected with a clear message — cancellation is only possible while `queued` |
| 29 | Two cancel requests for the same queued row | Second is a no-op; the transition function makes it idempotent |
| 30 | Invalid API credentials | Fail fast, pause the scheduler after 3 consecutive auth failures, surface a dashboard warning; do not drain the queue into failures |
| 31 | Provider returns a status string we do not recognise | Logged and mapped to a safe non-terminal state; never assumed to be completed |
| 32 | Database connection lost mid-tick | The tick fails, is logged, and the next tick retries; the queue is unharmed because it lives in the database |
| 33 | Two backend processes started by accident | **Known limitation:** effective CPS doubles. Mitigate with a startup heartbeat check that logs a loud warning if a recent heartbeat from another instance is found |
| 34 | User submits, then the call is canceled by the provider's own policy | Mapped through the status table to `failed` with the provider's reason preserved |

---

## 14. Team Distribution

| Member | Primary responsibility | Owns these folders |
|---|---|---|
| **Member 1** | Backend APIs, authentication, database, CSV processing | `app/models.py`, `app/security.py`, `app/routers/auth.py`, `app/routers/calls.py`, `app/routers/admin.py`, `app/services/phone_validation.py`, `app/services/csv_service.py`, `app/services/call_service.py` |
| **Member 2** | Queue management, scheduler, CPS, concurrency, Ravan AI integration | `app/scheduler/*`, `app/providers/*`, `app/services/status_service.py`, `app/services/settings_service.py`, `app/routers/webhooks.py` |
| **Member 3** | Frontend, dashboard, API integration, UI testing | all of `frontend/` |

### Shared ownership

| Area | Shared by | Agreement |
|---|---|---|
| `app/models.py` | 1 writes, 2 reviews | Member 2 depends on the exact status values and index set; no schema change lands without their review |
| `app/services/stats_service.py` | 2 writes the queries, 3 defines the response shape | The counter definitions must match the scheduler's own definitions exactly |
| `app/main.py` | 1 mounts routers, 2 wires the scheduler lifecycle | Keep the two concerns in separate functions to avoid merge conflicts |
| API response contract | all three | Agreed in Phase 1 and frozen; any change is announced before it is pushed |

### Cross-cutting responsibilities

- **Integration:** Member 1 owns backend wiring, Member 2 owns scheduler-to-provider wiring, Member 3 owns frontend-to-backend wiring. The weekly integration run is done by all three together.
- **Testing:** each member writes tests for their own area; Member 3 drives end-to-end UI runs; Member 2 drives limit-behaviour verification; Member 1 drives data-integrity verification.
- **Debugging:** whoever owns the failing layer leads; the other two stay available. Every non-trivial bug gets a one-line entry in `docs/test-plan.md` so the demo does not rediscover it.
- **Code review:** every pull request is reviewed by at least one other member. No direct pushes to `main`.

### Working agreements

- Branch per feature, named `member-N/short-description`.
- `main` must always start up. If a push breaks startup, fixing it is the top priority.
- The API contract is frozen in Phase 1 so Member 3 can build against it immediately.
- Member 3 builds against mock API responses from day one and does not wait for real endpoints.

---

## 15. Implementation Phases

Suggested pace: 8 phases over roughly 4 weeks. Phases 3 and 4 are the heaviest for the backend; Phase 7 is the heaviest for the frontend.

```mermaid
graph LR
    P1[Phase 1<br/>Setup] --> P2[Phase 2<br/>DB + Auth]
    P2 --> P3[Phase 3<br/>Requests + CSV]
    P3 --> P4[Phase 4<br/>Queue + RR]
    P4 --> P5[Phase 5<br/>CPS + Concurrency]
    P5 --> P6[Phase 6<br/>Ravan AI]
    P2 -.frontend proceeds in parallel.-> P7[Phase 7<br/>Dashboard]
    P6 --> P8[Phase 8<br/>Testing + Demo]
    P7 --> P8
```

---

### Phase 1 — Project Setup and Architecture Planning

#### Phase objective

Everyone can run the project locally, the repository structure exists, and — most importantly — **the API contract and the status vocabulary are agreed and written down**, so all three members can work in parallel from Phase 2 onward without blocking each other.

#### Member 1 responsibilities

- [ ] Create the repository, `.gitignore`, and the `backend/` and `frontend/` skeleton folders
- [ ] Set up the Python virtual environment and `requirements.txt` with the agreed dependencies
- [ ] Create a minimal FastAPI application that starts and serves a health endpoint
- [ ] Set up PostgreSQL locally and confirm the backend can connect
- [ ] Write `.env.example` listing every variable name with a comment on its purpose (no real values)
- [ ] Enable CORS for the Vite development origin
- [ ] Write the `README.md` setup section so a teammate can go from clone to running in under ten minutes

#### Member 2 responsibilities

- [ ] Read the Ravan AI documentation and start `docs/api-notes.md`, answering as many of the [Section 12.2](#122-what-must-be-confirmed-before-writing-the-live-provider) questions as possible
- [ ] Obtain or request API credentials and confirm the account is usable
- [ ] Draft and circulate the **status vocabulary** — the exact status strings, which occupy a concurrency slot, and the allowed transitions
- [ ] Draft the scheduler design in `docs/` as a short written note: tick interval, claim strategy, where the Round Robin pointer lives, how CPS is measured
- [ ] Confirm with the team the decision on the CPS window definition (wall-clock second vs rolling)

#### Member 3 responsibilities

- [ ] Scaffold the Vite + React project and get the development server running
- [ ] Set up routing, a page shell, and basic layout and styling conventions
- [ ] Build the API client wrapper: base URL from environment, token header injection, consistent error handling
- [ ] Create a temporary local mock of the agreed API responses so the UI can be built before the backend exists
- [ ] Confirm the frontend can reach the backend health endpoint through CORS

#### Step-by-step implementation tasks

- [ ] **1.** All three: agree on the full status list and which statuses occupy a slot (Member 2 proposes, all approve)
- [ ] **2.** All three: agree and freeze the endpoint list and response shapes from [Section 7](#7-api-endpoints)
- [ ] **3.** Member 1: repository, folders, backend skeleton, database connectivity, health endpoint
- [ ] **4.** Member 3: frontend scaffold, routing, API client, mock responses
- [ ] **5.** Member 2: documentation research, credentials, scheduler design note
- [ ] **6.** Member 1: CORS and README; verify both servers run side by side
- [ ] **7.** All three: agree branch naming, review rules, and the "`main` always starts" rule

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| Status vocabulary (M2) | Member 1's models in Phase 2; Member 3's status badges |
| Frozen API contract (all) | Everything in Phases 2, 3, and 7 |
| Backend skeleton (M1) | Member 3's CORS check |

#### Tasks that can be performed in parallel

Once the contract and status vocabulary are agreed (ideally day one), **all three members work independently for the rest of this phase.** Member 3 in particular should never wait for a real endpoint again after this point.

#### Expected outcome

Backend serves a health endpoint and connects to PostgreSQL; frontend serves a styled page shell and can call the backend; `docs/api-notes.md` and the agreed status vocabulary exist in the repository.

#### Testing checklist

- [ ] Backend starts with no errors and `/api/health` reports the database as reachable
- [ ] Frontend development server starts and renders the shell
- [ ] A frontend request to the backend succeeds with no CORS error
- [ ] A teammate can follow the README from a clean clone and reach a running system
- [ ] `.env.example` lists every variable the code will read, and contains no real secrets
- [ ] No credentials or `.env` file are committed

#### Phase completion criteria

- [ ] All three members can run backend and frontend locally
- [ ] Status vocabulary approved by all three and committed
- [ ] Endpoint list and response shapes frozen and committed
- [ ] Repository structure matches [Section 5](#5-project-folder-structure)
- [ ] Ravan AI documentation findings recorded, with open questions clearly marked as open

---

### Phase 2 — Database Design and Authentication

#### Phase objective

Every table exists with its indexes, settings are seeded, and users can register and log in. From here on, every backend route can identify who is calling it.

#### Member 1 responsibilities

- [ ] Define all five models from [Section 6](#6-database-design) with correct types, nullability, and foreign keys
- [ ] Add every index listed in Section 6.3 — **not as an optimisation afterthought; the scheduler queries them every second**
- [ ] Implement password hashing and verification
- [ ] Implement JWT creation and verification, and the current-user dependency
- [ ] Build register, login, and me endpoints with validation and clear error messages
- [ ] Add a role check dependency for admin-only routes
- [ ] Create a way to seed an initial admin user and a few test users
- [ ] Set up table creation (Alembic, or a documented one-step creation for v1)

#### Member 2 responsibilities

- [ ] Review the schema specifically for scheduler needs: status column type, index coverage, `dispatched_at` presence, uniqueness constraints
- [ ] Build `settings_service` — typed reads with defaults, validated writes, and a short-lived cache refreshed each tick
- [ ] Seed `app_settings` with the defaults from Section 6.5
- [ ] Write the status-transition rules as a data structure (allowed transitions, terminal set, occupying set) ready for Phase 4's transition function
- [ ] Verify by hand that the claim query and the concurrency count query use indexes rather than scanning

#### Member 3 responsibilities

- [ ] Build the registration page with client-side validation and server error display
- [ ] Build the login page
- [ ] Build the auth context: store the token, expose the current user, clear on logout
- [ ] Add route guards redirecting unauthenticated users to login
- [ ] Handle token expiry: a 401 from any endpoint logs the user out with a clear message
- [ ] Render a header showing the logged-in user and their role

#### Step-by-step implementation tasks

- [ ] **1.** Member 1: write all models, including indexes
- [ ] **2.** Member 2: review the schema; Member 1 applies the feedback before anything is built on top
- [ ] **3.** Member 1: create the tables and confirm the schema in the database
- [ ] **4.** Member 2: implement `settings_service` and seed the settings rows
- [ ] **5.** Member 1: hashing, JWT, current-user dependency
- [ ] **6.** Member 1: register, login, me endpoints
- [ ] **7.** Member 3: registration and login pages against the real endpoints
- [ ] **8.** Member 1: admin role dependency and seeded admin user
- [ ] **9.** Member 3: auth context, guards, 401 handling
- [ ] **10.** Member 2: write the transition rules structure and get Member 1 to confirm the status strings match the model

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| Models (M1) | Everything in the backend |
| Schema review (M2) | Table creation — do not create tables before the review |
| Login endpoint (M1) | Member 3's auth context integration (mock until then) |
| `settings_service` (M2) | Phase 5's limit reads and the admin panel |

#### Tasks that can be performed in parallel

- Member 3's entire auth UI, built against mocks until the real endpoints land.
- Member 2's `settings_service` and transition rules, which touch different files from Member 1's auth work.
- Member 1's auth endpoints and Member 2's settings work — different routers, no conflicts.

#### Expected outcome

Two or three test users plus one admin exist; a user can register, log in, receive a token, and reach a protected endpoint; the settings table holds the default limits.

#### Testing checklist

- [ ] All five tables exist with the expected columns and foreign keys
- [ ] Every index from Section 6.3 is present
- [ ] Registration rejects duplicate emails, weak passwords, and malformed emails
- [ ] Passwords are stored hashed — confirm by inspecting a row
- [ ] Login with wrong credentials fails with a generic message that does not reveal whether the email exists
- [ ] A protected endpoint rejects requests with no token, a malformed token, and an expired token
- [ ] An admin-only endpoint rejects a non-admin user
- [ ] `settings_service` returns seeded defaults, and rejects invalid writes such as a negative CPS
- [ ] Frontend route guards redirect correctly, and a 401 logs the user out

#### Phase completion criteria

- [ ] Schema complete, reviewed by Member 2, and committed
- [ ] Register / login / me working end to end from the browser
- [ ] Settings readable and writable through the service with validation
- [ ] Multiple users can be logged in simultaneously in different browsers
- [ ] Status transition rules committed and agreed

---

### Phase 3 — Individual Call Requests and CSV Uploads

#### Phase objective

Users can submit work. Rows land in `call_requests` as `queued`, validation is strict and informative, and submission is **always accepted regardless of current load**. Nothing dials yet.

#### Member 1 responsibilities

- [ ] Implement phone validation and normalisation: strip formatting, enforce the agreed format, reject anything else with a specific reason
- [ ] Implement the single-call endpoint: validate, create a batch of one, insert one `queued` row
- [ ] Implement CSV parsing: accept the agreed column name, tolerate blank lines and surrounding whitespace, enforce the row cap
- [ ] Split each upload into valid and invalid rows; insert valid as `queued`, invalid as `invalid` with `invalid_reason`
- [ ] Generate an `idempotency_key` for every row at insert time
- [ ] Return a per-row report from the upload endpoint: queued count, rejected count, and each rejection with its row number and reason
- [ ] Implement list and detail endpoints with filtering by status and batch, plus pagination
- [ ] Implement cancel for a single call and for a batch — **queued rows only**
- [ ] Enforce ownership on every read and write: a user can only ever see and touch their own calls

#### Member 2 responsibilities

- [ ] Confirm that inserted rows carry everything the scheduler needs: `user_id`, `status`, `queued_at`, `idempotency_key`
- [ ] Implement `status_service` — **the one transition function** — with the terminal guard, the allowed-transition check, and `call_events` logging on every change
- [ ] Make Member 1's cancel path go through `status_service` rather than updating status directly
- [ ] Build a seeding helper that can create a large queue across several users for scheduler testing in Phase 4
- [ ] Verify the claim query returns the oldest `queued` row per user and uses the index

#### Member 3 responsibilities

- [ ] Build the single call form: number input, inline validation, submit, success and error feedback
- [ ] Build the CSV upload component: file selection, client-side type and size check, upload progress
- [ ] Build the upload result view: queued count, rejected count, and a table of rejected rows with row numbers and reasons
- [ ] Build the call history table: status badge, number, timestamps, batch grouping, pagination
- [ ] Add status and date filters wired to the list endpoint
- [ ] Add cancel buttons, visible only for `queued` rows, with a confirmation step
- [ ] Download a sample CSV template from the UI so users know the expected format

#### Step-by-step implementation tasks

- [ ] **1.** All three: agree the CSV format — column name, whether a header is required, the row cap
- [ ] **2.** Member 1: phone validation and normalisation, with unit tests for good and bad inputs
- [ ] **3.** Member 1: single-call endpoint
- [ ] **4.** Member 3: single call form against the real endpoint
- [ ] **5.** Member 1: CSV parsing and the valid/invalid split
- [ ] **6.** Member 1: upload endpoint returning the per-row report
- [ ] **7.** Member 3: upload component and result view
- [ ] **8.** Member 2: `status_service` with guards and event logging
- [ ] **9.** Member 1: list, detail, and cancel endpoints, routing cancel through `status_service`
- [ ] **10.** Member 3: history table, filters, cancel buttons
- [ ] **11.** Member 2: queue seeding helper for Phase 4
- [ ] **12.** All three: submit 100+ rows across three users and confirm the data looks right in the database

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| CSV format agreement | Member 1's parser and Member 3's template and upload UI |
| Insert shape (M1) | Member 2's claim query |
| `status_service` (M2) | Member 1's cancel endpoint |
| List endpoint response shape (M1) | Member 3's history table |

#### Tasks that can be performed in parallel

- Member 3 builds every form and table against mocks while Member 1 writes the endpoints.
- Member 2's `status_service` and seeding helper are independent of the routers.
- Validation unit tests (M1) run alongside UI work (M3) with no contention.

#### Expected outcome

Three users can each upload a CSV and submit single calls. The database holds hundreds of `queued` rows with correct ownership, plus `invalid` rows with readable reasons. The queue has depth and is ready for a scheduler.

#### Testing checklist

- [ ] Valid single number queues successfully and appears in history
- [ ] Each invalid format is rejected with its own specific reason: letters, too short, too long, empty, wrong country format
- [ ] Numbers with spaces, dashes, and brackets are normalised and accepted
- [ ] Clean CSV queues every row
- [ ] Mixed CSV queues the valid rows and reports the invalid ones with correct row numbers
- [ ] Empty CSV, headers-only CSV, wrong column name, and non-CSV file are each rejected clearly
- [ ] A CSV above the row cap is rejected with a message naming the cap
- [ ] Duplicate numbers within a file behave as the team agreed, and the count is shown
- [ ] User A cannot see, open, or cancel any of User B's calls
- [ ] Cancel works on a `queued` row and is rejected on a non-queued row
- [ ] A second cancel on the same row is a harmless no-op
- [ ] Every status change wrote a `call_events` row
- [ ] Submitting 500 rows is accepted promptly and nothing dials

#### Phase completion criteria

- [ ] Single and bulk submission work end to end from the browser
- [ ] Validation covers all agreed cases with specific reasons
- [ ] Ownership is enforced on every call-related route
- [ ] `status_service` is the only path that changes a status anywhere in the codebase
- [ ] History, filtering, and cancel work in the UI
- [ ] A seeded multi-user queue exists for Phase 4

---

### Phase 4 — Queue Management and Round Robin Scheduling

#### Phase objective

The scheduler runs. It claims queued rows in Round Robin order across users with FIFO inside each user, and never dispatches the same row twice. Limits are deliberately left wide open in this phase so that **ordering can be verified in isolation**.

#### Member 1 responsibilities

- [ ] Add scheduler lifecycle wiring to application startup and shutdown, honouring `SCHEDULER_ENABLED`, ensuring clean cancellation on shutdown
- [ ] Add a scheduler heartbeat to the health endpoint: last tick timestamp and its age
- [ ] Provide a database session pattern safe for use inside the background loop, separate from request sessions
- [ ] Add any index Member 2 finds missing once real queries are running
- [ ] Add an admin endpoint to read current queue depth per user, for debugging the ring

#### Member 2 responsibilities

- [ ] Build the tick loop: fixed one-second interval, never two ticks overlapping, every exception caught and logged so one bad tick cannot kill the loop
- [ ] Build the Round Robin selector: ring built from users holding `queued` rows, pointer stored as the **last served user id**, persisting across ticks
- [ ] Build the claim operation: conditional update from `queued` to `dispatching` that only succeeds if the row is still `queued`, with `claimed_at` set
- [ ] Guarantee FIFO inside a user by ordering the claim query on `id`
- [ ] Build a temporary stub dispatcher that logs and immediately marks rows terminal — **no provider calls in this phase**
- [ ] Add structured per-tick logging: tick number, users in the ring, rows claimed, pointer position
- [ ] Build the startup recovery step for rows left in `dispatching` by a previous run
- [ ] Verify with a seeded multi-user queue that the dispatch order matches `A1 B1 C1 A2 B2 C2`

#### Member 3 responsibilities

- [ ] Build the queued-calls view showing current queue depth with position per user
- [ ] Add a scheduler status indicator to the dashboard — running or stopped, with heartbeat age
- [ ] Build an admin view of queue depth per user so the ring is visible during the demo
- [ ] Add polling to the history view so rows visibly change status as the scheduler works
- [ ] Prepare a side-by-side multi-user demo layout: three browser sessions, one per user, showing fair interleaving

#### Step-by-step implementation tasks

- [ ] **1.** Member 1: start and stop the loop with the application; add the heartbeat to health
- [ ] **2.** Member 2: tick loop with logging, doing nothing yet
- [ ] **3.** Member 2: query for users holding queued rows
- [ ] **4.** Member 2: Round Robin selector with a persistent pointer
- [ ] **5.** Member 2: conditional claim operation
- [ ] **6.** Member 2: stub dispatcher that marks rows terminal immediately
- [ ] **7.** All three: seed three users with 100 / 50 / 30 rows and verify the interleaving order from the logs and the database
- [ ] **8.** Member 2: startup recovery for stuck `dispatching` rows
- [ ] **9.** Member 3: queue view, scheduler indicator, admin queue-depth view
- [ ] **10.** Member 2: verify the pointer resumes correctly across ticks and that a user whose queue empties leaves the ring without consuming a turn

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| Lifecycle wiring (M1) | Member 2 cannot run the loop inside the app |
| Background session pattern (M1) | All scheduler database access |
| Seeded queue (Phase 3, M2) | Order verification |
| Heartbeat in health (M1) | Member 3's scheduler indicator |

#### Tasks that can be performed in parallel

- Member 3's entire queue and scheduler UI, built against the stats endpoints.
- Member 1's health and admin endpoints while Member 2 writes the loop.
- Member 2 can develop and test the selector logic as a standalone function before the loop is wired in.

#### Expected outcome

With limits set high, a seeded three-user queue drains in the exact order `A1 B1 C1 A2 B2 C2 …`, every row is claimed exactly once, and the dashboard shows the queue draining live.

#### Testing checklist

- [ ] The loop ticks once per second, visible in the logs
- [ ] An exception thrown inside a tick is logged and the next tick still runs
- [ ] With three equal queues, the order is strict round robin
- [ ] With unequal queues (100 / 50 / 30), the order matches [Section 10.3](#103-what-happens-as-queues-empty)
- [ ] FIFO holds inside each user — no user's row 7 goes before their row 3
- [ ] When a user's queue empties, the remaining users continue without a wasted turn
- [ ] A user who uploads mid-run starts receiving turns on the next pass
- [ ] No row is ever claimed twice — verify by counting `dispatch_attempt` events per row
- [ ] The pointer resumes across ticks rather than restarting at the first user
- [ ] Rows stuck in `dispatching` are recovered correctly on restart
- [ ] With an empty queue, ticks are cheap and produce no error noise
- [ ] Shutting down the application cancels the loop cleanly with no stack trace

#### Phase completion criteria

- [ ] One scheduler loop starts and stops with the application
- [ ] Round Robin order verified against both the equal and unequal queue cases
- [ ] FIFO within a user verified
- [ ] Double dispatch proven impossible by the claim mechanism
- [ ] Startup recovery works
- [ ] The dashboard shows live queue drain and scheduler health

---

### Phase 5 — CPS and Concurrency Management

#### Phase objective

The two limits become real and independent. **This is the heart of the project.** By the end of this phase, every example in [Section 9](#9-cps-and-concurrency--rules-and-worked-examples) can be reproduced on demand — with the mock provider only, before any real call is placed.

#### Member 1 responsibilities

- [ ] Build the admin settings endpoints: read all limits; update with validation (non-negative integers, sane upper bounds, `personal_cps` not greater than `global_cps`)
- [ ] Build the per-user CPS override endpoint, including clearing an override
- [ ] Record `updated_by` and `updated_at` on every settings change
- [ ] Build the global stats endpoint for admins, broken down per user
- [ ] Verify under load that the scheduler's per-second queries stay fast; add indexes if not

#### Member 2 responsibilities

- [ ] Build the concurrency check: a live count of rows in occupying statuses, compared against `global_concurrency`
- [ ] Build the global CPS check using the agreed window definition, counted from `dispatched_at`
- [ ] Build the personal CPS check using the same window, per user, honouring the per-user override
- [ ] Wire all three into the tick in the correct order: concurrency gate, then global CPS gate, then per-user skip
- [ ] Implement the skip-not-block rule: a user at personal CPS yields their turn immediately
- [ ] Ensure the slot is reserved at claim time, not after the provider responds
- [ ] Ensure every terminal transition frees the slot exactly once — guaranteed by derived counting plus the terminal guard
- [ ] Build the mock provider: configurable duration range, configurable failure share, realistic transitions through ringing and in_progress to a terminal status
- [ ] Build the live usage endpoint feeding the dashboard, using **exactly the same definitions as the scheduler**
- [ ] Reproduce and document every example in Section 9 against the mock provider

#### Member 3 responsibilities

- [ ] Build the usage meters: global CPS used vs limit, personal CPS used vs limit, concurrency used vs limit
- [ ] Make saturation visually obvious — a full concurrency bar should be unmistakable at a glance
- [ ] Build the admin limits form with validation, current values, and clear save feedback
- [ ] Show a notice when limits were changed recently, so a mid-demo change is visible
- [ ] Build a live counters row: submitted, queued, active, completed, failed
- [ ] Tune the polling interval to roughly 2 seconds, and stop polling when the tab is hidden
- [ ] Verify the numbers shown match the database at several moments during a run

#### Step-by-step implementation tasks

- [ ] **1.** Member 2: concurrency check wired into the tick; verify with `global_concurrency` set to 1
- [ ] **2.** Member 2: global CPS check; verify with CPS 2 and generous concurrency
- [ ] **3.** Member 2: personal CPS check with the skip rule
- [ ] **4.** Member 2: mock provider with configurable durations and failure share
- [ ] **5.** Member 2: confirm slots are reserved at claim and freed exactly once at terminal
- [ ] **6.** Member 1: admin settings endpoints with validation
- [ ] **7.** Member 2: live usage endpoint
- [ ] **8.** Member 3: usage meters, counters row, admin limits form
- [ ] **9.** All three: reproduce example A (concurrency 1, CPS 2) and confirm one call at a time
- [ ] **10.** All three: reproduce example B (concurrency 10, CPS 2) and confirm the 2-per-second ramp to 10
- [ ] **11.** All three: reproduce example C (three users, CPS 5, personal 2, concurrency 10)
- [ ] **12.** All three: change limits mid-run and confirm the effect appears on the next tick with no call aborted
- [ ] **13.** Member 2: document the reproduction steps for each example in `docs/test-plan.md`

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| `settings_service` (Phase 2, M2) | All limit reads |
| Mock provider (M2) | Any realistic duration testing — without it, calls end instantly and concurrency never saturates |
| Live usage endpoint (M2) | Member 3's meters |
| Settings endpoints (M1) | Member 3's admin form |

#### Tasks that can be performed in parallel

- Member 1's settings endpoints and Member 2's limit checks are in different files.
- Member 3 builds all meters against a fixed sample response while the real endpoint is written.
- Member 2 can build the mock provider while Member 1 writes the admin routes.

> **Order matters here:** build the mock provider early in the phase. Until calls have realistic durations, concurrency never saturates and none of the interesting behaviour can be observed.

#### Expected outcome

All three limits are enforced and independent. Every scenario in Section 9 is reproducible on demand, and the dashboard's numbers match the scheduler's own view of the world.

#### Testing checklist

- [ ] Concurrency 1, CPS 2 → exactly one active call at any moment
- [ ] Concurrency 10, CPS 2 → two starts per second until 10 are active, then starts stop
- [ ] Concurrency full with CPS free → zero dispatches, and the dashboard shows CPS usage 0 with concurrency at limit
- [ ] CPS exhausted with slots free → no dispatches until the next second
- [ ] One user alone is bounded by personal CPS, leaving global CPS partly unused
- [ ] Three users with personal CPS 2 and global CPS 5 produce the Section 9.6 pattern
- [ ] A user at personal CPS is skipped and the next user is served in the same tick
- [ ] Slots are released on `completed`, `failed`, `busy`, `no_answer`, and `canceled`
- [ ] A duplicate terminal transition does not release a second slot — verify the active count directly
- [ ] Lowering a limit mid-run takes effect next tick and aborts nothing
- [ ] Raising a limit mid-run is used immediately
- [ ] Setting a limit to 0 pauses dispatching with no data loss
- [ ] Invalid settings are rejected: negative values, non-integers, personal CPS above global CPS
- [ ] Dashboard usage figures match counts taken directly from the database
- [ ] Mock calls produce a realistic mix of terminal statuses

#### Phase completion criteria

- [ ] All three limits enforced, independent, and demonstrable
- [ ] Every Section 9 example reproduced and the steps written into `docs/test-plan.md`
- [ ] Mock provider supports configurable durations and failures
- [ ] Concurrency slots provably never double-released
- [ ] Admin can change limits from the UI and see the effect within seconds
- [ ] Dashboard usage matches scheduler behaviour exactly

---

### Phase 6 — Ravan AI Integration and Call Lifecycle

#### Phase objective

Swap the mock provider for the real one behind the same interface, and keep the lifecycle correct when the outside world is slow, repetitive, out of order, or silent. **Everything built before this phase must keep working unchanged.**

#### Member 1 responsibilities

- [ ] Add provider-related fields to responses where the UI needs them: `provider_call_id`, `last_error`, `duration_seconds`, `attempt_count`
- [ ] Build the call detail endpoint's event timeline from `call_events`
- [ ] Ensure the webhook route is excluded from JWT authentication and uses shared-secret verification instead
- [ ] Add an admin endpoint listing recent failures with their reasons, for demo-day debugging
- [ ] Confirm no credential ever appears in a response body, a log line, or an error message

#### Member 2 responsibilities

- [ ] Finish `docs/api-notes.md` — every question in [Section 12.2](#122-what-must-be-confirmed-before-writing-the-live-provider) answered from documentation or a controlled test call
- [ ] Implement the live provider's create-call against the confirmed request shape, with the `X-Api-Key` header and an explicit timeout
- [ ] Persist `provider_call_id` immediately on success and transition to `initiated`
- [ ] Implement the full dispatch error table from [Section 12.5](#125-error-handling-at-dispatch): 4xx, auth failure, 429, 5xx, timeout
- [ ] Implement the status mapping table, with unknown statuses logged rather than guessed
- [ ] Implement the webhook handler: verify the secret, append to `call_events`, deduplicate, transition through `status_service`, return 200 fast
- [ ] Handle orphan webhooks whose call id is not yet linked
- [ ] Implement the reconciler: poll non-terminal calls that have been quiet too long; force-terminal anything past `stale_call_timeout_seconds`; resolve `unverified` rows
- [ ] Implement the auth-failure circuit breaker that pauses the scheduler after 3 consecutive auth failures
- [ ] Place a small number of real test calls to a consented number and compare the observed lifecycle against the mapping table
- [ ] Confirm that switching `provider_mode` between `mock` and `live` requires no code change anywhere else

#### Member 3 responsibilities

- [ ] Add the full status set to the badge component, with distinct, readable styling for each terminal status
- [ ] Build the call detail view with the event timeline, duration, provider call id, and error reason
- [ ] Show a visible banner when the scheduler is paused by the circuit breaker, naming the reason
- [ ] Add a provider-mode indicator so nobody demonstrates in the wrong mode by accident
- [ ] Build the failures view: recent failures with reasons, filterable by status
- [ ] Display duration in the history table once calls complete

#### Step-by-step implementation tasks

- [ ] **1.** Member 2: complete the API notes; **do not start the live provider until the request and response shapes are confirmed**
- [ ] **2.** Member 2: live create-call with timeout and immediate persistence of the call id
- [ ] **3.** Member 2: the dispatch error table, case by case
- [ ] **4.** Member 2: status mapping table
- [ ] **5.** Member 2: webhook handler with verification, dedup, and the orphan path
- [ ] **6.** Member 1: webhook route excluded from JWT; secret verification in place
- [ ] **7.** Member 2: reconciler and stale-call timeout
- [ ] **8.** Member 2: circuit breaker on repeated auth failure
- [ ] **9.** Member 1: detail endpoint with the event timeline; admin failures endpoint
- [ ] **10.** Member 3: badges, detail view, failures view, provider-mode indicator, paused banner
- [ ] **11.** All three: a small controlled live test — a handful of calls to consented numbers only
- [ ] **12.** All three: compare observed statuses against the mapping table and correct any gaps
- [ ] **13.** Member 2: re-run the Phase 5 limit scenarios in live mode and confirm the limits still hold

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| Confirmed API shapes (M2) | The entire live provider implementation |
| Webhook availability answer (M2) | Whether the reconciler is a safety net or the primary mechanism |
| Detail endpoint (M1) | Member 3's timeline view |
| Circuit breaker state (M2) | Member 3's paused banner |

#### Tasks that can be performed in parallel

- Member 3's entire Phase 6 UI, built against mock-mode data — mock and live produce the same response shapes.
- Member 1's detail and failures endpoints while Member 2 integrates the provider.
- The reconciler can be developed and tested in mock mode by deliberately leaving mock calls unterminated.

#### Expected outcome

Real calls can be placed through Ravan AI; statuses advance correctly through webhooks or polling; slots are released on terminal statuses; duplicate and out-of-order events are harmless; and the whole system still runs in mock mode with a single settings change.

#### Testing checklist

- [ ] A real call is created and its provider id stored
- [ ] Status advances through to a terminal state, and the slot is released
- [ ] Duration is recorded on completion
- [ ] A duplicate webhook changes nothing — verify counters before and after
- [ ] An out-of-order webhook does not reopen a terminal row
- [ ] A webhook with a bad secret is rejected and logged
- [ ] A webhook for an unknown call id returns 200 and is stored as an orphan, then linked
- [ ] A 4xx for a bad number gives terminal `failed` with the reason and frees the slot
- [ ] A 429 returns the row to `queued` and it is retried on a later tick
- [ ] A simulated timeout produces `unverified`, holds the slot, and is resolved by the reconciler
- [ ] Three consecutive auth failures pause the scheduler and show the banner
- [ ] A call that never terminates is force-closed after the stale timeout and its slot freed
- [ ] Switching between `mock` and `live` requires no code change
- [ ] All Phase 5 limit scenarios still hold in live mode
- [ ] No credential appears in any log, response, or error message
- [ ] Every status seen from the provider exists in the mapping table

#### Phase completion criteria

- [ ] `docs/api-notes.md` complete, with any remaining assumption explicitly labelled as an assumption
- [ ] Live calls work end to end, verified against consented numbers
- [ ] Status tracking works through the confirmed mechanism, with the reconciler as backup
- [ ] Duplicate dispatch and duplicate slot release both proven impossible
- [ ] All error cases from Section 12.5 handled and tested
- [ ] Mock mode still fully functional as the demo fallback

---

### Phase 7 — Frontend Dashboard and Backend Integration

#### Phase objective

Pull everything into one clean, understandable dashboard. Most components already exist from earlier phases; this phase is about **completeness, correctness of the displayed numbers, and polish**.

> This phase has been running in parallel since Phase 1. Treat it as the consolidation and verification pass, not the start of frontend work.

#### Member 1 responsibilities

- [ ] Review every endpoint the dashboard calls for correct ownership scoping and sensible pagination defaults
- [ ] Optimise the stats queries so 2-second polling from several browsers does not strain the database
- [ ] Add any aggregate the UI still needs rather than letting the frontend compute totals from paginated pages
- [ ] Standardise error response shapes across every route so the frontend can handle them uniformly
- [ ] Confirm each admin route rejects non-admin users

#### Member 2 responsibilities

- [ ] Verify the live usage endpoint reports exactly what the scheduler enforces, with no definitional drift
- [ ] Add scheduler diagnostics useful on screen: last tick time, rows claimed in the last tick, users currently in the ring
- [ ] Support Member 3 in reading the numbers correctly — especially the "CPS 0 while concurrency is full" case, which looks wrong until explained
- [ ] Provide a repeatable demo seeding path: three users, known queue sizes, known mock durations

#### Member 3 responsibilities

- [ ] Assemble the dashboard: counters row, usage meters, submission forms, recent activity
- [ ] Ensure every required element is present: submitted, queued, active, completed, failed, CPS usage, concurrency usage, call history, single-call form, CSV upload, admin limits
- [ ] Implement shared polling with a single interval, cleanup on unmount, and pause when the tab is hidden
- [ ] Handle all UI states properly: loading, empty, error, and partial data
- [ ] Make status changes visible without a full-page flicker on each poll
- [ ] Make the layout usable at the resolution the demo will actually be given on
- [ ] Hide admin-only UI for non-admin users — not merely disable it
- [ ] Add a short on-screen legend explaining CPS versus concurrency, so the demo audience can follow along
- [ ] Remove all development mocks and confirm every view runs on real endpoints

#### Step-by-step implementation tasks

- [ ] **1.** Member 3: finalise the dashboard layout with all required elements in place
- [ ] **2.** Member 3: shared polling hook applied consistently across views
- [ ] **3.** Member 1: review and optimise the endpoints the dashboard polls
- [ ] **4.** Member 2: add scheduler diagnostics to the live endpoint
- [ ] **5.** Member 3: wire diagnostics into the dashboard
- [ ] **6.** Member 3: loading, empty, and error states everywhere
- [ ] **7.** Member 3: admin panel gated by role, with validation feedback
- [ ] **8.** All three: run three browsers as three users and verify every number against the database
- [ ] **9.** Member 3: remove mocks; verify all views against the live backend
- [ ] **10.** All three: a full walkthrough rehearsal of the demo flow

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| Live usage + diagnostics (M2) | The meters and scheduler panel |
| Aggregate endpoints (M1) | Accurate counters that do not depend on pagination |
| Error shape standardisation (M1) | Uniform frontend error handling |
| Demo seeding path (M2) | The rehearsal |

#### Tasks that can be performed in parallel

- Member 3's layout and state handling, independent of the backend tuning.
- Member 1's query optimisation and Member 2's diagnostics, in separate files.
- All three can rehearse the demo narrative while the final polish lands.

#### Expected outcome

One dashboard that makes the system's behaviour legible: what was submitted, what is waiting, what is live, what finished, and exactly which limit is currently holding things back.

#### Testing checklist

- [ ] Every required dashboard element is present and populated
- [ ] Counters match direct database counts at several points during a run
- [ ] Usage meters match the scheduler's own view
- [ ] Polling refreshes roughly every 2 seconds and stops when the tab is hidden
- [ ] No memory leak or runaway interval after navigating between pages repeatedly
- [ ] Loading, empty, and error states all render sensibly
- [ ] An expired token logs the user out cleanly from any view
- [ ] Non-admin users never see admin controls
- [ ] Admin limit changes take visible effect within a few seconds
- [ ] Three concurrent browser sessions each show only their own data, with shared global usage figures
- [ ] The UI stays responsive with 500+ rows in history
- [ ] No console errors during a full run
- [ ] No development mock remains in the code

#### Phase completion criteria

- [ ] Dashboard complete and verified against the database
- [ ] All views on real endpoints, no mocks
- [ ] Role-based UI gating works
- [ ] Polling is efficient and leak-free
- [ ] A full demo flow can be performed from the UI alone

---

### Phase 8 — Testing, Debugging, and Final Demonstration

#### Phase objective

Prove the system does what it claims under realistic multi-user load, fix what the testing finds, and rehearse a demonstration that clearly teaches queueing, CPS, concurrency, and fairness.

#### Member 1 responsibilities

- [ ] Write unit tests for phone validation and CSV parsing, covering every rejection reason
- [ ] Write integration tests for auth: registration rules, login failure, token expiry, role enforcement
- [ ] Write integration tests for ownership isolation across users
- [ ] Verify data integrity after a full run: no orphan rows, counts reconcile, no row left in a non-terminal status
- [ ] Finish the README: setup, environment variables, how to run, how to switch provider modes, known limitations
- [ ] Document the single-scheduler-instance limitation prominently

#### Member 2 responsibilities

- [ ] Write tests for the Round Robin selector, including the skip and empty-queue cases
- [ ] Write tests for each limit check at its boundary: at the limit, one below, one above
- [ ] Write tests for `status_service`: every allowed transition, every rejected transition, idempotent repeats
- [ ] Run a soak test: 500+ calls across three users in mock mode, and confirm the limits were never exceeded at any point
- [ ] Analyse `dispatched_at` after the soak test to prove no second ever exceeded `global_cps`
- [ ] Analyse the status history to prove concurrency never exceeded `global_concurrency`
- [ ] Test recovery: kill the backend mid-run, restart, confirm the queue resumes with no double dispatch
- [ ] Finish `docs/test-plan.md` with reproduction steps and results for every scenario

#### Member 3 responsibilities

- [ ] Run the full UI test matrix: every form, filter, pagination path, and error state
- [ ] Test the multi-user scenario in three browsers simultaneously
- [ ] Test session edge cases: expiry mid-action, logout during an upload, refresh mid-run
- [ ] Confirm all displayed numbers against the database one final time
- [ ] Prepare the demonstration: a scripted sequence with known seed data and expected screen states at each step
- [ ] Prepare the fallback: mock mode, pre-seeded data, and a recording of a successful run in case of live trouble

#### Step-by-step implementation tasks

- [ ] **1.** Each member writes the tests for their own area
- [ ] **2.** Member 2: the 500-call three-user soak test in mock mode
- [ ] **3.** Member 2: analyse dispatch timestamps and prove both limits held throughout
- [ ] **4.** All three: the 5 min / 30 s / 4 min scenario from [Section 11](#11-mixed-call-duration-example-5-min--30-s--4-min), end to end, with screenshots at each phase
- [ ] **5.** All three: work through every case in [Section 13](#13-edge-cases-and-expected-behaviour) and record the actual behaviour
- [ ] **6.** All three: fix everything the testing found; retest each fix
- [ ] **7.** Member 2: crash-and-restart recovery test
- [ ] **8.** Member 1: data integrity verification after the full run
- [ ] **9.** Member 1 and 3: finish README and test-plan documentation
- [ ] **10.** Member 3: build the demo script with expected screen states
- [ ] **11.** All three: full rehearsal, twice, timed
- [ ] **12.** All three: prepare answers to the questions the demo will attract — why CPS shows 0 while concurrency is full, why a short-call user does not get its own slot back, why global CPS goes unused with one user

#### Dependencies between members

| Depends on | Blocked work |
|---|---|
| All features complete | Meaningful soak testing |
| Soak test results (M2) | The bug-fix list |
| Fixes complete | The rehearsal |
| Demo seed data (M2) | Member 3's demo script |

#### Tasks that can be performed in parallel

- All three write their own tests simultaneously.
- Documentation (M1, M3) proceeds alongside soak testing (M2).
- Demo preparation (M3) runs alongside bug fixing, using mock mode.

#### Expected outcome

A demonstrably correct system, a documented test plan with results, a rehearsed demonstration, and a working fallback.

#### Testing checklist

- [ ] Every unit and integration test passes
- [ ] Soak test: 500+ calls, three users, limits never exceeded in any second
- [ ] Timestamp analysis confirms global CPS was respected in every single second of the run
- [ ] Status analysis confirms concurrency never exceeded its limit at any moment
- [ ] Round Robin fairness holds across the entire soak test, not just the first few seconds
- [ ] All 34 edge cases from Section 13 exercised, with actual behaviour recorded
- [ ] Crash-and-restart leaves no double dispatch and no lost rows
- [ ] No orphan rows and no rows stuck non-terminal after a completed run
- [ ] The mixed-duration scenario behaves exactly as Section 11 predicts
- [ ] A clean clone can be set up from the README alone by someone who has not seen the project
- [ ] Demo rehearsed twice, within its time budget
- [ ] Fallback path tested and ready

#### Phase completion criteria

- [ ] All tests passing and committed
- [ ] Soak test results documented with evidence that limits held
- [ ] Every edge case recorded with its observed behaviour
- [ ] README and test plan complete
- [ ] Demo script written, rehearsed, and timed
- [ ] Known limitations documented honestly, including the single-instance constraint
- [ ] All three members can explain any part of the system, including parts they did not write

---

## 16. Final End-to-End Testing Checklist

The acceptance list. Run it top to bottom before the demonstration.

### Setup and access

- [ ] Clean clone, README followed, system running in under fifteen minutes
- [ ] Database schema created with every table and index
- [ ] Settings seeded with the documented defaults
- [ ] Three test users and one admin exist
- [ ] No secret committed anywhere in the repository history

### Authentication

- [ ] Registration succeeds; duplicate email and weak password are rejected
- [ ] Login succeeds; wrong credentials are rejected with a generic message
- [ ] Protected routes reject missing, malformed, and expired tokens
- [ ] Admin routes reject non-admin users
- [ ] Three users stay logged in simultaneously in three browsers

### Submission

- [ ] Single valid number queues and appears in history
- [ ] Every invalid format is rejected with its specific reason
- [ ] Formatted numbers are normalised and accepted
- [ ] Clean CSV queues all rows
- [ ] Mixed CSV queues the valid rows and reports the invalid ones with row numbers
- [ ] Empty, headers-only, wrong-column, over-cap, and non-CSV files are rejected clearly
- [ ] Submission succeeds while limits are fully saturated
- [ ] Users cannot see or touch each other's calls

### Queue and fairness

- [ ] Equal queues produce strict round robin order
- [ ] Unequal queues (100 / 50 / 30) interleave as `A1 B1 C1 A2 B2 C2 …`
- [ ] FIFO holds within each user
- [ ] A user at personal CPS is skipped and the next user is served in the same tick
- [ ] A user whose queue empties leaves the ring without wasting a turn
- [ ] A user joining mid-run receives turns on the next pass
- [ ] No row is ever dispatched twice

### Limits

- [ ] Concurrency 1, CPS 2 → one active call at a time
- [ ] Concurrency 10, CPS 2 → two per second until 10 active, then stop
- [ ] Concurrency full → zero dispatches even with CPS free
- [ ] CPS exhausted → zero dispatches even with slots free
- [ ] A single user is bounded by personal CPS, not global CPS
- [ ] Slots are released on every terminal status
- [ ] A duplicate terminal event never releases a second slot
- [ ] Limit changes take effect on the next tick without aborting active calls
- [ ] A limit of 0 pauses cleanly with no data loss
- [ ] Invalid limit values are rejected

### Provider and lifecycle

- [ ] Mock mode runs the whole flow with realistic durations and a mix of outcomes
- [ ] Live mode places real calls and stores provider call ids
- [ ] Statuses advance to terminal states and durations are recorded
- [ ] Duplicate, out-of-order, orphan, and unverified webhooks are all handled
- [ ] Bad-number, auth, rate-limit, server-error, and timeout paths all behave as specified
- [ ] The circuit breaker pauses the scheduler after repeated auth failures
- [ ] Stale calls are force-closed and their slots freed
- [ ] Switching provider modes needs no code change

### Dashboard

- [ ] All required elements present and populated
- [ ] Counters and meters match the database
- [ ] Polling refreshes about every 2 seconds and pauses when hidden
- [ ] Loading, empty, and error states all render
- [ ] Admin UI hidden from non-admins
- [ ] Responsive and readable at the demo resolution
- [ ] No console errors during a full run

### Resilience

- [ ] Backend killed mid-run and restarted: queue resumes, no double dispatch, no lost rows
- [ ] Database briefly unavailable: ticks fail, are logged, and recover
- [ ] 500+ call soak test with limits provably respected in every second
- [ ] No orphan or stuck rows after the run
- [ ] Logs are informative enough to debug a failure without a debugger

### Demonstration

- [ ] Demo script written with expected screen state at each step
- [ ] Rehearsed twice, within the time budget
- [ ] The mixed-duration scenario from Section 11 runs as predicted
- [ ] Fallback (mock mode + seeded data + recording) tested and ready
- [ ] Every member can explain CPS, concurrency, Round Robin, and the slot lifecycle
- [ ] Known limitations documented and ready to be stated honestly

---

## 17. Glossary

| Term | Meaning in this project |
|---|---|
| **CPS** | Calls Per Second — a rate limit on how fast calls may *start*. Resets every second. |
| **Concurrency** | A capacity limit on how many calls may be *active at once*. Freed only when a call ends. |
| **Global CPS** | The per-second start budget shared by all users. |
| **Personal CPS** | The per-second start budget for one user, so no user can consume the whole global rate. |
| **Concurrency slot** | One unit of the global concurrency limit; held from claim until a terminal status. |
| **Terminal status** | A final state a call can never leave: completed, failed, busy, no_answer, canceled, invalid. |
| **Occupying status** | A status that holds a concurrency slot: dispatching, initiated, ringing, in_progress, unverified. |
| **Claim** | The conditional update from `queued` to `dispatching` that guarantees exactly one dispatch per row. |
| **Round Robin** | Serving waiting users one turn each in rotation, so nobody is starved. |
| **FIFO** | First in, first out — the ordering within a single user's queue. |
| **Ring** | The current set of users holding at least one queued row. |
| **Pointer** | The last-served user id; it persists across ticks so fairness spans seconds, not just one second. |
| **Tick** | One iteration of the scheduler loop; once per second. |
| **Dispatch** | Handing a claimed row to the provider layer to actually place the call. |
| **Reconciler** | The background task that polls quiet calls, resolves unverified ones, and force-closes stale ones. |
| **Idempotent** | Safe to repeat — doing it twice has the same effect as doing it once. The property that makes duplicate webhooks harmless. |
| **Mock mode** | A simulated provider that exercises the entire system without placing real phone calls. |
