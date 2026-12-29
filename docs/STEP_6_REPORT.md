# Step 6 Report — Predictions & Admin Overview

**Date:** 2026-12-29  
**Status:** Complete & tested locally (on Python 3.14.11)

## What was built and why
Step 6 adds explainable, database-backed predictions on every tank detail page and upgrades the Admin city overview with overdue work tracking and three Chart.js graphs:
- **Prediction helpers in `water/services.py` (no ML black box yet — simple, auditable formulas):**
  1. **Hours to empty (`calculate_hours_to_empty`):** `stored volume ÷ average net outflow per hour over the last hour`. Displays `"Not emptying"` if net outflow is `0` or less.
  2. **Next day's demand (`calculate_weekday_forecast`):** Average daily outflow on that same weekday over the previous 4 weeks.
  3. **Forecast error (`calculate_forecast_error_pct`):** Average percentage difference `|actual − forecast| ÷ actual × 100` over the last 7 days.
  4. **Shortage risk (`calculate_shortage_risk`):** Uses `next window demand = predicted daily demand ÷ 2`:
     - **Critical:** level `<= 20%` and stored water `< next window demand`
     - **High:** stored water `< next window demand`
     - **Moderate:** level `<= 50%`
     - **Low:** otherwise
- **Tank detail page (`/tanks/<id>/`):** Displays all four predictions alongside their exact method and forecast error, clearly labeled **`Simulated — demonstrates the method, not real demand`**.
- **Admin city overview (`/control/`):**
  - Added **Overdue work** count card and alert section listing complaints and technician jobs past their `due` timestamp.
  - Added three **Chart.js** graphs computed directly from SQLite via `get_admin_city_charts()`:
    1. *Supply vs consumption (7 days, ML)*
    2. *Losses by zone (last 24h, L)*
    3. *Complaint trend (7 days, Demo)*

## Files created and changed
- `water/services.py` — added `calculate_hours_to_empty`, `_daily_outflows_by_date`, `calculate_weekday_forecast`, `calculate_forecast_error_pct`, `calculate_shortage_risk`, `get_tank_predictions`, and `get_admin_city_charts`.
- `water/views.py` — updated `admin_control` and `tank_detail`.
- `water/templates/water/tank_detail.html` — added Predictions & shortage risk card.
- `water/templates/water/control.html` — added Overdue work panel and 3 Chart.js graphs.
- `water/tests.py` — added `Step6PredictionsAndAdminTests` (5 new tests; 31 total).
- `docs/STEP_6_REPORT.md`, `docs/PROGRESS.md`, `README.md` — updated documentation.

## Database changes
No schema migration was required. All forecasts and graphs query existing `TankReading`, `Complaint`, `Job`, and `Zone` tables.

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
1. Sign in as **`admin`** at `http://127.0.0.1:8000/login/`.
2. On `/control/`, verify:
   - The **Overdue work** count card appears (and lists any overdue complaints/jobs if present).
   - All three **Chart.js** graphs render: *Supply vs consumption*, *Losses by zone*, and *Complaint trend*.
3. Click any tank link (e.g., **HUDA Miyapur**) to open `/tanks/<id>/` and confirm the **Predictions & shortage risk** card displays:
   - Badge: `Simulated — demonstrates the method, not real demand`
   - *Hours to empty*, *Next day demand*, *Forecast error (7-day avg)*, and *Shortage risk* with each method noted.

## Automated test results (Python 3.14.11)
Command run: `.\venv\Scripts\python.exe manage.py test water -v 2`
- `manage.py check`: **0 issues**
- Result: **31 / 31 tests passed (`OK`) in 13.037s**.
- Hand-calculation tests verified:
  - Hours to empty = `5.0 hours` for `50,000 L` at `10,000 L/hr` net outflow, and `"Not emptying"` when inflow `>=` outflow.
  - 4-week same-weekday forecast = `2500.0 L` for `[1000, 2000, 3000, 4000]`.
  - 7-day average forecast error = `125.0%` (`(50.0% + 200.0%) / 2`).
  - All 4 shortage risk tiers (`Critical`, `High`, `Moderate`, `Low`).

## Problems met, how they were fixed, and what is still missing
- **Hand-calculation test initially expected `50.0%` instead of `125.0%`:** Because `7 days ago` also falls inside the `range(1, 8)` 7-day error window and had prior 2/3/4-week history, its error (`200.0%`) correctly averaged with yesterday's (`50.0%`) to give `125.0%`. Updated the test comment and assertion after verifying the math.
- **Still missing (Step 7 — final step):** Citizen 7-day level Chart.js graph on `/area/<id>/`, phone layout check at `360px` width, final README polish, and deployment notes warning about hosts that erase SQLite files.

## Key ideas to explain to your coach
- **Start with simple, explainable baselines before ML:** Showing the formula (4-week same-weekday average) and its actual error percentage lets anyone audit the prediction. ML should only replace it later if it beats that error.
- **Label simulated forecasts honestly:** Forecasts on simulated readings prove the math and pipeline work, not real Hyderabad water demand.

## Proposed plan for Step 7 (Citizen Pages, Testing & Deployment)
When you say **"good to go"**:
1. Enhance citizen `/area/<id>/` with the **7-day level Chart.js graph** and clear status/supply-window notices (never exposing internal data).
2. Add responsive CSS polish so every page works cleanly at **360px** phone width (no horizontal overflow).
3. Add Step 7 tests verifying `/area/<id>/` 7-day chart JSON matches SQLite and public pages stay privacy-safe.
4. Update `README.md` with clear deployment notes, environment variable checklist, and a warning about hosts whose temporary disks reset SQLite (`db.sqlite3`).
5. Run the complete test suite, write `docs/STEP_7_REPORT.md`, update `docs/PROGRESS.md`, commit, tag `step-7`, and push.
