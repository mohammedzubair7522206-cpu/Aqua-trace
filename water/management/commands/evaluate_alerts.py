"""Evaluate all AquaTrace alert and wastage rules across active tanks."""
from django.core.management.base import BaseCommand

from water.models import Alert
from water.services import evaluate_alerts_for_all_tanks


class Command(BaseCommand):
    help = "Run alert/wastage rules on all active tanks (no duplicate open alerts)."

    def handle(self, *args, **options):
        created = evaluate_alerts_for_all_tanks()
        open_total = Alert.objects.filter(status__in=[Alert.Status.OPEN, Alert.Status.ASSIGNED]).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Alert check complete: {len(created)} new alert(s) created. "
                f"Total open/assigned alerts: {open_total}."
            )
        )
