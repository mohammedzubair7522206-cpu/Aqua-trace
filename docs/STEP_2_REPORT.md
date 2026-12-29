# Step 2 Report — Readings & Simulator

**Date:** 2026-12-29  
**Status:** Complete & tested locally (on Python 3.14.11)

## What was built and why
Step 2 adds the 15-minute tank simulator and generates **35 days of realistic historical readings** for all 10 tanks so later steps (dashboards, graphs, alerts, and forecasts) have real database records to calculate from:
- **Shared simulation math in `water/services.py`:** Added `floor_to_15_minutes()`, `is_in_supply_window()`, and `compute_next_reading()` so the exact same rules are used by the command, tests, and any future callers.
- **Management command `python manage.py simulate`:**
  - **Catch-up mode (default):** `python manage.py simulate --days 35` fills every missing 15-minute slot over the past 35 days up to the current 15-minute mark.
  - **Continuous mode:** `python manage.py simulate --continuous --interval 900` adds one reading per tank every 15 minutes until stopped with `Ctrl+C`. It re-reads `Tank.active_fault` on every tick so Admin fault-switch changes apply immediately.
  - **Idempotent:** Existing `(tank, time)` slots are skipped and `bulk_create(..., ignore_conflicts=True)` prevents duplicates. Running `simulate` twice creates **0** new readings.
- **Exact specification formulas implemented:**
  - `daily_demand = people_served * 135` (from `Setting.litres_per_person`).
  - Starts each tank at **75%** at midnight during clean historical generation (keeps normal baseline data cleanly between `20%` and `95%` without multi-week random drift).
  - `inflow = daily_demand / 96` per 15-minute reading.
  - Outflow **only inside supply windows** (`06:00–08:00` and `17:00–19:00` daily): `(daily_demand / 16) * random(0.95..1.05)`.
  - `new_volume = old_volume + inflow - outflow`, clamped between `0` and `capacity_litres`.
- **4 Admin Demo Fault Switches supported** (enabled via `--apply-faults` or `--continuous`):
  - `overflow`: inflow is `3×` normal.
  - `leak`: `10%` of each inflow is lost from storage without being recorded as outflow.
  - `off_hours`: outflow of `2%` of daily demand per reading outside supply windows.
  - `no_supply`: inflow is `0`.

## Files created and changed
- `water/services.py` — added `floor_to_15_minutes`, `is_in_supply_window`, and `compute_next_reading`.
- `water/management/commands/simulate.py` — new simulator management command (catch-up + continuous + idempotent).
- `water/tests.py` — added `Step2SimulatorTests` (3 new tests; 12 total).
- `docs/STEP_2_REPORT.md` — this report.
- `docs/PROGRESS.md` — marked Step 1 verified on GitHub (`38c110a`, tag `step-1`) and Step 2 complete.
- `README.md` — added `python manage.py simulate` instructions.

## Database changes
No schema migration was required (the `TankReading` table with `unique_together = [("tank", "time")]` was already created in Step 1).
Populated SQLite (`db.sqlite3`) with **34,330 simulated readings** (**3,433 per tank** across all 10 tanks).

## Exact commands to run it
Open PowerShell in `c:\Users\DELL\Desktop\AquaTraceProject\aquatrace_django`:

```powershell
# Activate virtual environment
.\venv\Scripts\activate

# Generate or catch up 35 days of readings (safe to run twice)
python manage.py simulate --days 35

# Optional: run continuously (Ctrl+C to stop)
python manage.py simulate --continuous --interval 900

# Run all automated tests
python manage.py test water -v 2

# Start the web server
python manage.py runserver
```

## Verification & test results (Python 3.14.11)
1. **Idempotency check on live SQLite DB:**
   - Run 1: `Simulation catch-up complete (35 day(s)): created 34330 new reading(s). Total readings in database: 34330.`
   - Run 2: `Simulation catch-up complete (35 day(s)): created 0 new reading(s). Total readings in database: 34330.`
