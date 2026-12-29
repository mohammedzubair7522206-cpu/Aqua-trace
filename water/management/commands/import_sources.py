"""Import daily HMWSSB source reservoir readings from CSV.

Usage:
  python manage.py import_sources <path/to/reservoirs_daily.csv>

Rules from specification:
- Inspect the file's columns and latest date first (printed before importing).
- Keep ONLY the six sources:
  Osman Sagar, Himayat Sagar, Singur, Manjeera, Akkampally, Yellampally.
- Safe to run multiple times (updates existing reservoir+date rows, no duplicates).
"""
import csv
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from water.models import SourceReading

ALLOWED_RESERVOIRS = {
    "osman sagar": "Osman Sagar",
    "osmansagar": "Osman Sagar",
    "himayat sagar": "Himayat Sagar",
    "himayatsagar": "Himayat Sagar",
    "singur": "Singur",
    "manjeera": "Manjeera",
    "akkampally": "Akkampally",
    "yellampally": "Yellampally",
}

DEFAULT_SOURCE_URL = "https://github.com/ramSeraph/hmwssb_open_data"


def _normalize_key(name):
    return " ".join(name.strip().lower().replace("_", " ").replace("-", " ").split())


def _pick(row, *candidates):
    """Return the first matching non-empty column value from a lowercased row dict."""
    for key in candidates:
        val = row.get(key)
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    return None


def _to_float(val):
    if val is None:
        return None
    cleaned = str(val).strip().replace(",", "")
    if cleaned in ("", "-", "NA", "N/A", "null", "None"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_date(val):
    if not val:
        return None
    text = val.strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _match_reservoir(raw_name):
    if not raw_name:
        return None
    key = _normalize_key(raw_name)
    if key in ALLOWED_RESERVOIRS:
        return ALLOWED_RESERVOIRS[key]
    for pattern, canonical in ALLOWED_RESERVOIRS.items():
        if pattern in key:
            return canonical
    return None


class Command(BaseCommand):
    help = "Import the 6 HMWSSB source reservoirs from a daily CSV file."

    def add_arguments(self, parser):
        parser.add_argument("csv_file", type=str, help="Path to reservoirs_daily.csv")
        parser.add_argument(
            "--source-url",
            type=str,
            default=DEFAULT_SOURCE_URL,
            help="Origin URL recorded on imported rows.",
        )

    def handle(self, *args, **options):
        path = Path(options["csv_file"])
        if not path.exists() or not path.is_file():
            raise CommandError(f"CSV file not found: {path}")

        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise CommandError("CSV file has no header row.")

            self.stdout.write(f"CSV columns found: {', '.join(reader.fieldnames)}")

            raw_rows = list(reader)

        if not raw_rows:
            self.stdout.write(self.style.WARNING("CSV file contains 0 data rows."))
            return

        created_count = 0
        updated_count = 0
        skipped_count = 0
        latest_date = None

        for raw in raw_rows:
            row = {_normalize_key(k): v for k, v in raw.items() if k}

            reservoir_raw = _pick(row, "reservoir", "name", "source", "reservoir name")
            canonical = _match_reservoir(reservoir_raw)
            if not canonical:
                skipped_count += 1
                continue

            parsed_date = _parse_date(_pick(row, "date", "reading date", "obs date"))
            if not parsed_date:
                skipped_count += 1
                continue

            if latest_date is None or parsed_date > latest_date:
                latest_date = parsed_date

            defaults = {
                "level": _to_float(_pick(row, "level", "present level", "water level")),
                "full_level": _to_float(_pick(row, "full level", "ftl", "full tank level")),
                "unit": _pick(row, "unit", "level unit") or "ft",
                "storage_tmc": _to_float(_pick(row, "storage tmc", "storage", "present storage", "capacity present")),
                "capacity_tmc": _to_float(_pick(row, "capacity tmc", "capacity", "full capacity", "max capacity")),
                "drawl_mld": _to_float(_pick(row, "drawl mld", "drawl", "drawal mld", "draw mld", "daily draw")),
                "origin": "Real (HMWSSB open data mirror)",
                "source_url": options["source_url"],
            }

            _, created = SourceReading.objects.update_or_create(
                reservoir=canonical,
                date=parsed_date,
                defaults=defaults,
            )
            if created:
                created_count += 1
            else:
                updated_count += 1

        self.stdout.write(f"Latest date in matching rows: {latest_date or 'None'}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Import complete: {created_count} created, {updated_count} updated, "
                f"{skipped_count} skipped (non-matching reservoirs or invalid rows)."
            )
        )
