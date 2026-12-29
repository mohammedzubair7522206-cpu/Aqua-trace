# Step 3 Report — Officer Views, Graphs & Source Reservoir Import

**Date:** 2026-12-29  
**Status:** Complete & tested locally (on Python 3.14.11)

## What was built and why
Step 3 turns the 34,330 simulated readings from Step 2 into real database-driven dashboards, Chart.js graphs, and a reusable importer for Hyderabad's six source reservoirs:
- **Shared calculations in `water/services.py`:**
  - `calculate_source_percent_full(storage_tmc, capacity_tmc)` — computes `storage ÷ capacity × 100` (never from water height in feet/metres).
  - `calculate_source_days_of_water(storage_tmc, drawl_mld)` — rough estimate using `storage_tmc × 28,316.8 ÷ drawl_mld`.
  - `get_tank_summary(tank)` — fetches the latest SQLite reading, status badge, open alerts count, and open complaints count.
  - `get_tank_chart_series(tank, hours)` — pulls the last `24h` or `7d` readings from SQLite for Chart.js graphs.
- **Officer Zone Dashboard (`/officer/`):**
  - Displays live status count cards (`Normal`, `Warning`, `Critical`, `No data`).
  - Displays a **Chart.js** bar chart (*Status count by tank*).
  - Shows tank cards with latest level %, stored volume in litres, progress bar, inflow/outflow per 15 min, timestamp, `Simulated` badge, and `To be verified` badge.
  - Lists active alerts and open complaints for the officer's assigned zone (or all zones for Admin).
  - Strictly enforces zone isolation on the server.
- **Tank Detail Page (`/tanks/<id>/`):**
  - Shows status, level %, stored volume (L), demo fault switch, latest inflow/outflow (15 min), assumed people served, and latest reading timestamp.
  - Adds a **Last 24h / Last 7 days** range toggle.
  - Renders two **Chart.js** graphs directly from SQLite via Django's safe `json_script`:
    1. *Tank level (%)*
    2. *Inflow vs Outflow (litres per 15 min)*
- **Source Reservoir Importer (`python manage.py import_sources <file>`):**
  - Inspects and prints the CSV column names and latest matching date before finishing.
  - Keeps **only the six sources**: `Osman Sagar`, `Himayat Sagar`, `Singur`, `Manjeera`, `Akkampally`, and `Yellampally`.
  - Uses `update_or_create(reservoir, date)` so running it twice never creates duplicate rows.
- **Source Reservoirs Page (`/sources/`):**
  - Shows **`No data`** until a real CSV is imported — never invented figures.
  - Once imported, displays cards for the six reservoirs with percent full (storage ÷ capacity) and rough days of water estimate, plus a history table.

## Files created and changed
- `water/services.py` — added `calculate_source_percent_full`, `calculate_source_days_of_water`, `get_tank_summary`, and `get_tank_chart_series`.
- `water/management/commands/import_sources.py` — new CSV importer for the 6 HMWSSB source reservoirs.
- `water/views.py` — updated `sources_view`, `officer_dashboard`, and `tank_detail`.
- `water/templates/water/base.html` — added `{% block extra_scripts %}` so Chart.js loads only on pages with graphs.
- `water/templates/water/officer.html` — status count cards, Chart.js bar chart, alert/complaint panels, and detailed tank cards.
- `water/templates/water/tank_detail.html` — detailed metrics, `24h` / `7d` toggle, and two Chart.js graphs.
- `water/templates/water/sources.html` — 6-reservoir cards and table with clear `No data` empty state.
- `water/tests.py` — added `Step3OfficerAndSourcesTests` (4 new tests; 16 total).
- `docs/STEP_3_REPORT.md` — this report.
- `docs/PROGRESS.md` & `README.md` — updated progress and setup commands.

## Database changes
No schema migration was required. All tables (`TankReading`, `SourceReading`, `Alert`, `Complaint`) were already created in Step 1.

## Exact commands to run it
Open PowerShell in `c:\Users\DELL\Desktop\AquaTraceProject\aquatrace_django`:

