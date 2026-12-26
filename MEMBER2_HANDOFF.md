# Member 2 handoff

The app runs from the repository root in one FastAPI process. Both submission
routes append to Tariq's in-memory list. The scheduler chooses a queued row using
Round Robin across A, B, and C and FIFO within each user. It checks the shared
concurrency and personal CPS limits, records the dispatch, and marks the row
active before yielding. Each call runs independently. One terminal update sets
the end time and releases the slot. The original list stays in submission order.

## Run the backend and tests

PowerShell, from the repository root:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:QUEUE_MODE = "simulation"
.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
```

Use a separate terminal for tests. The provider suite injects an in-process HTTP
mock even when exercising the application's live-mode startup.

```powershell
.venv\Scripts\python.exe -m pytest -q -s
```

The `-s` output includes each observed call ID, user, monotonic start and end
times, duration, configured limits, measured CPS and occupancy, and terminal
status. Event order resolves equal timestamps. The CPS count at dispatch includes
starts in `(t - 1 second, t]` for the same user. Occupancy includes the new call
and every preceding dispatch that has yet to reach a terminal event.

Production requirements are FastAPI, Uvicorn, python-multipart, and HTTPX. Pytest
is a development dependency. Environment settings are read at process startup.

| Variable | Default | Purpose |
| --- | --- | --- |
| `QUEUE_MODE` | `simulation` | Use the simulator or explicitly select `live` |
| `QUEUE_CPS_A`, `QUEUE_CPS_B`, `QUEUE_CPS_C` | `2` each | Starts per user in a rolling second |
| `QUEUE_CONCURRENCY` | `3` | Total active calls across all users |
| `QUEUE_POLL_INTERVAL` | `0.025` | Scheduler wait in seconds between eligibility checks |
| `QUEUE_SIMULATION_DELAY` | `2.0` | Simulated call duration in seconds |
| `QUEUE_SIMULATION_SUCCESS` | `true` | Choose simulated success or failure |
| `RAVAN_API_KEY` | empty | Backend-only key required in live mode |
| `RAVAN_AGENT_ID` | empty | Provider agent UUID required in live mode |
| `RAVAN_FROM_PHONE` | empty | Provider-owned caller ID in E.164 format |
| `RAVAN_REQUEST_TIMEOUT` | `10.0` | Time limit for a provider request, in seconds |
| `RAVAN_STATUS_POLL_INTERVAL` | `2.0` | Wait before each provider status lookup, in seconds |

Set a user's CPS to zero to pause that user's dispatches. Set shared concurrency
to zero to pause all dispatches. Configuration changes are read at startup, and
the in-memory demo queue starts empty in a new process.

## API and Member 3 check

- `POST /calls` takes JSON such as `{"user_id":"A","phone":"+14155550101"}`. It
  returns a queued call with the six fields shown below.
- `POST /calls/upload` takes multipart fields `user_id` and `file`, with a
  `phone` CSV column. It returns counts such as `{"accepted":2,"skipped":1}`.
- `GET /calls` returns the same records in submission order. The browser can
  poll every two seconds and derive all four counts from those statuses.

```json
[
  {
    "id": 1,
    "user_id": "A",
    "phone": "+14155550101",
    "status": "completed",
    "started_at": "2026-12-23T10:30:15.125Z",
    "ended_at": "2026-12-23T10:30:17.125Z"
  }
]
```

Member 3 can submit a single number and CSV rows at `/` or `/docs` and watch them
move through the existing page. Use `QUEUE_SIMULATION_DELAY=5` to make the active
state visible across two-second polls. For a rate-limit check, use
`QUEUE_CPS_A=1` and submit three A calls, then compare their start times. The test
suite runs a shorter version of the mixed-duration demo using separate simulated
call durations in the fixture. Coordinate the browser walkthrough via [next3.md](next3.md).

## Verification

The initial in-process FastAPI baseline passed all three original routes and
confirmed invalid single and CSV requests left the list unchanged. The first
simulation suite passed 17 pytest cases covering TC01–TC21 before any provider
code was added. The async smoke tests stalled inside the Windows sandbox and ran
successfully outside it. Test traffic to Ravan was mocked. Zero real calls were
placed. The final full run passed 40 tests, with zero failed or skipped, in 10.43 seconds. A loopback Uvicorn smoke test also returned both submitted calls as completed through the original three routes.

The timing evidence showed that a Windows async timer could wake before the configured simulation delay had fully elapsed. The simulator now waits against a monotonic deadline, and the suite asserts that the 200 ms fixture reaches at least that duration. The lifespan also reserves its scheduler ownership before the first provider setup await and rejects overlapping startup.

| Checks | Expected result and observed outcome |
| --- | --- |
| TC01–TC05 | Occupancy stayed within capacity, starts at 1 CPS were at least 1 second apart, A and B could start together, a short completion preserved the cooldown, and CSV shared the single-request allowance |
| TC06–TC07 | A1, B1 and C1 started first. When B1 completed, A2 started with A1 and C1 still active |
| TC08, TC17 | Duplicate and conflicting terminal updates left the original outcome and end time intact and freed one slot |
| TC09, TC15 | With 100 A rows and two rows each for B and C, the first six dispatches were A, B, C, A, B, C. GET and the original list preserved submission order |
| TC10–TC13 | Full and CPS-limited queues waited, idle checks stayed bounded, and a simulated handler error finalized the call as failed and freed capacity |
| TC14, TC18–TC19 | Concurrent submissions had unique IDs and dispatched once, shutdown drained workers, and full occupancy preserved the cursor |
| TC16 | A start at the exact one-second boundary ceased to count. One nanosecond before that boundary it still counted |
| TC20–TC21 | Simulation could complete without constructing an outbound HTTP client. All original routes and input handling passed |
| Mocked Ravan | Verified create payload and internal session ID, active capacity during create and polling, all documented terminal outcomes, invalid settings, auth and input rejection, 429, 5xx, transport errors, timeouts, malformed payloads and lookup recovery. The integrated live-mode mock passed the same rolling CPS and occupancy checks |

In the first complete run, the short-call test recorded A1 ending after 219 ms
and A2 starting exactly 1,000 ms after A1's start. At that second dispatch the
observed use was 1 of 1 CPS and 1 of 1 active slot. In the mixed-duration run,
B1 completed after 47 ms and A2 started at the same recorded monotonic instant,
with 3 of 3 occupied slots after its dispatch. Dispatch and completion event order
established that B1 released its slot first.

## Ravan contract and remaining verification

- Live mode posts to the documented create-call endpoint using the agent UUID,
  source and destination numbers, and `X-Api-Key`. The adapter keeps the returned
  session UUID internally. The public API retains its six original fields. [Create Call reference](https://docs.ravan.ai/api-reference/calling/create-call)
- The adapter polls the authenticated session detail endpoint. A matching session
  ID and `completed` finalize successfully, including recipient hangups reported
  as completed. The documented terminal outcomes
  `failed`, `busy`, `no_answer`, and `voicemail` finalize as failed. Other
  statuses and unsuccessful lookups keep the call active. [Session Detail reference](https://docs.ravan.ai/api-reference/calling/get-session-detail) · [After-Call outcomes](https://docs.ravan.ai/api-reference/webhooks/call-completed)
- Explicit create rejections including 429 are recorded as failures without
  automatic redial. A timeout, transport failure, 5xx or malformed acknowledgement
  can conceal provider acceptance. The adapter holds the slot and records a
  sanitized warning for manual reconciliation. Verify uncertain attempts in the
  provider account before restarting or resuming live dispatch. The public
  create-call reference supplies the session ID on success and does not specify a
  safe idempotency or request-status lookup for a missing acknowledgement. [Create Call reference](https://docs.ravan.ai/api-reference/calling/create-call) · [Agni error codes](https://docs.ravan.ai/guides/error-codes)
- The live backend accepts `POST /webhooks/ravan` in two formats. The public
  reference uses `call.completed` with `org_id` and `data`. Observed live agent
  deliveries use `call_completed` with `call_session.id`,
  `call_session.organization_id`, and `call_session.status`. Both become the same
  completion hint. Other event types such as `room_started` receive HTTP 422.
  Agni's public reference does not specify a delivery signature or authentication header, so the callback
  wakes the call worker for an authenticated session-detail check. The worker
  uses that response to determine the outcome and stops polling after confirmation.
  Periodic polling covers missing callbacks and inconclusive checks.
  [After-Call Webhook reference](https://docs.ravan.ai/api-reference/webhooks/call-completed)

### Configure and verify webhook delivery

1. Set the live environment variables shown in `.env.example` in your deployment
   environment. Start one worker. Set the application log level to INFO to see
   `ravan_completion_hint_received`, `provider_terminal_confirmed`, and
   `call_finalized`. Expose the receiver
   through HTTPS at a URL such as
   `https://queue.example.com/webhooks/ravan`.
