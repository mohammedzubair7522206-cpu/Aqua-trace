# AquaTrace Hyderabad (Django)

AquaTrace is an independent water operations project for Hyderabad covering **10 tanks in 3 zones** (Serilingampally, Quthbullapur, and Alwal).

> **Important:** AquaTrace is **not** an HMWSSB service. Complaints filed here do not reach the water board. For official issues, call the HMWSSB helpline: **155313**.

## Tech Stack
- Python 3 + Django 5.2 LTS
- SQLite (`db.sqlite3`)
- Django templates + Bootstrap 5 (navy, water blue, and cyan theme)
- Chart.js & pandas (used in upcoming steps)

## Quick Start (Windows PowerShell)
```powershell
cd aquatrace_django
.\venv\Scripts\activate
pip install -r requirements.txt
# Copy .env.example to .env and fill in values if .env does not exist
python manage.py migrate
python manage.py seed
python manage.py simulate --days 35
python manage.py test water
python manage.py runserver
```

To run the simulator continuously (adds one reading per tank every 15 minutes):
```powershell
python manage.py simulate --continuous --interval 900
```

Open `http://127.0.0.1:8000/` in your browser.

## Default Staff Accounts (created by `seed`)
All demo accounts use the password stored in `AQUATRACE_DEMO_PASSWORD` inside your local `.env` file:
- `admin` (Admin — all zones, Django Admin at `/admin/`)
- `officer_serilingampally`, `officer_quthbullapur`, `officer_alwal` (Monitoring Officers)
- `tech_serilingampally`, `tech_quthbullapur`, `tech_alwal` (Field Technicians)

To import real HMWSSB source reservoir data from CSV:
```powershell
python manage.py import_sources path\to\reservoirs_daily.csv
```

To evaluate all alert and wastage rules across active tanks:
```powershell
python manage.py evaluate_alerts
```

## Documentation
- [Build Progress](docs/PROGRESS.md)
- [Step 1 Report](docs/STEP_1_REPORT.md)
- [Step 2 Report](docs/STEP_2_REPORT.md)
- [Step 3 Report](docs/STEP_3_REPORT.md)
- [Step 4 Report](docs/STEP_4_REPORT.md)
- [Step 5 Report](docs/STEP_5_REPORT.md)
- [Step 6 Report](docs/STEP_6_REPORT.md)