2. **Range check across all 10 tanks (must stay between 20% and 95%):**
   - `Alwal Reservoir I`: 3,433 readings, min `61.62%`, max `90.0%`
   - `Alwal Reservoir II`: 3,433 readings, min `61.62%`, max `90.02%`
   - `Kowkoor`: 3,433 readings, min `61.36%`, max `90.02%`
   - `Yapral`: 3,433 readings, min `61.57%`, max `90.07%`
   - `Chintal`: 3,433 readings, min `61.79%`, max `90.02%`
   - `Shapoornagar`: 3,433 readings, min `61.8%`, max `90.02%`
   - `Suraram`: 3,433 readings, min `61.42%`, max `89.99%`
   - `Gopanpally`: 3,433 readings, min `61.55%`, max `89.98%`
   - `HUDA Miyapur`: 3,433 readings, min `61.71%`, max `90.02%`
   - `Vigyan Vidyalaya (Ayyappa Society)`: 3,433 readings, min `61.93%`, max `90.02%`
3. **Automated tests:** `manage.py test water -v 2` → **12 / 12 tests passed (`OK`) in 4.230s**.

## How to check it in the browser
1. Start the server: `python manage.py runserver` and open `http://127.0.0.1:8000/`.
2. Open any tank (e.g. **HUDA Miyapur**) — **Latest status** now reads `Normal` with a real percentage and **`Simulated`** label from SQLite.
3. Log in as **`admin`** (`/login/`) → `/control/` shows **`34330`** under **Tank readings**.
4. Open `/admin/water/tankreading/` to browse the stored 15-minute readings and confirm they survive stopping and restarting the server.

## Problems met, how they were fixed, and what is still missing
- **PowerShell quote escaping during one-liner check:** The first inline Python print command failed on escaped quotes; re-ran with a clean dict print and verified all 10 tank ranges.
- **Midnight reset for baseline history:** Resetting to `75%` at midnight during normal catch-up avoids multi-week random drift from ±5% outflow noise pushing normal history out of the `20%–95%` window. Fault mode (`--apply-faults` / `--continuous`) carries volume forward continuously so leaks, overflows, and outages develop naturally.
- **Still missing (Steps 3–7):** Chart.js graphs and source reservoir CSV import (Step 3), automatic alert evaluation (Step 4), complaints & technician job workflow (Step 5), forecasts & Admin overview graphs (Step 6), and full citizen 7-day charts + phone layout polish (Step 7).

## Key ideas to explain to your coach
- **Database uniqueness prevents duplicates:** `TankReading` enforces `unique_together = ("tank", "time")`, and `simulate` skips existing timestamps so re-running never doubles data.
- **Why simulated data is labeled `Simulated`:** The readings demonstrate the pipeline and calculations, not real physical sensors.
- **How leaks stay detectable:** In `leak` mode, 10% of inflow is silently removed from storage while the recorded `inflow_litres` stays normal—so the mass balance (`inflow − outflow − volume change`) will flag it in Step 4.

## Proposed plan for Step 3 (Officer views & Source reservoirs)
When you say **"good to go"**:
1. Enhance `/officer/` with tank status cards (Normal/Warning/Critical badges), latest level, litres, inflow/outflow, and a Chart.js status-count-by-tank chart.
2. Enhance `/tanks/<id>/` with Chart.js graphs for level over time and inflow vs outflow (all values queried directly from SQLite).
3. Build `python manage.py import_sources <file>` to inspect and import the 6 HMWSSB source reservoirs (`Osman Sagar`, `Himayat Sagar`, `Singur`, `Manjeera`, `Akkampally`, `Yellampally`) from CSV, displaying percent full from **storage ÷ capacity** (never height) and rough days of water.
4. Keep `/sources/` showing **`No data`** if no CSV is supplied yet.
5. Add automated tests proving displayed dashboard values match the database.