```powershell
# Activate virtual environment
.\venv\Scripts\activate

# Run all automated tests
python manage.py test water -v 2

# Optional: import real HMWSSB source reservoir data once you have the CSV
python manage.py import_sources path\to\reservoirs_daily.csv

# Start the web server
python manage.py runserver
```

## How to check it in the browser
1. Open `http://127.0.0.1:8000/sources/` — confirm it displays **`No data`** (until a real CSV is provided).
2. Click **Staff sign in** (`/login/`) and sign in as **`officer_serilingampally`** (password in your local `.env`).
3. Confirm `/officer/` shows:
   - Status count cards (`Normal`, `Warning`, `Critical`, `No data`) and the **Chart.js** bar chart.
   - Only **3 tanks** (*HUDA Miyapur*, *Vigyan Vidyalaya (Ayyappa Society)*, *Gopanpally*), each showing latest level %, litres, inflow, outflow, and the `Simulated` badge.
4. Click **Open tank detail & graphs** on any tank:
   - Confirm the two **Chart.js** graphs (*Tank level (%)* and *Inflow vs Outflow*) render.
   - Click **Last 7 days** and confirm both graphs update from SQLite.
5. Sign out and sign in as **`admin`** — confirm `/officer/` shows all **10 tanks** across all 3 zones.

## Automated test results (Python 3.14.11)
Command run: `.\venv\Scripts\python.exe manage.py test water -v 2`
- `manage.py check`: **0 issues**
- Result: **16 / 16 tests passed (`OK`) in 7.637s** (all 9 Step 1 + 3 Step 2 + 4 Step 3 tests).
- Verified:
  - Officer dashboard displays exact DB `level_percent` values and hides other zones' tanks.
  - Tank detail embedded `tank-chart-series` JSON matches the latest stored reading in SQLite.
  - `import_sources` keeps only the 6 reservoirs, ignores unknown names, updates without duplicates on re-run, and `/sources/` displays calculated percent full and rough days of water.

## Problems met, how they were fixed, and what is still missing
- **Django template dictionary key with space:** Initially wrote `status_counts.No data` in `officer.html`, which Django templates cannot parse. Switched the context dict keys to lowercase (`normal`, `warning`, `critical`, `no_data`) and verified in tests.
- **HMWSSB CSV file not supplied yet:** `/sources/` intentionally shows **`No data`**. Whenever you download `reservoirs_daily.csv` from the HMWSSB open data mirror, place it anywhere locally and run `python manage.py import_sources <file>`.
- **Still missing (Steps 4–7):** Automatic alerts & wastage rules + Admin fault switch controls (Step 4), full complaint & technician job workflow (Step 5), forecasts & Admin overview graphs (Step 6), and citizen 7-day charts + phone layout verification (Step 7).

## Key ideas to explain to your coach
- **Safe server-to-chart data flow:** Views query SQLite and serialize arrays safely using Django's `json_script` filter. Chart.js reads that JSON in the browser — zero hardcoded numbers in templates.
- **Why percent full uses storage, not height:** Reservoir basins are shaped like bowls, not straight cylinders. Height percentage misleads about how much water is actually left.
- **Single source of truth:** Every dashboard card and graph calls `water/services.py` helpers, so values match across the entire app.

## Proposed plan for Step 4 (Alerts & Wastage Rules)
When you say **"good to go"**:
1. Add alert evaluation functions to `water/services.py`:
   - `low_water` (Warning ≤50%, Critical ≤20%)
   - `overflow` (>95% and inflow > outflow)
   - `leak` (over 24h: `inflow − outflow − volume change > 5% of inflow`; skip if inflow is 0 or tank was full)
   - `off_hours` (one reading outside supply windows with outflow > 1% of daily demand)
   - `overuse` (last 24h outflow > 120% of daily demand)
2. Keep **only one unresolved alert per tank and type** (no alert spam).
3. Add an `evaluate_alerts` command (and hook it into `simulate --continuous`) plus Admin fault-switch controls (`overflow`, `leak`, `off_hours`, `no_supply`, `none`) with `ActivityLog` entries.
4. Add tests proving each fault raises its alert **once**, and normal baseline data raises **none**.
