# Demo checklist

> This describes the first version of the page (one fixed hall). The page has since been replaced; see the README.

The Winter Hacks demo video must be **under 3 minutes**. Aim for **2:35**, which leaves a margin. The words to say are in [DEMO_SCRIPT.md](DEMO_SCRIPT.md); this file has the commands and the clicks.

There are two paths:

- **Path A, local AWS tools: works now.** The real Lambda functions run in the AWS SAM CLI's local API, against DynamoDB Local. It was rehearsed three times; see [DEMO_RESULTS.md](DEMO_RESULTS.md).
- **Path B, deployed on AWS: to complete and verify in Step 12.** The hackathon rules require the video to show AWS itself, so the submitted video should follow Path B once the stack is deployed. Path A is the fallback, and the rehearsal.

## Path A: local AWS tools

What it shows, and what it does not:

- **Shown:** the AWS SAM CLI (`sam local start-api`) serving the API from `backend/template.yaml`, with the project's real Lambda handlers running in the official Lambda image for Python 3.12 on arm64; DynamoDB Local (AWS's own image) holding the guests, tables, rules, plan versions and run records; the React page calling that API.
- **Not shown:** Step Functions and its Map state. sam local cannot run state machines, so here the API function runs the four workflow steps itself (`WORKFLOW_BACKEND=local` in `backend/env.local.json`), with the solver attempts as parallel processes. Not shown either: API Gateway's IAM authorizer (sam local prints a warning that it does not emulate it), Amplify Hosting, real AWS latency.
- **Step Functions Local** is optional and not part of the 2:35. It runs the real solve state machine definition, but **with mocked Lambda responses**: no Lambda code runs inside it. If you show it, say so. Its commands are in the Step Functions Local row of [AWS_HANDOFF.md, "What ran on this machine (Step 7)"](AWS_HANDOFF.md#what-ran-on-this-machine-step-7).
- **Never say** that this run is deployed on AWS. It runs on this computer, with AWS's local tools.

### Before recording (about 10 minutes)

Run these from the repository root, in this order. They need Docker Desktop running, the SAM CLI, `backend/.venv` and `frontend/node_modules` (setup in [testing.md](testing.md#what-it-needs)). Nothing here calls AWS: every credential is a dummy.

1. **Start DynamoDB Local fresh and create the tables.** It keeps its data in memory, so taking it down empties it, and the table view later shows only the demo event.

   ```sh
   docker compose -f docker-compose.local.yml down
   scripts/local_aws_up.sh
   ```

2. **Start the SAM CLI's local API** in its own terminal, and leave it running:

   ```sh
   scripts/sam_local_api.sh
   ```

   Wait for `Running on http://127.0.0.1:3000`. The warning `Authorizer 'AWS_IAM' for route '/events/{eventId}/seed' is not supported for local emulation` is expected: locally, seeding is open.

3. **Rehearse once, automatically.** This resets the demo event, runs all twelve demo steps in a browser and checks the records in DynamoDB Local. It also warms every Lambda container, so the recording has no cold starts. It needs port 5173 free, so do it before step 4.

   ```sh
   scripts/demo_run.sh rehearsal
   rm docs/demo-runs/rehearsal.json
   ```

   It must end with `Run 'rehearsal' passed`. Note the numbers it found (score, guests moved, share preserved): the narration must match them.

4. **Start the page, pointed at the local API,** in a second terminal, and leave it running:

   ```sh
   cd frontend
   VITE_API_URL=http://127.0.0.1:3000 npm run dev -- --host localhost --port 5173 --strictPort
   ```

   Open **http://localhost:5173/?event=demo**. Use `localhost`, not `127.0.0.1`: sam local answers the browser's CORS preflight itself, from the template, which allows only `http://localhost:5173`.

5. **Reset the demo event** to the untouched sample (400 guests, no plan). Add `--dry-run` first to see what it would remove.

   ```sh
   backend/.venv/bin/python scripts/reset_demo.py --endpoint-url http://127.0.0.1:8000
   ```

   It must end with `Checked: the stored event is the sample, with every count as expected.` It refuses any address that is not this computer, never deletes tables, and leaves other events alone.

6. **Check the API's health:**

   ```sh
   curl -s http://127.0.0.1:3000/health
   ```

   Expect `"status": "ok"`, `"store": "dynamodb"` and `"workflow": "local"`. `"store": "memory"` means the in-memory dev server is answering instead: stop it, it is not part of this demo.

7. **Confirm the original sample, with no plan:**

   ```sh
   curl -s http://127.0.0.1:3000/events/demo | backend/.venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["counts"])'
   curl -s -o /dev/null -w 'latest plan: HTTP %{http_code}\n' http://127.0.0.1:3000/events/demo/plans/latest
   ```

   Expect 400 guests, 110 parties, 46 tables, 1 rule, 410 seat-equivalents needed and 460 seats, then `HTTP 404`.

8. **Show the items in DynamoDB Local** (read-only):

   ```sh
   backend/.venv/bin/python scripts/show_local_tables.py demo
   ```

   Now: 400 guests, 46 tables, 1 rule and no plan. After the demo: 405 guests, plan versions 1 and 2, and the runs' attempt and execution records.

9. **Reload the page** (400 guests, "No seating plan yet", an empty floor plan), then prepare the screen:
   - Browser window about 1440 × 900 at 100% zoom, one tab, no bookmarks bar, no personal profile picture or extensions on show.
   - In the sam local terminal, clear the screen (Cmd+K): its start-up lines show your computer's folder path. After the rehearsal the containers are warm, so new lines are only request logs (JSON, without guest names) and `REPORT` lines.
   - A third terminal, large font, with the `show_local_tables.py` command typed but not run.
   - Notifications off. Never show `env`, `~/.aws` or any credential, token or invitation link.

### Click by click (2:35)

The words for each part are in [DEMO_SCRIPT.md](DEMO_SCRIPT.md). The expected values are those of the three recorded runs; if the rehearsal (step 3) found others, use its values.

| Time | Do this | Point at |
|---|---|---|
| 0:00 | Page open at the top. | The header and the event in numbers. |
| 0:15 | Hover over the five tiles, then the hall map. | 400 guests, 46 tables, 20 elderly guests, 10 wheelchair users (2 seats each), 460 seat-equivalents. On the map: warm tables near the stage, draughty ones by the entrance, the accessible rings and the step-free route. |
| 0:40 | Click **Generate seating plan**. | The run steps, about 2 to 4 s. |
| 0:50 | Scroll a little. | Hard rules all OK; Guests seated 400 of 400; Hard violations 0; Elder warmth 18 of 20; Wheelchair 10 of 10; Families 110 of 110; Total soft penalty 104, "Sample benchmark 104 · this plan 104 · gap 0". |
| 0:58 | Click the **Uncles apart: OK** badge, then click it again. | Uncle Rakesh and Uncle Mahesh lit up at two different tables. |
| 1:05 | In Late RSVP, click **Use an example**. | The Sharma family: 5 guests, the 72-year-old grandmother in a wheelchair. |
| 1:12 | Click **Add late RSVP**. | "Saved as plan version 2". |
| 1:18 | The comparison appears. | 99.25% preserved; +5 new; 397 unchanged; 3 relocated; 0 protected guests moved; 0 hard violations; the 3 relocated guests and their tables. |
| 1:35 | Click **Show the affected tables on the floor plan**; click **Before RSVP**, then **After RSVP**. | T07 and T16 with the new guests, the moved guests at T17 and T35. |
| 1:45 | Switch to the sam local terminal. | The JSON log lines of the RSVP request and its workflow steps. |
| 1:55 | Switch to the third terminal and run `show_local_tables.py demo`. | `shaadi-plans`: demo v1 (score 104) and v2 (score 208, 405 guests); the attempt and execution records. |
| 2:15 | Back in the browser, Late RSVP: click **Try an impossible request**, then **Add late RSVP**. | The red message: 54 accessible seat-equivalents needed, 50 exist; "Nothing was saved: the previous plan is unchanged." Plan version 2 still on screen. |
| 2:30 | Scroll to the floor plan. | The final seating chart. |
| 2:35 | Stop recording. | |

If a step fails during recording: stop, run step 5 (reset) and the page reload again, and record from the start. A reset never touches other events.

### After recording

- `backend/.venv/bin/python scripts/show_local_tables.py demo` should show plan versions 1 and 2 only: the impossible request saved nothing.
- Stop the page (Ctrl+C in its terminal) and sam local (Ctrl+C; it removes its own containers), then `docker compose -f docker-compose.local.yml down`.

## Path B: deployed on AWS

**To complete and verify in Step 12.** Nothing below has been run yet; none of it is a passed check. The live checks are in [AWS_HANDOFF.md](AWS_HANDOFF.md), sections 3 to 5.

The planned sequence, in the same 2:35:

1. Open the deployed AWS Amplify URL. The page starts its own copy of the sample (`POST /sessions`).
2. Show the API Gateway integration: the HTTP API's routes in the console, and the page's requests going to the `execute-api` URL (the browser's network panel).
3. Generate the seating plan.
4. Show the Step Functions execution graph of that solve.
5. Show the Map state running the solver attempts in parallel.
6. Show actual Lambda execution information: the attempt function's invocations and their CloudWatch logs.
7. Show the saved plan versions in DynamoDB (`shaadi-plans`, the session's event id).
8. Submit the Sharma family's late RSVP.
9. Show the updated plan and the seating preservation.
10. Refresh the page and show that the plan and the comparison are still there.

Before recording Path B:

- [ ] The stack is deployed and every L, C and F check in `AWS_HANDOFF.md` has passed on AWS.
- [ ] The narration's numbers come from a run on AWS, not from these local runs.
- [ ] The AWS console shows no account ID, account name, email, access key or session token: hide the account menu, and crop or blur anything that shows them.
- [ ] No terminal on screen shows credentials (`aws configure export-credentials`, `env`, `~/.aws`).
