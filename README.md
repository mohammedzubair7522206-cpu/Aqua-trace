# AquaTrace Hyderabad (Django)

AquaTrace is an independent water operations project for Hyderabad covering **10 tanks in 3 zones** (Serilingampally, Quthbullapur, and Alwal).

> **Important:** AquaTrace is **not** an HMWSSB service. Complaints filed here do not reach the water board. For official issues, call the HMWSSB helpline: **155313**.

## Tech Stack
- Python 3.14 + Django 5.2 LTS
- SQLite (`db.sqlite3`)
- Django templates + Bootstrap 5 (navy, water blue, and cyan theme)
- Chart.js (graphs fed directly from SQLite via `json_script`)

## Quick Start (Windows PowerShell)
```powershell
cd aquatrace_django
.\venv\Scripts\activate
pip install -r requirements.txt
# Copy .env.example to .env and fill in values if .env does not exist
python manage.py migrate
python manage.py seed
python manage.py simulate --days 35
python manage.py evaluate_alerts
python manage.py test water
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser.

### Optional commands
```powershell
# Run simulator continuously (adds 1 reading per tank every 15 min + checks alerts)
python manage.py simulate --continuous --interval 900

# Import real HMWSSB source reservoir data from CSV
python manage.py import_sources path\to\reservoirs_daily.csv
```

## Default Staff Accounts (created by `seed`)
All demo accounts use the password stored in `AQUATRACE_DEMO_PASSWORD` inside your local `.env` file:
- `admin` (Admin — all zones, `/control/` and Django Admin at `/admin/`)
- `officer_serilingampally`, `officer_quthbullapur`, `officer_alwal` (Monitoring Officers — `/officer/`)
- `tech_serilingampally`, `tech_quthbullapur`, `tech_alwal` (Field Technicians — `/jobs/`)

Citizens need **no account** (`/`, `/area/<id>/`, `/report/`, `/track/`, `/sources/`).

## Deployment Notes
1. **Environment variables:** Set strong, unique values on your host:
   - `DJANGO_SECRET_KEY` (long random string)
   - `DJANGO_DEBUG=False`
   - `DJANGO_ALLOWED_HOSTS=yourdomain.com`
   - `AQUATRACE_DEMO_PASSWORD` (strong password for initial staff accounts)
   - `TIME_ZONE=Asia/Kolkata`
2. **Collect static files:** Run `python manage.py collectstatic` during deployment.
3. **Warning about SQLite (`db.sqlite3`):** Many free cloud hosts (such as Render free tier, Railway ephemeral disks, or Heroku dynos) **erase local files whenever the app restarts or redeploys**. If your host does not keep a persistent disk, your SQLite database and all readings/complaints will be wiped.
   - To keep data safely in production, either mount a **persistent volume** for `db.sqlite3` or switch `DATABASES["default"]` to a managed **PostgreSQL** database.
4. **Never commit `.env`, `db.sqlite3`, or `venv/`** — they are listed in `.gitignore`.

## Documentation
- [Build Progress](docs/PROGRESS.md)
- [Step 1 Report](docs/STEP_1_REPORT.md)
- [Step 2 Report](docs/STEP_2_REPORT.md)
- [Step 3 Report](docs/STEP_3_REPORT.md)
- [Step 4 Report](docs/STEP_4_REPORT.md)
- [Step 5 Report](docs/STEP_5_REPORT.md)
- [Step 6 Report](docs/STEP_6_REPORT.md)
- [Step 7 Report](docs/STEP_7_REPORT.md)
