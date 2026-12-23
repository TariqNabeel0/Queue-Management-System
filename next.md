# Member 2 implementation handoff

Member 2 owns the queue scheduler, Round Robin selection, dispatch limits, shared call status service, provider adapters, webhook processing, reconciliation, and scheduler verification. Use [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) for the full architecture, especially Sections 8–13 and the eight phase checklists. Use [Member 1's API contracts](docs/member1-api.md) and [verification report](docs/member1-implementation-report.md) for the code already in this repository.

**Start with Phases 1–3.** Agree on the lifecycle and CPS window, implement the shared status service, and connect it to cancellation. Then build the scheduler with a stub, followed by the mock provider and the limit tests. Complete the Ravan contract before implementing or enabling live calls.

## Integration points already available

| Area | Existing seam | Member 2 work |
| --- | --- | --- |
| Application | [`create_app`](backend/app/main.py), [`Integrations`](backend/app/interfaces.py), [scheduler runtime](backend/app/scheduler_runtime.py) | Register the four callbacks through an integrated application factory. Document how to launch that factory with one worker and one scheduler replica. |
| Cancellation | [`call_service.py`](backend/app/services/call_service.py) | Supply `transition(db, call, target, *, source)`. The caller owns the synchronous session, row lock and commit. Cancellation uses source `user`. |
| Scheduler | [`database.py`](backend/app/database.py) | Supply an async scheduler callback that receives the async session factory and heartbeat callback. Own and drain dispatch and reconciliation tasks on shutdown. |
| Settings | [schema and defaults](backend/app/models.py), [admin settings service](backend/app/services/settings_admin.py) | Reuse the seeded `app_settings` rows, admin validation and auditing. Provide typed scheduler-side reads and a snapshot refreshed at each tick. |
| Webhook | [`webhooks.py`](backend/app/routers/webhooks.py) | Supply an async handler that receives an authenticated JSON object and a transaction-scoped async session. The route owns authentication, commit and HTTP acknowledgement. |
| Usage | [`stats.py`](backend/app/routers/stats.py), [`LiveStats`](backend/app/schemas.py) | Supply `live_usage(db, user)` using the scheduler's limit definitions. Coordinate schema additions for diagnostics and pause reasons with Member 3. |

With no adapters registered, queued cancellation, live usage, and otherwise-valid webhooks return 503. Submission, history, admin settings, and summary statistics already run. The process setting `SCHEDULER_ENABLED` controls task startup. The persisted `scheduler_enabled` value is the admin dispatch gate. Keep the local scheduler lock and the single-replica deployment model.

## Phase 1 — Design and provider discovery

- [ ] Draft a scheduler design note under `docs/`. Cover the one-second tick, conditional claim, Round Robin pointer, capacity calculation, CPS window, recovery, and how the dashboard derives the same usage values.
- [ ] Agree on a fixed UTC wall-clock second or a rolling one-second window. The plan recommends a wall-clock second. Document boundary behavior, the timestamp source, and how usage and test evidence will use it.
- [ ] Publish the status vocabulary and allowed transitions. Resolve how direct terminal reports, repeated events, out-of-order events, and explicitly retryable responses fit the transition graph.
- [ ] Start `docs/api-notes.md`. Confirm Ravan's exact create-call request and response fields, required number format, authentication, error shapes, insufficient-balance behavior, account CPS and concurrency limits, and terminal statuses.
- [ ] Confirm webhook availability, event IDs and payloads, callback URL configuration, verification, status polling and polling rate limits, and support for an idempotency key or client-reference lookup.
- [ ] Obtain credentials through the approved team channel. Verify account access through official documentation or a controlled authorized check. Keep credentials in backend configuration. Use mock mode for development.

## Phase 2 — Schema review, settings and transition rules

- [ ] Review the migrated PostgreSQL schema with Member 1. Check `status`, `claimed_at`, `dispatched_at`, `attempt_count`, `provider_call_id`, `idempotency_key`, event deduplication, the FIFO index, and the occupancy and CPS indexes.
- [ ] Check all ten defaults seeded by Alembic. Reuse the migration and existing admin write path. Add scheduler-side typed settings reads and refresh the snapshot once per tick, so admin edits apply on the next tick. Share parsing and validation rules where practical.
- [ ] Define and test the canonical status sets. Occupying statuses are `dispatching`, `initiated`, `ringing`, `in_progress`, and `unverified`. Terminal statuses are `invalid`, `canceled`, `completed`, `failed`, `busy`, and `no_answer`. A queued row waits outside occupancy.
- [ ] Verify claim, occupancy and CPS queries with PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` on representative data. Member 1's report has baseline plans. Recheck actual scheduler queries after wiring.

## Phase 3 — Shared status service and queue fixtures

- [ ] Implement `backend/app/services/status_service.py`. Centralize allowed transitions, terminal guards, repeat handling, timestamp and duration updates, and event creation. A committed status change and its audit event must succeed together.
- [ ] Use the same transition policy from synchronous cancellation and asynchronous scheduler, webhook, mock, and reconciliation paths. Respect the owning transaction. Claim needs a conditional database update and must record its audit event in the same transaction.
- [ ] Register the cancellation adapter. Verify repeat cancellation is harmless, batches cancel only their queued rows, and a concurrent claim and cancel have one winner.
- [ ] Check the submission path produces the fields the scheduler needs, including an idempotency key for every call. Add a repeatable seed helper for three test users and queues of 100, 50, and 30 calls. Run it against a dedicated development or test database.
- [ ] Verify FIFO uses the lowest queued call ID for each user. Validate ownership, audit records, and the claim/cancel race against PostgreSQL using the real adapter.

## Phase 4 — Round Robin scheduler and stub dispatch

- [ ] Implement the loop under `backend/app/scheduler/`. Tick once per second with no overlap. Send a heartbeat each tick, including paused or idle ticks. Log tick failures and continue on the next tick. Propagate cancellation and release resources.
- [ ] Build the ring from users with queued rows. Keep the last served user ID in memory, resume from its successor next tick, wrap around, and tolerate users leaving or joining the ring. Use FIFO by call ID within each user.
- [ ] Atomically claim the oldest queued row for the selected user with a `status = queued` condition. Set the claim and dispatch timestamps and increment the attempt count at claim. Commit the reservation before handing work to a dispatch task. A lost claim must leave the budget available and allow the tick to make progress.
- [ ] Start with a stub that records the dispatch and drives the row to a valid terminal state through the status service. Log tick number, ring size, claims and pointer without logging credentials or phone numbers.
- [ ] Add startup recovery for aged `dispatching` rows using `dispatch_claim_timeout_seconds`. Requeue only a claim established as unsent or otherwise safe to repeat. A row missing a locally stored provider ID may already have been accepted. Hold ambiguous live attempts in `unverified` pending lookup or a confirmed provider idempotency mechanism.
- [ ] Verify equal and unequal queue orders, pointer continuity across ticks, join/leave behavior, cheap empty ticks, restart, clean shutdown, and exactly one successful initial claim per row.

## Phase 5 — Dispatch limits, mock provider and live usage

- [ ] Derive concurrency from the count of occupying rows. Reserve a slot when a claim commits. Count CPS from dispatch attempts using the agreed window and honor `personal_cps_override` when present. Audit each attempt so a retry cannot erase an earlier attempt from accounting or verification.
- [ ] Gate in this order: available global concurrency, available global CPS, then the selected user's effective personal CPS. Skip a capped user and try the next one. Stop when all eligible users are exhausted. Bound the tick even when claims lose races.
- [ ] Read settings on the next tick. A pause or a lowered limit stops or restricts new claims while active calls continue. Allow webhook and reconciliation work to continue while dispatch is paused. Zero-valued limits must retain queued work.
- [ ] Introduce a provider interface with `create_call` and `get_call_status`. Build the mock implementation first. Assign provider IDs, simulate ringing and in-progress states, and produce terminal outcomes with configurable duration and failure rate. Provide deterministic durations and outcomes for integration tests.
- [ ] Connect `GET /api/stats/live` through `LiveStats`. Use shared occupancy and CPS query definitions, consistent window boundaries, and the authenticated user's effective personal limit.
- [ ] Reproduce Section 9 with the mock provider. Test the `(global CPS, concurrency)` settings `(2, 1)`, `(1, 5)`, `(5, 2)`, `(2, 10)`, `(0, 5)`, and `(5, 0)`. For global CPS zero, set default personal CPS and existing overrides to compatible values through admin settings. Check separate personal overrides, fairness, saturation, and live increases and decreases.

## Phase 6 — Ravan, webhooks and recovery

- [ ] Complete `docs/api-notes.md` before implementing the live adapter. Record evidence for confirmed fields and mark anything still unknown. Agree on config precedence between persisted `provider_mode` and `CALL_PROVIDER_MODE`. Gate live use on confirmed provider limits and credentials.
- [ ] Implement Ravan create-call using the confirmed payload, `X-Api-Key`, and explicit network timeouts. Persist `provider_call_id` promptly on acceptance and transition to `initiated`. Use provider idempotency or client-reference lookup when supported.
- [ ] Route dispatch failures explicitly. A definite bad-number rejection is terminal. A 401/403 is terminal and contributes to the three-consecutive-auth-failure pause. A definite 429 can be requeued for a later tick. For 5xx responses, agree on an exact bounded retry rule and require evidence a retry is safe. An ambiguous response or timeout stays `unverified` and holds its slot pending reconciliation. A retry must never risk a second real call for the same request.
- [ ] Add an explicit provider-to-internal status map. Record unknown statuses safely and preserve the current lifecycle until meaningful evidence arrives. Record late events without reopening terminal rows. Handle normal terminal transitions when an earlier callback is missing.
- [ ] Implement the webhook handler behind the authenticated route. Match the confirmed provider verification contract and coordinate any change to `X-Webhook-Secret` with Member 1. Deduplicate by provider event ID where available, otherwise use the agreed linked-call/status/time key. Store unknown provider call IDs as orphan events, then link and replay safely when the provider ID is persisted. Handle races between webhooks, create responses and polling.
- [ ] Implement the reconciler. Poll quiet active calls if supported, resolve `unverified` via confirmed lookup, and handle stale rows using the configured timeouts. Agree on evidence and timeout policy before freeing a slot if the provider may still have an active call. Record reconciliation outcomes and compare them with provider state.
- [ ] Implement the auth-failure circuit breaker. Stop admitting new dispatches after three consecutive auth failures, expose the pause reason, and document operator recovery. Keep logs and public error messages free of credentials and raw provider secrets.
- [ ] Verify mock/live response-shape parity, error outcomes, callback ordering, duplicate and orphan handling, credential redaction, cutoff behavior, and recovery in automated mock tests. Run controlled live tests only with explicit authorization and consented numbers.

## Phase 7 — Dashboard and demo integration

- [ ] Add scheduler diagnostics for the last tick, claims in the last tick, ring size, provider mode, and pause state and reason. Coordinate payload changes with Member 3 and avoid leaking queue data for other users through the personal dashboard.
- [ ] Compare live usage and diagnostics with PostgreSQL during a run. Show how available CPS can coexist with full concurrency, and how an available slot goes to the next eligible user in Round Robin order.
- [ ] Provide one repeatable mock demo seed with three users, known queues, and deterministic durations. Verify it through the normal API and help Member 3 validate the meters and pause banner.

## Phase 8 — Regression, recovery and acceptance

- [ ] Test every allowed and rejected transition, repeated events, terminal immutability, and release of occupied slots. Cover Round Robin skips, pointer wrap and restart, empty queues, joins and leaves, and FIFO. Test all three limits one below, at, and one above each boundary.
- [ ] Run a 500+ dispatch soak across three users in mock mode. Analyze attempt timestamps against both global and personal CPS windows and reconstruct occupancy from transitions. Reconcile submitted, queued, active, terminal, and orphan records. Report lost rows, duplicate provider calls, and any expected retry attempts separately.
- [ ] Kill and restart the backend during a run, including an in-flight attempt. Verify that safe work resumes, ambiguous work is reconciled, and rows are not lost or double-dialed. Test a temporary database failure and tick recovery.
- [ ] Run both mixed-duration scenarios: Section 11's three-user ramp with global CPS 5, personal CPS 2 and concurrency 10, and the Member 1 follow-up scenario with global CPS 2 and concurrency 2. In the latter, A and B start first, C waits, B's 30-second completion releases a slot for C, and A's five-minute call continues while C runs for four minutes. Use deterministic mock durations or a controlled clock and record the actual dispatch and completion order.
- [ ] Finish `docs/test-plan.md` with commands, seeded data, measured results, relevant PostgreSQL evidence, and any unverified live scenarios. Rerun Member 1's suite with the adapters wired and provide an integrated startup command and demo seed for the next teammate.

## Decisions to close before dispatch work

| Open point | What to agree and record |
| --- | --- |
| Status graph and dispatch stub | Agree legal paths for conditional claim, definite retry, recovery, and a terminal callback arriving before an intermediate callback. Keep terminal rows immutable. |
| CPS window and attempt audit | Select one window, use the same attempt definition for enforcement and presentation, and preserve timing evidence across retries. |
| Round Robin examples | Correct Section 10.4 in the test expectations. With only A and C and personal CPS 2, the next tick dispatches `A3 C3 A4 C4`, leaving one unit of global CPS available. Section 9.6's five calls at second 0 would free five slots at second 60 if they all last exactly 60 seconds. |
| Provider failures and recovery | Resolve Section 12's ambiguous 5xx retry count and Section 13's missing-provider-ID recovery rule. Provider acceptance can precede local persistence, so the recorded policy needs a safe path for uncertain outcomes. |
| Live configuration and webhook contract | Confirm Ravan's fields, limits, timeout behavior, verification mechanism, credential handling, and mock/live precedence before enabling live operation. |

## Handoff is ready when

- [ ] The normal integrated app wires all four adapters. Submissions, cancellation, mock dispatch, usage, webhook processing and reconciliation work through their real entry points.
- [ ] PostgreSQL evidence demonstrates FIFO, cross-user fairness, all three limits, cancellation and claim safety, and restart recovery. Integrated mock smoke tests and the 500+ call dispatch soak have recorded results.
- [ ] `docs/api-notes.md` and `docs/test-plan.md` are current, and the next developer can run the mock demo with the documented launch and seed commands. Any pending live verification is explicitly recorded.
