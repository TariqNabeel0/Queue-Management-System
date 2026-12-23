Member 3 | One-page demo
Use the working FastAPI app from Member 2. You can sketch the page earlier using Tariq’s API table. Keep this task to a single HTML page with plain CSS and JavaScript. Leave scheduling and provider logic in the backend.
1. Build the form
- [ ] Add a dropdown for A, B and C, a text field for a phone number and a submit button.
- [ ] Add a CSV picker and an upload button. Show a small hint that the file needs a phone column.
- [ ] Serve the page at / from the existing FastAPI app. Coordinate the small page route with Tariq. Keep the three existing API routes unchanged.
2. Connect the page
User action	What the page should do
Submit one number	Send user_id and phone as JSON to POST /calls. Keep the phone as text.
Upload a CSV	Send user_id and file as form data to POST /calls/upload. Show the accepted and skipped counts.
Open or refresh the page	Read GET /calls. Show id, user_id, phone, status, started_at and ended_at. Show milliseconds and a dash for empty times.
- [ ] Refresh the table after successful submissions and every two seconds. Refreshing should only read the list.
- [ ] Show counts for queued, active, completed and failed based on the returned rows. The user dropdown controls submissions. The table shows all three users. Label the total active count as shared across all users.
- [ ] Show clear errors for invalid input or an unavailable backend. Disable the relevant submit button while a request is pending.
- [ ] Leave CPS and concurrency settings in the backend. Do not add a login page, charts or an admin panel.
3. Check the demo with Member 2
1. Submit one number for A. Upload two valid rows and one invalid row for B. Check that the upload shows 2 accepted and 1 skipped.
2. Submit a CSV without the phone header. Check that an error appears and the row count stays the same.
3. Set one shared slot in the backend and use simulated calls long enough to see the queue. Verify that only one row is active and another starts after it finishes.
4. Refresh the browser. The same request IDs should remain and no new call should be submitted.
5. Ask Member 2 to set A to 1 CPS with 5 slots. Submit 3 numbers for A. Compare their recorded start times. Each gap must be at least 1 second.
6. With A and B each at 1 CPS and 2 shared slots, queue one call for each before the simulation starts. Show that both can start in the same second.
7. Run the three-user demo from the team plan. When B1 ends, show A2 taking the free slot while A1 and C1 continue.
Use the backend timestamps to demonstrate CPS. Counting changes between two-second refreshes can hide calls that start and finish between polls.

Done when the team can submit both ways and see the queue move without manually refreshing. No real calls are needed.