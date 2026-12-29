"""Management command to simulate 15-minute tank readings.

Modes:
- Catch-up (default): generates missing 15-minute readings for the past N days (default 35).
  Safe to run multiple times — existing timestamps are never duplicated.
- Continuous (--continuous): generates a new reading tick and sleeps until the next tick.

Example:
  python manage.py simulate
  python manage.py simulate --days 35
  python manage.py simulate --continuous --interval 900
"""
import random
import time as time_module
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from water.models import Tank, TankReading
from water.services import (
    compute_next_reading,
    evaluate_alerts_for_all_tanks,
    floor_to_15_minutes,
    get_settings,
)


class Command(BaseCommand):
    help = "Simulate 15-minute tank readings (catch-up or continuous mode). Safe to run twice."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=35,
            help="Number of past days to catch up when running in catch-up mode (default: 35).",
        )
        parser.add_argument(
            "--continuous",
            action="store_true",
            help="Keep running continuously, adding one reading per tank every interval.",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=900,
            help="Seconds to wait between ticks in continuous mode (default: 900 = 15 min).",
        )
        parser.add_argument(
            "--apply-faults",
            action="store_true",
            help="Apply active tank fault switches during catch-up mode (always enabled in continuous mode).",
        )
        parser.add_argument(
            "--seed",
            type=int,
            default=None,
            help="Optional random seed for repeatable test runs.",
        )

    def handle(self, *args, **options):
        setting = get_settings()
        rng = random.Random(options["seed"]) if options["seed"] is not None else random.Random()
        tanks = list(Tank.objects.filter(active=True).prefetch_related("supply_windows"))

        if not tanks:
            self.stdout.write(self.style.WARNING("No active tanks found. Run 'python manage.py seed' first."))
            return

        if options["continuous"]:
            interval = max(1, options["interval"])
            self.stdout.write(
                f"Starting continuous simulation for {len(tanks)} tanks every {interval}s. Press Ctrl+C to stop."
            )
            try:
                while True:
                    # Re-fetch tanks so any Admin fault-switch changes apply immediately.
                    live_tanks = list(Tank.objects.filter(active=True).prefetch_related("supply_windows"))
                    created = self._run_catchup(
                        live_tanks,
                        days=1,
                        setting=setting,
                        rng=rng,
                        apply_faults=True,
                        single_tick=True,
                    )
                    new_alerts = evaluate_alerts_for_all_tanks(setting=setting)
                    self.stdout.write(
                        f"[{timezone.localtime(timezone.now()):%Y-%m-%d %H:%M:%S}] "
                        f"Created {created} new reading(s), {len(new_alerts)} new alert(s)."
                    )
                    time_module.sleep(interval)
            except KeyboardInterrupt:
                self.stdout.write(self.style.WARNING("\nContinuous simulation stopped."))
            return

        days = max(1, options["days"])
        created = self._run_catchup(
            tanks,
            days=days,
            setting=setting,
            rng=rng,
            apply_faults=options["apply_faults"],
            single_tick=False,
        )
        total = TankReading.objects.count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Simulation catch-up complete ({days} day(s)): created {created} new reading(s). "
                f"Total readings in database: {total}."
            )
        )

    def _run_catchup(self, tanks, days, setting, rng, apply_faults=False, single_tick=False):
        now_local = timezone.localtime(timezone.now())
        end_slot = floor_to_15_minutes(now_local)

        if single_tick:
            start_slot = end_slot
        else:
            start_date = (now_local - timedelta(days=days)).date()
            start_slot = timezone.make_aware(datetime.combine(start_date, time(0, 0)), now_local.tzinfo)

        # Build the full list of 15-minute timestamps to cover.
        slots = []
        cursor = start_slot
        while cursor <= end_slot:
            slots.append(cursor)
            cursor += timedelta(minutes=15)

        total_created = 0
        for tank in tanks:
            windows = list(tank.supply_windows.all())
            existing_times = set(
                TankReading.objects.filter(
                    tank=tank,
                    time__gte=start_slot,
                    time__lte=end_slot,
                ).values_list("time", flat=True)
            )

            # Anchor starting volume from the latest reading before start_slot, else 75%.
            prev_reading = (
                TankReading.objects.filter(tank=tank, time__lt=start_slot)
                .order_by("-time")
                .first()
            )
            previous_volume = prev_reading.volume_litres if prev_reading else tank.capacity_litres * 0.75

            to_create = []
            prev_was_existing = False
            for slot in slots:
                local_slot = timezone.localtime(slot)
                if slot in existing_times:
                    prev_was_existing = True
                    continue

                is_midnight = local_slot.hour == 0 and local_slot.minute == 0
                # Reset to 75% at midnight when generating clean historical days (no active fault)
                # so small random ±5% outflow noise doesn't cause multi-week drift outside 20%–95%.
                if not single_tick and not apply_faults and is_midnight:
                    previous_volume = tank.capacity_litres * 0.75
                elif prev_was_existing or not to_create:
                    prev_db = (
                        TankReading.objects.filter(tank=tank, time__lt=slot)
                        .order_by("-time")
                        .first()
                    )
                    if prev_db:
                        previous_volume = prev_db.volume_litres

                reading = compute_next_reading(
                    tank=tank,
                    reading_time=slot,
                    previous_volume=previous_volume,
                    windows=windows,
                    setting=setting,
                    rng=rng,
                    apply_fault=apply_faults,
                )
                to_create.append(reading)
                previous_volume = reading.volume_litres
                prev_was_existing = False

            if to_create:
                TankReading.objects.bulk_create(to_create, batch_size=1000, ignore_conflicts=True)
                total_created += len(to_create)

        return total_created
