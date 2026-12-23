# Member 1 API and integration contracts

These payloads implement the endpoint descriptions in the plan. The repository did
not contain agreed response schemas. OpenAPI at `/openapi.json` is the
machine-readable contract for Member 3.

- Register with JSON `email`, `password`, and optional `full_name`. Login returns
  `access_token` and `token_type`. `GET /api/auth/me` includes role, override, and
  effective personal CPS.
- Submit a single call with JSON `phone_number`. Upload CSV via multipart `file`.
  The report contains `batch_id`, `queued_count`, `rejected_count`, `duplicate_count`,
  and `rejections`, each with `row` and `reason`. Rows use physical CSV line numbers.
  Numbers contain 8–15 digits after the plus sign. Invalid CSV records retain
  `original_input` and have an empty normalized `phone_number`.
- Paginated endpoints return `items`, `total`, `page`, and `page_size`. Batch summaries
  include `status_counts`. A call detail includes its ordered `events` plus
  `provider_call_id`, `attempt_count`, `last_error`, and `duration_seconds`.
  Raw provider payloads stay in PostgreSQL.
- A queued call can be canceled. Repeating cancellation for the same call returns
  its canceled record. A dispatch claim that wins the row lock causes a 409.
  Batch cancellation returns `batch_id` and `canceled_count`.
- Summary counts all accepted calls as submitted, including canceled calls. Invalid
  input is counted separately in batch progress. Active means one of the plan's
  occupying statuses. Failed sums failed, busy, and no_answer. Global statistics
  include a `per_user` breakdown, including users with zero calls.
- Admin settings accept a partial object using the keys in the plan. Responses include
  per-setting audit fields. Current bounds are 1,000 CPS, 10,000 concurrent calls,
  durations from 1 to 86,400 seconds, and failure percentage from 0 to 100.
  These are application validation bounds pending team review and provider limits.
- Admin per-user CPS accepts `personal_cps_override` as an integer or null to clear it.
- Errors use `{"error":{"code":"…","message":"…"}}`. Validation errors may include
  `fields` with locations and validation codes. Resource lookups for another
  user's records return 404. Secrets and request field values are excluded from
  validation failures.

## Member 2 adapters

Build the integrated app with `create_app(integrations=Integrations(...))`. See
`backend/app/interfaces.py` for callback signatures.

- **Scheduler.** The callback receives the async session factory and a heartbeat
  function to call once per tick. It owns its child tasks and awaits their
  cancellation before returning. The process switch controls whether the task runs.
  The persisted admin pause switch is read and interpreted by the scheduler.
- **Transition.** Cancellation invokes the shared status service while holding a
  PostgreSQL row lock and transaction. The adapter commits neither status nor events
  itself. It applies and audits the transition in the supplied session. The
  scheduler must claim by conditional update from queued to dispatching. The
  cancellation audit source is `user`. The application returns 503 for queued
  cancellation during API-only operation.
- **Webhook.** The route authenticates the `X-Webhook-Secret` header before processing
  the JSON object, without user JWT authentication. The header name is the proposed
  shared-secret contract until Ravan webhook support and verification are confirmed.
  The adapter receives an async session inside a transaction. Event mapping,
  deduplication, orphan linking, and transition rules are owned by that adapter.
  A valid request returns 503 while the adapter is absent, preserving retryability.
- **Live usage.** The adapter uses the same CPS window as dispatch enforcement and
  returns an authorized user's live usage snapshot. While the adapter is absent the
  endpoint returns 503, so unavailable measurements are visible to the UI.
  `global_cps`, `personal_cps`, and `global_concurrency` are objects with
  `used` and `limit`. The snapshot also contains `scheduler_running`,
  `scheduler_last_tick_at`, `scheduler_paused`, and `provider_mode`.
- **Schema.** Call history is indexed on `queued_at`, the creation timestamp in the
  prescribed model. PostgreSQL builds the provider ID index for its unique
  constraint. Index-compatible event dedup uses UTC second granularity when
  `provider_event_id` is absent and the event is linked to a call. An unlinked event
  without an event ID needs deduplication at the adapter's linking boundary.

