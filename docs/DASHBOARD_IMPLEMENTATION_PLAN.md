# Dashboard implementation plan

## Existing architecture

`main.py` owns the FastAPI lifespan, submission and campaign routes, settings and webhook validation. `queue_scheduler.py` manages a single in-memory round-robin queue, per-user rolling one-second dispatch windows, and shared slot reservations. `ravan_provider.py` submits outbound calls and verifies terminal states using authenticated session lookups. Both callback formats are completion hints. The existing frontend is plain HTML/CSS/JavaScript. There is no application authentication or active database integration.

## Proposed architecture

```text
Browser (localhost) -> FastAPI dashboard routes
                       |-> Scheduler snapshot (live counts/CPS/heartbeat)
                       |-> SQLite analytics (local lifecycle and verified billing)
                       |-> Cached Ravan read-only analytics service
Public tunnel -> webhook-only gateway -> localhost webhook handler
```

The scheduler remains the sole dispatch authority. Existing call submission, campaigns, settings and webhook routes retain their public contracts. Use durable local numeric IDs and a unique provider session ID. Store lifecycle changes at submission, dispatch, provider acknowledgement, authenticated detail and finalization. Separate organization session inventory from local application calls. Persist masked destinations, timestamps, and exact decimal credit values; retrieve sensitive detail on demand only with explicit local operator opt-in. Interrupted records are diagnostic history. Restarting does not restore queue execution or guarantee global provider slot accounting.

## Provider contract

Verified against the official [documentation index](https://docs.ravan.ai/llms.txt) and [API overview](https://docs.ravan.ai/).

- [Organization profile](https://docs.ravan.ai/api-reference/organizations/profile) uses GET `/api/v1/organizations/profile/{id}`, with `X-Api-Key` and the organization's UUID. The profile is an unwrapped object. The returned ID must match the configured organization. Available credits are `total_credits`; plan, limits, subscription and period fields are supplied directly.
- [Session detail](https://docs.ravan.ai/api-reference/calling/get-session-detail) uses GET `/api/v1/calling/call-sessions-detail/{id}` with `X-Api-Key`. The successful response wraps a snake_case session in `data`. Credits use `credit_breakdown.total_credits`; missing values remain null. Cost is displayed as reported.
- [List sessions](https://docs.ravan.ai/api-reference/calling/list-sessions) uses GET `/api/v1/calling/call-sessions` with `X-Api-Key`. The envelope contains `data.callSessions` with camelCase fields and snake_case credit breakdown entries. One-based pagination uses `page` and `page_size`. Documented filters include agent, status, channel, caller number, search, ISO start date boundaries and ascending/descending sorting. The response schema does not specify a total or next-page token. Iterate bounded pages with deduplication and report incomplete syncs.
- [Webhook](https://docs.ravan.ai/api-reference/webhooks/call-completed) documents the callback payload; the existing live-format compatibility stays in place. Verification uses the session-detail API.
- [Analytics guide](https://docs.ravan.ai/guides/analytics) describes platform-level reports. The [billing guide](https://docs.ravan.ai/guides/billing) was inaccessible, so no undocumented pricing or analytics formula is used.

## File responsibilities

- `analytics_store.py` manages SQLite schema, lifecycle records, organization sessions, webhook diagnostics, and utilization samples.
- `ravan_analytics.py` normalizes provider fields, caches profile data, handles read-only retries, synchronization and reconciliation.
- `dashboard_api.py` exposes filtered, paginated records, CSV, aggregates and live scheduler stats.
- `frontend/dashboard.*` implements a responsive multi-section dashboard linked from the existing submission UI.
- `webhook_gateway.py` exposes a dedicated tunnel target with only the webhook POST route.

## Phase acceptance criteria

| Phase | Acceptance |
|---|---|
| 1 | Document architecture and verified provider contract. |
| 2 | Backend-only profile/detail/list requests, decimal credits, nullable fields, bounded failures. |
| 3 | Durable history across restart, unique sessions, idempotent updates, distinct simulation/live records. |
| 4 | Dashboard APIs derive live stats from scheduler, history from SQLite, provider freshness from cache. |
| 5 | Overview with dates, KPIs, trends and freshness. |
| 6 | Live reservations, queue waiting, rolling CPS and eligibility. |
| 7 | Filter/sort/page/export and call detail with access-controlled sensitive fields. |
| 8 | Separate organization balance and verified application usage, breakdowns and threshold. |
| 9 | Callback diagnostics, completion sources, provider failures and scheduler heartbeat. |
| 10 | User/agent aggregates, localhost operator access, webhook-only tunnel target; document missing account authentication. |
| 11 | Mocked API and scheduler regression tests, persistence and UI checks, read-only live verification when reachable. |

Use UTC date boundaries. Present provider-derived conversation duration separately from simulated execution duration. Success rate is completed scheduler outcomes divided by known terminal outcomes. Usage is summed over verified terminal session details, with pending record counts. No paid calls or agent changes are required for verification.
