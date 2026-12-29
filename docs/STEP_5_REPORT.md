# Step 5 Report — Complaints & Jobs Workflow

**Date:** 2026-12-29  
**Status:** Complete & tested locally (on Python 3.14.11)

## What was built and why
Step 5 completes the full problem-handling loop so every alert and citizen complaint is checked, assigned, fixed, verified, and confirmed before closing:
- **Shared SLA & ID helpers in `water/services.py`:**
  - `get_complaint_priority_and_due()` — sets `24h` (high priority) for `No water`, `Leakage`, `Tank overflow`, and `Water quality`, and `48h` (normal priority) for the rest.
  - `generate_complaint_code()` — generates sequential codes (`AQ-000001`, `AQ-000002`, ...).
  - `normalize_phone()` — strips spaces/dashes so citizens can always match their phone number reliably.
- **Citizen pages (no login required, labeled `Demo`, showing HMWSSB warning & `155313`):**
  - `/report/` — submits a complaint with category, tank area, name, phone, address, and description. Shows the generated `AQ-000001` ID and target time.
  - `/track/` — requires **both** Complaint ID and phone number. Never displays staff usernames or internal notes.
  - `/track/confirm/` — once a fix is verified (`Fix verified`), the citizen can **Confirm & close** (`Closed`) or **Issue not fixed — reopen** (`Reopened`).
- **Officer workflow on `/officer/`:**
  - Alerts: **Assign** an open alert to a technician in the same zone, or **Dismiss** with a required reason.
  - Complaints: **Verify** (`New` → `Verified`), **Reject** a `New` complaint with a reason, **Assign job** to a same-zone technician (`Verified` / `Reopened` → `Assigned`), **Verify fix** (`Fixed` → `Fix verified`), and **Close (48h no reply)** after 48 hours without citizen reply.
  - Every action enforces zone isolation on the server, uses CSRF protection, and writes to `ActivityLog`.
- **Field Technician workflow on `/jobs/` (phone-first):**
  - Lists **only** the signed-in technician's jobs.
  - Allows moving `Assigned` → `In progress` → `Done` with a required result note.
  - Completing a complaint job marks the complaint `Fixed` and copies the result note to `resolution_note`.
  - Completing an alert job marks the alert `Resolved` **and automatically switches off `tank.active_fault` (`none`)**.
  - Trying to update another technician's job returns **HTTP 403 Access denied**.

## Files created and changed
- `water/services.py` — added `URGENT_COMPLAINT_CATEGORIES`, `get_complaint_priority_and_due`, `generate_complaint_code`, and `normalize_phone`.
- `water/urls.py` — added routes for `/track/confirm/`, officer complaint/alert actions, and `/jobs/<id>/update/`.
- `water/views.py` — implemented `report_complaint`, `track_complaint`, `track_confirm`, `officer_complaint_action`, `officer_assign_complaint`, `officer_assign_alert`, `officer_dismiss_alert`, and `technician_update_job`.
- `water/templates/water/report.html` — real citizen complaint form and tracking code confirmation.
- `water/templates/water/track.html` — complaint lookup, progress view, and Confirm/Reopen buttons.
- `water/templates/water/officer.html` — inline workflow controls for alerts and complaints.
- `water/templates/water/jobs.html` — phone-first technician job cards with Start / Mark Done forms.
- `water/tests.py` — added `Step5ComplaintsAndJobsTests` (4 new tests; 26 total).
- `docs/STEP_5_REPORT.md`, `docs/PROGRESS.md`, `README.md` — updated documentation.

## Database changes
No schema migration was required (`Complaint`, `Job`, `Alert`, and `ActivityLog` already existed from Step 1).

## Exact commands to run it
Open PowerShell in `c:\Users\DELL\Desktop\AquaTraceProject\aquatrace_django`:

```powershell
# Activate virtual environment
.\venv\Scripts\activate

# Run all automated tests
python manage.py test water -v 2

# Start the web server
python manage.py runserver
```

## How to check it in the browser
1. **Citizen submits:** Open `http://127.0.0.1:8000/report/`, submit a demo complaint, and note the code (e.g. `AQ-000001`) and phone number.
2. **Officer verifies & assigns:** Sign in as `officer_serilingampally` (match the tank's zone). On `/officer/`, click **Verify**, then choose `tech_serilingampally` and click **Assign job**.
3. **Technician fixes:** Sign out, sign in as `tech_serilingampally`, open `/jobs/`, click **Start job**, enter a result note, and click **Mark Done**.
4. **Officer verifies fix:** Sign in as `officer_serilingampally` and click **Verify fix**.
5. **Citizen confirms or reopens:** Open `/track/`, enter the complaint ID + phone number, and click **Confirm & close** (or **Issue not fixed — reopen**).

## Automated test results (Python 3.14.11)
Command run: `.\venv\Scripts\python.exe manage.py test water -v 2`
- `manage.py check`: **0 issues**
- Result: **26 / 26 tests passed (`OK`) in 10.703s**.
- End-to-end tests confirmed:
  - Complaint goes from `/report/` → `Verified` → `Assigned` → `In progress` → `Fixed` → `Fix verified` → **`Closed`**.
  - Second complaint goes from `Fix verified` → **`Reopened`** → reassigned.
  - Officer can reject a `New` complaint with a reason.
  - Completing an alert job clears `tank.active_fault` (`leak` → `none`) and blocks other technicians with HTTP `403`.
  - `/track/` refuses wrong phone numbers and never exposes staff usernames.

## Key ideas to explain to your coach
- **Why every status transition is checked on the server:** Even if someone sends a fake POST request, a complaint cannot jump from `New` straight to `Closed` or be modified by an officer from another zone.
- **Phone + ID privacy on `/track/`:** Citizens don't need accounts, so requiring both the random-looking sequence ID and matching phone prevents strangers from browsing other residents' reports.
- **Closing the loop automatically:** When a field technician finishes an alert job, AquaTrace records the note, resolves the alert, and clears the demo fault switch in one consistent step.

## Proposed plan for Step 6 (Predictions & Admin Overview)
When you say **"good to go"**:
1. Add forecasting helpers in `water/services.py`:
   - Hours until a tank is empty (`volume ÷ avg net outflow per hour over last hour`; `"Not emptying"` if `<= 0`).
   - Next day's demand (average daily outflow on that weekday over the previous 4 weeks).
   - Forecast error (average percentage difference between forecast and actual over the last 7 days).
   - Shortage risk (`next window demand = predicted daily demand ÷ 2`; Critical/High/Moderate/Low per spec).
2. Show predictions and their method + error on `/tanks/<id>/` (clearly labeled **Simulated — demonstrates the method, not real demand**).
3. Upgrade `/control/` (Admin City Overview) with overdue work list and Chart.js graphs: *Supply vs consumption*, *Losses by zone*, and *Complaint trend*.
4. Add unit tests verifying every prediction matches a hand calculation.