2. In the Ravan agent builder, open **Webhook Settings**, add that URL to the
   agent, and save. The standard registration takes a URL. Leave
   `RAVAN_WEBHOOK_TOKEN` empty for direct delivery. If your gateway or sender
   can reliably supply the backend's optional `X-Ravan-Webhook-Token` header,
   set the same value in `RAVAN_WEBHOOK_TOKEN`. A mismatched or missing header
   then receives HTTP 401. Even with that header, session detail must confirm
   the terminal status. Optionally set `RAVAN_ORG_ID` to your organization
   UUID. A callback from another organization then gets HTTP 403, and a
   session-detail result must also match the configured organization.
3. For local delivery testing, run the live backend on localhost and forward an
   HTTPS tunnel to it. Use a test agent and expose only the webhook through
   a local reverse proxy or ingress rule. The demo's call and settings routes
   have no application authentication. Register the tunnel's HTTPS URL with
   `/webhooks/ravan` appended. Repeat registration if the tunnel URL changes.
4. With approval to make test calls, use one concurrency slot and queue two
   calls for users with available CPS. Let the test agent end the first call.
   Check the ingress access log for a 200 on `POST /webhooks/ravan` and the
   backend log for `ravan_completion_hint_received event=call_completed`, then
   check for `provider_terminal_confirmed`, `call_finalized`, and the next
   `call_dispatched`. Use `GET /calls` to verify
   the first call's terminal status and timestamp. A 200 acknowledges the hint.
   `provider_terminal_confirmed trigger=webhook` identifies confirmation by a
   lookup awakened by a webhook. `trigger=polling` identifies confirmation by
   a scheduled fallback lookup, including an in-flight poll that wins the race.

The callback accelerates a single lookup per mapped session. Duplicate hints
coalesce, and early hints are held in a bounded cache during call creation.
Unknown sessions never cause a provider lookup. The callback, fallback polling,
and call finalization share one worker per call, so they share the same
concurrency and CPS rules. For production, apply webhook ingress rate and
request-size limits, restrict the other routes, and use durable queue/session
storage with a reconciliation process for uncertain calls before scaling to
multiple workers or replicas.

Live account access and behavior remain unverified. Use a single worker and one
replica. The call list, scheduler cursor, rate histories, and provider IDs are
process-local and disappear on restart. The application has no user
authentication. The handoff/demo command binds only to localhost.

## Files

- `main.py` wires the lifespan and notifies the scheduler after queue inserts.
- `queue_config.py` defines and validates environment settings.
- `queue_scheduler.py` owns dispatch, simulation, timing, and terminal changes.
- `ravan_provider.py` handles provider requests and authenticated polling.
- `requirements.txt` adds the async HTTP client. Development requirements, pytest
  configuration, and the two files under `tests/` run the verification suite.
- `.gitignore` excludes local environment and generated artifacts.
