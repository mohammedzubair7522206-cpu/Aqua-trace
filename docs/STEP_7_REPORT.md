# Step 7 Report — Citizen Pages, Phone Layout, Testing & Deployment

**Date:** 2026-12-29  
**Status:** Complete & tested locally (on Python 3.14.11) — **All 7 steps built**

## What was built and why
Step 7 completes the public citizen experience, adds responsive CSS polish for `360px` phone screens, verifies privacy and calculations with automated tests, and documents safe deployment:
- **Next supply window helper (`water/services.py`):** Added `get_next_supply_window(tank)` returning plain-English status (*"On now until 08:00"*, *"Today 06:00 – 08:00"*, or *"Tomorrow 06:00 – 08:00"*).
- **Citizen area detail page (`/area/<id>/`):**
  - Displays current tank status (`Normal`/`Warning`/`Critical`/`No data`), latest % and timestamp, next supply window (`Assumed`), and shortage-plan area notice.
  - Renders the **7-day water level (%) Chart.js graph** directly from SQLite via `json_script`, labeled `Simulated`.
  - Quick links to **Report an issue (Demo)**, **Track a complaint**, and **View source reservoirs**.
  - **Privacy verified:** Never shows internal fault switches, staff usernames, or citizen complaint details/phone numbers.
- **360px mobile layout polish (`aquatrace.css`):** Added `overflow-x: hidden` safeguards and mobile font/card sizing so pages fit cleanly on narrow `360px` phones.
- **Deployment notes (`README.md`):** Documented all required environment variables, `collectstatic`, and a prominent warning that ephemeral cloud hosts wipe `db.sqlite3` unless a persistent disk or PostgreSQL is used.

## Files created and changed
- `water/services.py` — added `get_next_supply_window()`.
- `water/views.py` — updated `area_detail()` with `next_supply` and 7-day level chart series.
- `water/templates/water/area_detail.html` — added 7-day Chart.js graph, next supply window, and area notice.
- `water/static/water/css/aquatrace.css` — added `360px` mobile-first polish.
- `water/tests.py` — added `Step7CitizenAndPolishTests` (2 new tests; 33 total).
- `README.md` — full setup, commands, staff accounts, and deployment notes with SQLite warning.
- `docs/STEP_7_REPORT.md` & `docs/PROGRESS.md` — final report and completed progress table.

## Database changes
No schema migration was required.

## Exact commands to run it
Open PowerShell in `c:\Users\DELL\Desktop\AquaTraceProject\aquatrace_django`:

```powershell
# Activate virtual environment
.\venv\Scripts\activate

# Run full test suite (all 7 steps)
python manage.py test water -v 2

# Start the web server
python manage.py runserver
```

## How to check it in the browser (including 360px phone check)
1. Open `http://127.0.0.1:8000/` and click any tank (e.g. **HUDA Miyapur**) to open `/area/<id>/`.
2. Confirm you see:
   - The independence warning banner and helpline **`155313`**.
   - **Current tank status**, **Next supply window (Assumed)**, and **Area notice** (shortage plan vs comparison zone).
   - The **7-day water level (%)** Chart.js graph labeled `Simulated`.
   - Zero internal fault switch info, staff usernames, or citizen phone numbers.
3. Press **`F12`** in Chrome/Edge → click the **Toggle device toolbar** icon (phone/tablet icon) → set width to **`360`** px → verify `/`, `/area/<id>/`, `/report/`, `/track/`, `/sources/`, `/login/`, `/officer/`, `/control/`, and `/jobs/` fit cleanly with no awkward sideways scrolling.

## Automated test results (Python 3.14.11)
Command run: `.\venv\Scripts\python.exe manage.py test water -v 2`
- `manage.py check`: **0 issues**
- Result: **33 / 33 tests passed (`OK`) in 16.638s**.

## What is intentionally left for later (per specification)
Per page 12 (*"Not in this version"*), these were **not** added without owner approval:
- Physical sensors, automatic valve control, SMS or email alerts, photo uploads, PDF reports, maps, machine learning, and other languages.
- Real HMWSSB source reservoir data will appear automatically on `/sources/` once you download `reservoirs_daily.csv` and run `python manage.py import_sources <file>`.

## Key ideas to explain to your coach
- **Complete 7-step lifecycle:** Database foundation → idempotent simulator → officer dashboards & graphs → deduplicated alert rules → full complaint/job workflow → explainable predictions & city graphs → public citizen pages, privacy checks, and deployment readiness.
- **SQLite hosting caveat:** SQLite is ideal for local development and demos, but cloud hosts that reset local disks require a persistent volume or PostgreSQL before real-world use.
- **Every number is real or honestly labeled:** Zero hardcoded chart values, zero fake reservoir numbers (`No data` when CSV is absent), and explicit `Simulated` / `Assumed` / `Demo` / `To be verified` labels throughout.
