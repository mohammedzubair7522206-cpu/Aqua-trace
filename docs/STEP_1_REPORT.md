# Step 1 Report — Foundation (Tables, Four Roles, Login)

**Date:** 2026-12-29  
**Status:** Complete (tested on Python 3.14.11 and prepared for GitHub tag `step-1`)  
**Repository:** https://github.com/mohammedzubair7522206-cpu/Aqua-trace.git

## What was built and why
Step 1 builds the safe foundation for all seven steps of AquaTrace Hyderabad inside a new folder called `aquatrace_django/`:
- **All 11 database models** planned for the entire project (`Zone`, `Tank`, `Profile`, `SupplyWindow`, `TankReading`, `SourceReading`, `Alert`, `Complaint`, `Job`, `Setting`, `ActivityLog`), so later steps will not need risky database rewrites.
- **Single rules module (`water/services.py`)** holding shared calculations (tank level percent, Normal/Warning/Critical status, assumed people served, dashboard routing, and activity logging).
- **Server-side role & zone permissions (`water/permissions.py`)** so every protected page checks who is logged in on the server (never just hiding links in the browser).
- **Django Admin panel** with all 11 models registered.
- **Seed command (`python manage.py seed`)** that loads the 3 Hyderabad zones, 10 tanks (marked `to be verified`), 20 daily supply windows (`Assumed`), default settings, and 7 staff accounts (`1 admin`, `3 officers`, `3 technicians`). It is safe to run twice.
- **Bootstrap 5 templates** using a navy (`#0b2545`), water blue (`#136f9f`), and cyan (`#00b4d8`) theme.
- **Mandatory public notice & helpline (`155313`)** shown on every public page (`/`, `/area/<id>/`, `/report/`, `/track/`, `/sources/`).
- **No fake data:** `/sources/` clearly displays `No data` until a real CSV is imported in Step 3.

## Files created
- `.gitignore` — ignores `venv/`, `.env`, `db.sqlite3`, `__pycache__/`, `*.pyc`, `staticfiles/`, `node_modules/`, logs, and editor folders.
- `.env.example` — template showing required environment variable names only (no real secrets).
- `requirements.txt` — pinned dependencies (`Django>=5.2,<5.3`, `python-dotenv`, `tzdata`).
- `manage.py` — Django command runner.
- `config/settings.py`, `config/urls.py`, `config/wsgi.py`, `config/asgi.py` — project settings (uses `Asia/Kolkata` timezone and loads `.env`).
- `water/models.py` — all 11 database models.
- `water/services.py` — shared calculations and rule helpers.
- `water/permissions.py` — server-side role and zone access decorators.
- `water/admin.py` — Django admin registration for all models.
- `water/urls.py`, `water/views.py` — routes and views for public and staff pages.
- `water/management/commands/seed.py` — idempotent seed command.
- `water/static/water/css/aquatrace.css` — navy, water blue, and cyan styles.
- `water/templates/water/` — `base.html`, `home.html`, `area_detail.html`, `report.html`, `track.html`, `sources.html`, `login.html`, `control.html`, `officer.html`, `tank_detail.html`, `jobs.html`, `access_denied.html`.
- `water/tests.py` — 9 automated tests covering seeding, rules, public warning, and permissions.
- `docs/PROGRESS.md` & `README.md` — progress tracking and setup guide.

## Database changes
Created initial migration `water/migrations/0001_initial.py` containing:
- `Zone`, `Tank`, `Profile`, `SupplyWindow`, `TankReading`, `SourceReading`, `Alert`, `Complaint`, `Job`, `Setting`, `ActivityLog`
- Applied cleanly to `db.sqlite3` (all water volumes stored in litres; timestamps timezone-aware in `Asia/Kolkata`).

## Exact commands to install and run it
Open PowerShell in `c:\Users\DELL\Desktop\AquaTraceProject\aquatrace_django`:

```powershell
# 1. Activate the virtual environment
.\venv\Scripts\activate

# 2. (Only if setting up fresh) Install packages
pip install -r requirements.txt

# 3. Copy .env.example to .env and set your values
#    (A local gitignored .env is already created for you.)

# 4. Run database migrations
python manage.py migrate

# 5. Seed the 3 zones, 10 tanks, supply windows, and 7 staff accounts
python manage.py seed

# 6. Run the automated tests
python manage.py test water

# 7. Start the local web server
python manage.py runserver
```

