Member 2 | Queue and call handling
Start from Tariq’s working backend after his three routes pass. Keep the existing routes, request fields and in-memory list. Do not reset the project or build the UI.

Your main job is to enforce both limits on every start. Use the same scheduler for single numbers, CSV rows, simulated calls and live calls.
1. Pick the next request
- [ ] Keep the limits in simple backend settings. Start with A, B and C at 2 calls per second each and 3 shared slots. These are demo values.
- [ ] Run one background scheduler in the existing FastAPI process. Let it be the only place that starts calls.
- [ ] Rotate through A, B and C. Pick the oldest queued request for the next eligible user. Remember whose turn comes next, even when all slots are busy.
- [ ] Use a monotonic clock for timing. For each user, keep start times less than one second old, including calls that already ended. Skip a user at their limit and try the next one. If all slots are occupied or nobody is eligible, wait briefly and check again.
- [ ] In one scheduler step, check both limits, mark the request active and record its start before yielding control. Count dialing and ringing against the shared slots. Let each call finish independently.
- [ ] Populate started_at on dispatch and ended_at when the call ends. Return both through GET /calls as UTC timestamps with milliseconds. Leave the list in submission order.
2. Test with simulated calls first
Use a configurable delay for each simulated call. Update the original request to completed or failed when it ends. An active request occupies one slot. Once it reaches a final state, repeated updates must have no effect.
Test	Expected result
A submits 3 calls at 2 CPS with 1 shared slot.	Only one runs at a time. The other two wait.
A submits 3 calls at 1 CPS with 5 slots.	A’s starts are at least one second apart.
A and B each have 1 CPS with 2 free slots.	Both can start within the same second.
A has 1 CPS, 1 slot. A1 ends after 0.2 seconds.	A2 cannot start until at least 1 second after A1 started.
A submits one number and a CSV at 1 CPS.	They share the same allowance. Consecutive starts for A are at least 1 second apart.
A1, A2, B1 and C1 are queued before the scheduler starts. There are 3 slots.	A1, B1 and C1 start first. If B1 ends after 1 second, A2 takes its slot while A1 and C1 continue.
A call fails and its final update arrives twice.	Exactly one slot becomes free.
Check recorded times for every run. At each start, count starts by that user in the preceding second, excluding the exact one-second boundary and including the new start. The count must stay within that user’s CPS. Count all calls already started and still unfinished at that instant. That total must stay within global concurrency. A screenshot alone can miss short bursts.
3. Add Ravan AI after the simulation passes
- [ ] Keep simulation on by default. Only live mode should call the provider. Read the API key from the backend environment.
- [ ] Use POST https://api.ravan.ai/api/v1/calling/create-call with X-Api-Key and the supplied request format. Save the returned call identifier.
- [ ] Use the documented status lookup or webhook to detect when the call ends. A successful create response alone does not mean the call has ended.
- [ ] Map confirmed successful endings to completed and confirmed failures, busy or unanswered outcomes to failed. On an uncertain timeout, check the provider status before retrying or freeing a slot. Flag anything you cannot verify.
- [ ] Keep the same four UI statuses throughout. They are queued, active, completed and failed.
Handoff to Member 3 — Share the working simulation, the settings used and the checks that passed. Mention if live mode remains unverified. Do not place real calls during automated tests.