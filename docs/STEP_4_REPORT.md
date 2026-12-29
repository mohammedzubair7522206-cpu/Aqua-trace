# Step 4 Report — Alerts, Wastage Rules & Fault Switches

**Date:** 2026-12-29  
**Status:** Complete & tested locally (on Python 3.14.11)

## What was built and why
Step 4 implements all five automatic alert/wastage rules and gives the Admin live fault-switch controls to test them without editing the database by hand:
- **Five alert rules in `water/services.py` (`evaluate_alerts_for_tank` & `evaluate_alerts_for_all_tanks`):**
  1. **Low water (`low_water`):** Warning at `<= 50%`, Critical at `<= 20%`. Suggested action: *"Arrange more supply"*.
  2. **Overflow risk (`overflow`):** Level `> 95%` and `inflow > outflow`. Suggested action: *"Close inlet valve"*.
  3. **Possible tank leak (`leak`):** Over 24 hours, `(inflow − outflow − volume_change) > 5% of inflow`. Skipped when inflow is `0` or when the tank was full (`>= 99.9%`). Suggested action: *"Inspect tank and meters"*.
  4. **Off-hours flow (`off_hours`):** Latest reading outside supply windows with `outflow > 1% of daily demand`. Suggested action: *"Check outlet valve and line"*.
  5. **Overuse (`overuse`):** Total outflow in the last 24 hours `> 120% of daily demand`. Suggested action: *"Inspect the area"*.
- **No duplicate alerts (`_upsert_unresolved_alert`):** Keeps **only one unresolved alert (`open` or `assigned`) per tank and type**. If a `low_water` warning drops into critical territory, the existing alert escalates to `critical` instead of creating a duplicate.
- **Management command `python manage.py evaluate_alerts`:** Runs all five rules across every active tank and prints how many new alerts were created.
- **Simulator integration:** `simulate --continuous` now automatically runs `evaluate_alerts_for_all_tanks()` after every tick.
- **Admin fault-switch & alert controls on `/control/`:**
  - Dropdown + **Save** button on each tank row (`none`, `overflow`, `leak`, `off_hours`, `no_supply`).
  - Server-side `@role_required("admin")` and CSRF protection on both POST endpoints (`/control/fault/<id>/` and `/control/evaluate-alerts/`).
  - Every fault-switch change writes an entry to `ActivityLog`.
  - **Run alert check** button + **Recent alerts** table directly on `/control/`.

## Files created and changed
- `water/services.py` — added `_upsert_unresolved_alert`, `evaluate_alerts_for_tank`, and `evaluate_alerts_for_all_tanks`.
- `water/management/commands/evaluate_alerts.py` — new alert evaluator command.
- `water/management/commands/simulate.py` — hooked `evaluate_alerts_for_all_tanks()` into continuous mode.
- `water/urls.py` — added `control/fault/<int:tank_id>/` and `control/evaluate-alerts/`.
- `water/views.py` — added `set_tank_fault`, `run_alert_check`, and `recent_alerts` context in `admin_control`.
- `water/templates/water/base.html` — added Django flash messages banner.
- `water/templates/water/control.html` — added fault-switch forms, **Run alert check** button, and **Recent alerts** table.
- `water/tests.py` — added `Step4AlertsAndFaultsTests` (6 new tests; 22 total).
- `docs/STEP_4_REPORT.md` — this report.
- `docs/PROGRESS.md` & `README.md` — updated progress and commands.

## Database changes
No schema migration was required (`Alert`, `Tank.active_fault`, and `ActivityLog` already existed from Step 1).

## Exact commands to run it
Open PowerShell in `c:\Users\DELL\Desktop\AquaTraceProject\aquatrace_django`:

```powershell
# Activate virtual environment
.\venv\Scripts\activate

# Run alert/wastage evaluation on all active tanks
python manage.py evaluate_alerts

# Run all automated tests
python manage.py test water -v 2

# Start the web server
python manage.py runserver
```

## How to check it in the browser
1. Start the server with `python manage.py runserver` and sign in as **`admin`** at `/login/`.
2. On `/control/`, click **Run alert check** — confirm it says **`0 new alert(s) created`** (normal baseline data raises none).
3. Change any tank's **Demo fault switch** dropdown (e.g., `Leak (10% inflow lost)` or `Overflow (inflow 3x normal)`) and click **Save** — confirm the green banner appears and the change is logged at `/admin/water/activitylog/`.
4. Set the fault back to **`None (normal operation)`** and click **Save** when finished testing.
5. Sign in as **`officer_serilingampally`** and try posting to `/control/fault/1/` — confirm it is refused with **HTTP 403 Access denied**.

## Verification & test results (Python 3.14.11)
- `manage.py check`: **0 issues**
- `manage.py evaluate_alerts` on live 35-day simulated DB: **`0 new alert(s) created. Total open/assigned alerts: 0.`**
- `manage.py test water -v 2`: **22 / 22 tests passed (`OK`) in 44.440s** (all 9 Step 1 + 3 Step 2 + 4 Step 3 + 6 Step 4 tests).

## Problems met, how they were fixed, and what is still missing
- **Matching volume change to inflows/outflows in the 24h leak window:** When calculating `volume_change = latest - first`, if a reading *before* the window exists we use `prev_before` so the first reading's flows match the volume delta cleanly; otherwise we sum flows from `recent_24h[1:]`.
- **Still missing (Steps 5–7):** Full complaint submission/tracking & technician job workflow (Step 5), forecasts & Admin overview Chart.js graphs (Step 6), and full citizen 7-day charts + 360px mobile layout testing + deployment notes (Step 7).

## Key ideas to explain to your coach
- **Alert deduplication prevents alarm fatigue:** Running `evaluate_alerts` repeatedly keeps at most one unresolved alert per tank and type, updating severity (e.g. Warning → Critical) instead of spamming hundreds of rows.
- **Audit trail for Admin actions:** Every fault switch change writes to `ActivityLog` with who changed it, old value, new value, and timestamp.
- **Mass-balance leak check skips edge cases:** A full tank or a tank with zero inflow cannot produce a meaningful leak percentage, so the rule safely skips them.

## Proposed plan for Step 5 (Complaints & Jobs Workflow)
When you say **"good to go"**:
1. Build citizen `/report/` (submits demo complaint, generates `AQ-000001` code, computes `24h` / `48h` due time) and `/track/` (lookup by complaint ID + phone number, never exposing internal notes or staff details).
2. Add officer actions on `/officer/`: verify complaint, reject New complaint with reason, assign a job to a technician in the same zone (from an alert or complaint), verify fix, and close after 48h without citizen reply.
3. Build technician `/jobs/` workflow (`Assigned` → `In progress` → `Done`) with result notes; automatically switch off `tank.active_fault` when completing a job linked to an alert.
4. Add citizen confirmation (`Closed`) or reopen (`Reopened`, ready to reassign) on `/track/`.
5. Add automated end-to-end tests proving one complaint goes from report → `Closed` and another is `Reopened`.
