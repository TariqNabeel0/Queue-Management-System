Voice call queue | Team plan
Start with Tariq’s part only. Each member finishes their own checklist, tests it and hands over the working version. Read this plan before using next2.md or next3.md.
What the demo must prove
Personal CPS limits how many calls one user starts in any rolling second. All of that user’s CSV rows and single submissions share the same allowance.

Global concurrency limits how many calls are in progress across all users. A call holds its slot from dispatch until it ends. Every start must pass both checks.

Uploading 100 numbers adds 100 requests to the queue. Only the scheduler may start calls. A free slot alone is never enough if the next user has exhausted their CPS.
Required checks before the demo passes
Run each simulation from an empty queue. Keep calls active for several seconds unless a duration is given.
Scenario	What must happen
A has 2 CPS, 1 shared slot, 3 requests	Only A1 starts. A2 and A3 wait. An unused CPS allowance cannot create another slot.
A has 1 CPS, 5 slots, 3 requests	A’s starts are at least 1 second apart, even with empty slots.
A and B each have 1 CPS, 2 slots	A1 and B1 can start together. Each has its own allowance.
A has 1 CPS, 1 slot, A1 lasts 0.2 seconds	A2 waits until at least 1 second after A1 started, even though the slot is already free.
A submits one number and a CSV at 1 CPS	Both inputs share A’s allowance. Consecutive starts remain at least 1 second apart.
Member 2 verifies these rules using recorded call times. Member 3 makes them visible. The three API routes alone complete only Tariq’s handoff.
Start fresh once
Tariq handles this step once. Keep the previous branch and local work intact. Use a separate Git worktree on a new branch from the last verified commit before the old implementation. Keep unrelated changes and these three planning files. If the starting commit is unclear, ask for it before changing anything. Members 2 and 3 continue from the latest handoff, without repeating this step.
Who does what?
Order	Owner	Deliverable	How we know it works
1	Member 1 · Tariq	FastAPI, single requests, CSV and in-memory queue	Three routes work in /docs. Every accepted request stays queued.
2	Member 2	Scheduler, simulated calls and Ravan AI integration	Personal CPS and shared concurrency both hold. A free slot gets reused. See next2.md.
3	Member 3	One HTML page with a form and live queue	The page submits requests and shows status changes from the backend. See next3.md.
Use one FastAPI process. No database, login, Redis, separate workers or frontend framework. Restarting clears memory. Use simulated calls for the team demo.
Step 1 · Member 1 · Tariq
Keep the backend in main.py unless the project already has a suitable entry point. Use one in-memory list for all requests. Use Python’s CSV reader. Add only the dependencies the routes need.
- [ ] Support three demo users, A, B and C. Trim phone numbers and store them as text. Allow digits with an optional leading plus sign.
- [ ] Create one small function that appends a request with a unique id, user_id, phone and status. Set status to queued. Leave started_at and ended_at empty until Member 2 records the actual times.
- [ ] Add the three routes below. Both submission routes use the same function. Neither starts calls, spends CPS or reserves a slot.
- [ ] Return a clear client error for an unknown user, invalid single number, missing phone column or CSV with no valid numbers. These failures must leave the list unchanged.
Shared API for all three members
Route	Input	Result
POST /calls	JSON fields user_id and phone	Saved request with id, user_id, phone, status, started_at and ended_at
POST /calls/upload	Form fields user_id and file. CSV header must include phone.	Counts named accepted and skipped. Skip invalid or blank phone values.
GET /calls	None	List of all requests in submission order, with their latest status
Check your part in /docs
1. Start with an empty list. Submit one valid phone number for A.
2. Upload a CSV for B containing two valid numbers and one invalid number. Expect 2 accepted and 1 skipped.
3. List requests. Expect three different IDs in A, B, B order, all queued with both times empty.
4. Try an invalid number for C and a CSV without the phone header. Both should fail and the list should still contain three requests.
5. Submit one number and a small CSV for A. Verify all rows use the same user_id and appear in the same list in order.
Stop after these checks. Share the working version with Member 2 and the API table with Member 3. Do not add a scheduler, provider calls, frontend or settings endpoints in Step 1.
Step 2 · Member 2
- [ ] Use Tariq’s existing list. Pick eligible users in turns and preserve each user’s submission order.
- [ ] Apply a personal calls-per-second limit and one shared cap on simultaneous calls. Start with simulated calls and verify both limits.
- [ ] Connect Ravan AI behind an explicit live mode. Keep simulation as the default. Follow next2.md for the checks.
Step 3 · Member 3
- [ ] Build one page for user selection, one phone number or CSV, and a table of requests.
- [ ] Use the three routes above. Show start and end times plus the total active across all users. Refresh every two seconds. Follow next3.md for the checks.
Final demo
Queue A1, B1, C1 and A2 before the simulation starts. With three slots, start A1, B1 and C1. Give them durations of 5 minutes, 30 seconds and 4 minutes. B1 finishes first. A2 should take its slot while A1 and C1 continue. For a quick demo use 15, 4 and 12 seconds respectively so the UI has time to refresh.