## How to check it in the browser (and test results)
1. Start the server with `python manage.py runserver` and open `http://127.0.0.1:8000/`.
2. **Public pages (no login):**
   - Check `/` shows the 3 zones (Serilingampally, Quthbullapur, Alwal), 10 tanks, the HMWSSB independence warning, and helpline `155313`.
   - Click a tank to open `/area/<id>/` and confirm `To be verified` and `Assumed` badges appear.
   - Check `/sources/` shows `No data` (no fake reservoir numbers).
3. **Staff logins (click "Staff sign in" → `/login/`):**
   - Password is stored in your local `.env` under `AQUATRACE_DEMO_PASSWORD`.
   - `admin` → opens `/control/` (city overview counts) and `/admin/` (Django Admin). Refused at `/jobs/` (403 Access denied).
   - `officer_serilingampally` → opens `/officer/` showing only Serilingampally's 3 tanks. Trying `/control/`, `/jobs/`, or an Alwal tank URL shows **Access denied (HTTP 403)**.
   - `tech_alwal` → opens `/jobs/` (empty list for now). Trying `/control/` or `/officer/` shows **Access denied (HTTP 403)**.
   - Also available: `officer_quthbullapur`, `officer_alwal`, `tech_serilingampally`, `tech_quthbullapur`.

### Automated test results (Python 3.14.11)
Virtual environment recreated with **Python 3.14.11** and `requirements.txt` reinstalled cleanly (`Django 5.2.20`, `python-dotenv 1.2.5`, `tzdata 2026.6`).

Command run: `.\venv\Scripts\python.exe manage.py test water -v 2`
- Result: **9/9 tests passed (`OK`) in 4.782s**.
- `manage.py check`: **0 issues**.
- `manage.py migrate`: **No migrations to apply** (database already migrated).
- `manage.py seed` (re-run on Python 3.14.11): `3 zones, 10 tanks (0 new), 0 new supply windows, 0 new staff users (total 7 profiles).` (Confirms idempotency.)

## Problems met, how they were fixed, and what is still missing
1. **GitHub repository & Git setup (Resolved):** Initially the PDF did not contain the repo URL and Git was not installed. After installing Git (`2.56.1.windows.2`) and Python `3.14.11`, we confirmed the remote repo was empty, recreated `venv/` with Python `3.14.11`, verified `.env`, `db.sqlite3`, and `venv/` are ignored by `.gitignore`, and committed Step 1 tagged `step-1`.
2. **No existing React code found in workspace:** The folder `AquaTraceProject` was empty, so we created a fresh navy, water blue, and cyan theme in `aquatrace.css` instead of copying existing React CSS.
3. **Still missing (planned for Steps 2–7):** Tank reading simulator and 35-day history, source reservoir CSV import, Chart.js graphs, alerts & fault detection, full complaint/job workflow, predictions & Admin charts, and full citizen 7-day chart + phone layout verification.

## Key ideas to explain to your coach
- **Why Django?** It gives us the database (ORM), login security, CSRF protection, admin panel, and HTML templates in one simple Python tool—no separate React or FastAPI server needed.
- **Role & zone security on the server:** Hiding a button isn't security. Every protected view checks `request.user` and `Profile.role` / `Profile.zone` on the server and returns HTTP `403 Access denied` when unauthorized.
- **Idempotent seeding:** Running `python manage.py seed` multiple times uses `get_or_create` / `update_or_create` so it never creates duplicate tanks or users.
- **No hardcoded secrets:** Passwords and `SECRET_KEY` live in `.env` (listed in `.gitignore`), never committed to GitHub.

## Proposed plan for Step 2 (Readings & Simulator)
When you say **"good to go"**:
1. Build `python manage.py simulate` with a one-off catch-up mode (generates 35 days of 15-minute readings per tank) and a continuous mode.
2. Follow the exact formulas from the PDF: daily demand = `people_served * 135`, start at 75% at midnight, inflow = `daily_demand / 96`, outflow only inside supply windows (`daily_demand / 16` ± 5%).
3. Support the 4 Admin demo fault switches (`overflow`, `leak`, `off_hours`, `no_supply`) inside the simulator so Step 4 can test alerts cleanly.
4. Add automated tests confirming: 10 tanks have 35 days of readings, readings survive restart, and normal readings stay between 20% and 95%.
5. Update `docs/STEP_2_REPORT.md`, `docs/PROGRESS.md`, and `README.md`.
