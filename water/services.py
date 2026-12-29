"""Single source of truth for AquaTrace calculations and business rules.

All views, commands, and tests should call these functions so every screen
shows consistent values calculated from the database.
"""
import random
from datetime import timedelta

from django.utils import timezone

from .models import ActivityLog, Alert, Complaint, Job, Setting, Tank, TankReading


def get_settings():
    """Return the active Setting row, creating defaults if none exist."""
    obj, _ = Setting.objects.get_or_create(pk=1)
    return obj


def calculate_level_percent(volume_litres, capacity_litres):
    """Return tank level as a percentage between 0 and 100."""
    if not capacity_litres or capacity_litres <= 0:
        return 0.0
    pct = (float(volume_litres) / float(capacity_litres)) * 100.0
    return max(0.0, min(100.0, pct))


def get_tank_status(level_percent, setting=None):
    """Classify tank level percent into Normal, Warning, or Critical.

    Rule from specification:
    - Normal: above 50%
    - Warning: above 20% up to 50%
    - Critical: 20% or below
    """
    if level_percent is None:
        return "No data"
    if setting is None:
        setting = get_settings()
    if level_percent <= setting.low_water_critical_pct:
        return "Critical"
    if level_percent <= setting.low_water_warning_pct:
        return "Warning"
    return "Normal"


def calculate_people_served(capacity_litres, litres_per_person=135):
    """Assumed population served: capacity * 0.6 / litres_per_person, rounded to nearest 100."""
    raw = (float(capacity_litres) * 0.6) / float(litres_per_person)
    return int(round(raw / 100.0) * 100)


def get_user_profile(user):
    """Return the user's Profile or None if anonymous or missing."""
    if not user or not user.is_authenticated:
        return None
    return getattr(user, "profile", None)


def get_dashboard_url_for_user(user):
    """Return the home dashboard route for a signed-in staff user."""
    profile = get_user_profile(user)
    if profile:
        if profile.role == "admin":
            return "/control/"
        if profile.role == "officer":
            return "/officer/"
        if profile.role == "technician":
            return "/jobs/"
    if user.is_superuser:
        return "/control/"
    return "/"


def log_activity(user, action, object_repr, old_value="", new_value=""):
    """Write an audit entry to ActivityLog."""
    return ActivityLog.objects.create(
        user=user if (user and user.is_authenticated) else None,
        action=action,
        object_repr=str(object_repr)[:255],
        old_value=str(old_value),
        new_value=str(new_value),
    )


def floor_to_15_minutes(dt):
    """Floor a datetime down to the nearest 15-minute boundary."""
    minute = (dt.minute // 15) * 15
    return dt.replace(minute=minute, second=0, microsecond=0)


def is_in_supply_window(local_dt, windows):
    """Return True if local_dt's time falls inside any SupplyWindow [start, end)."""
    t = local_dt.time()
    for w in windows:
        if w.start_time <= t < w.end_time:
            return True
    return False


def calculate_source_percent_full(storage_tmc, capacity_tmc):
    """Return reservoir percent full from storage / capacity (NEVER from height)."""
    if storage_tmc is None or capacity_tmc is None or capacity_tmc <= 0:
        return None
    pct = (float(storage_tmc) / float(capacity_tmc)) * 100.0
    return round(max(0.0, min(100.0, pct)), 1)


def calculate_source_days_of_water(storage_tmc, drawl_mld):
    """Rough estimate: storage (TMC) * 28,316.8 / daily draw (MLD)."""
    if storage_tmc is None or drawl_mld is None or drawl_mld <= 0:
        return None
    return round((float(storage_tmc) * 28316.8) / float(drawl_mld), 1)


def get_tank_summary(tank, setting=None):
    """Return latest reading and status dictionary for a tank."""
    if setting is None:
        setting = get_settings()
    latest = tank.readings.order_by("-time").first()
    if latest:
        status = get_tank_status(latest.level_percent, setting=setting)
    else:
        status = "No data"
    return {
        "tank": tank,
        "latest": latest,
        "status": status,
        "open_alerts": tank.alerts.filter(status__in=["open", "assigned"]).count(),
        "open_complaints": tank.complaints.exclude(status__in=["closed", "rejected"]).count(),
    }


def get_tank_chart_series(tank, hours=24):
    """Return chart arrays from SQLite readings for the requested lookback window."""
    latest = tank.readings.order_by("-time").first()
    if not latest:
        return {"labels": [], "levels": [], "inflows": [], "outflows": []}

    cutoff = latest.time - timedelta(hours=hours)
    qs = tank.readings.filter(time__gte=cutoff).order_by("time")

    labels = []
    levels = []
    inflows = []
    outflows = []
    for r in qs:
        local_dt = timezone.localtime(r.time)
        fmt = "%H:%M" if hours <= 24 else "%b %d %H:%M"
        labels.append(local_dt.strftime(fmt))
        levels.append(round(r.level_percent, 2))
        inflows.append(round(r.inflow_litres, 1))
        outflows.append(round(r.outflow_litres, 1))

    return {
        "labels": labels,
        "levels": levels,
        "inflows": inflows,
        "outflows": outflows,
    }


def compute_next_reading(tank, reading_time, previous_volume, windows, setting=None, rng=None, apply_fault=True):
    """Calculate one 15-minute simulated reading for a tank without saving it.

    Rules from specification:
    - daily_demand = people_served * litres_per_person (135 L)
    - inflow per 15-min reading = daily_demand / 96
    - outflow only inside supply windows = (daily_demand / 16) varied randomly by up to 5%
    - new volume = old volume + inflow - outflow, clamped to [0, capacity_litres]
    - Fault switches (when apply_fault=True):
      * overflow: inflow is 3x normal
      * leak: 10% of each inflow is lost from storage without being recorded as outflow
      * off_hours: outflow of 2% of daily demand per reading outside supply windows
      * no_supply: inflow is zero
    """
    if setting is None:
        setting = get_settings()
    if rng is None:
        rng = random

    local_dt = timezone.localtime(reading_time)
    daily_demand = float(tank.people_served) * float(setting.litres_per_person)
    inflow = daily_demand / 96.0
    outflow = 0.0
    unrecorded_loss = 0.0

    in_window = is_in_supply_window(local_dt, windows)
    if in_window:
        factor = rng.uniform(0.95, 1.05)
        outflow = (daily_demand / 16.0) * factor

    fault = tank.active_fault if apply_fault else "none"
    if fault == "overflow":
        inflow *= 3.0
    elif fault == "leak":
        unrecorded_loss = inflow * 0.10
    elif fault == "off_hours" and not in_window:
        outflow = daily_demand * 0.02
    elif fault == "no_supply":
        inflow = 0.0

    new_volume = float(previous_volume) + inflow - outflow - unrecorded_loss
    new_volume = max(0.0, min(float(tank.capacity_litres), new_volume))
    level_pct = calculate_level_percent(new_volume, tank.capacity_litres)

    return TankReading(
        tank=tank,
        time=reading_time,
        volume_litres=round(new_volume, 2),
        level_percent=round(level_pct, 2),
        inflow_litres=round(inflow, 2),
        outflow_litres=round(outflow, 2),
        origin=TankReading.Origin.SIMULATED,
    )


def _upsert_unresolved_alert(tank, alert_type, severity, message, suggested_action):
    """Keep only ONE unresolved alert (open or assigned) per tank and type.

    Returns (alert, created).
    """
    existing = Alert.objects.filter(
        tank=tank,
        type=alert_type,
        status__in=[Alert.Status.OPEN, Alert.Status.ASSIGNED],
    ).first()
    if existing:
        # Escalate severity / refresh message without creating a duplicate alert.
        changed = False
        if existing.severity != severity and severity == Alert.Severity.CRITICAL:
            existing.severity = severity
            changed = True
        if existing.message != message:
            existing.message = message
            changed = True
        if changed:
            existing.save(update_fields=["severity", "message"])
        return existing, False

    alert = Alert.objects.create(
        tank=tank,
        type=alert_type,
        severity=severity,
        status=Alert.Status.OPEN,
        message=message,
        suggested_action=suggested_action,
    )
    return alert, True


def evaluate_alerts_for_tank(tank, setting=None):
    """Run all five alert/wastage rules for one tank using stored SQLite readings.

    Rules from specification:
    1. Low water: Warning <= 50%, Critical <= 20%.
    2. Overflow risk: level > 95% and inflow > outflow.
    3. Possible tank leak: over 24h, (inflow - outflow - volume_change) > 5% of inflow.
       Skip if inflow is zero or the tank was full (>= 99.9%).
    4. Off-hours flow: latest reading outside supply windows with outflow > 1% of daily demand.
    5. Overuse: outflow in the last 24h > 120% of daily demand.

    Returns the list of newly created Alert objects.
    """
    if setting is None:
        setting = get_settings()

    latest = tank.readings.order_by("-time").first()
    if not latest:
        return []

    created_alerts = []
    daily_demand = float(tank.people_served) * float(setting.litres_per_person)
    windows = list(tank.supply_windows.all())

    # 1. Low water
    if latest.level_percent <= setting.low_water_critical_pct:
        alert, created = _upsert_unresolved_alert(
            tank=tank,
            alert_type=Alert.AlertType.LOW_WATER,
            severity=Alert.Severity.CRITICAL,
            message=f"Critical low level: {latest.level_percent:.1f}% (threshold <= {setting.low_water_critical_pct:.0f}%).",
            suggested_action="Arrange more supply",
        )
        if created:
            created_alerts.append(alert)
    elif latest.level_percent <= setting.low_water_warning_pct:
        alert, created = _upsert_unresolved_alert(
            tank=tank,
            alert_type=Alert.AlertType.LOW_WATER,
            severity=Alert.Severity.WARNING,
            message=f"Low water warning: {latest.level_percent:.1f}% (threshold <= {setting.low_water_warning_pct:.0f}%).",
            suggested_action="Arrange more supply",
        )
        if created:
            created_alerts.append(alert)

    # 2. Overflow risk
    if latest.level_percent > setting.overflow_pct and latest.inflow_litres > latest.outflow_litres:
        alert, created = _upsert_unresolved_alert(
            tank=tank,
            alert_type=Alert.AlertType.OVERFLOW,
            severity=Alert.Severity.WARNING,
            message=(
                f"Overflow risk: level is {latest.level_percent:.1f}% "
                f"(>{setting.overflow_pct:.0f}%) and inflow ({latest.inflow_litres:.0f} L) "
                f"exceeds outflow ({latest.outflow_litres:.0f} L)."
            ),
            suggested_action="Close inlet valve",
        )
        if created:
            created_alerts.append(alert)

    # 4. Off-hours flow (check the latest reading against supply windows)
    local_latest = timezone.localtime(latest.time)
    if daily_demand > 0 and not is_in_supply_window(local_latest, windows):
        threshold = daily_demand * (setting.off_hours_pct / 100.0)
        if latest.outflow_litres > threshold:
            alert, created = _upsert_unresolved_alert(
                tank=tank,
                alert_type=Alert.AlertType.OFF_HOURS,
                severity=Alert.Severity.WARNING,
                message=(
                    f"Off-hours outflow at {local_latest:%H:%M}: {latest.outflow_litres:.0f} L "
                    f"(>{setting.off_hours_pct:.1f}% of daily demand)."
                ),
                suggested_action="Check outlet valve and line",
            )
            if created:
                created_alerts.append(alert)

    # Last 24h window for leak and overuse checks
    window_start = latest.time - timedelta(hours=24)
    recent_24h = list(tank.readings.filter(time__gte=window_start, time__lte=latest.time).order_by("time"))
    if len(recent_24h) >= 2:
        total_inflow = sum(r.inflow_litres for r in recent_24h)
        total_outflow = sum(r.outflow_litres for r in recent_24h)
        # Note: volume change starts from the reading immediately before the window's first flow
        # if available, otherwise from recent_24h[0].
        first_reading = recent_24h[0]
        prev_before = tank.readings.filter(time__lt=first_reading.time).order_by("-time").first()
        if prev_before:
            volume_change = latest.volume_litres - prev_before.volume_litres
            flow_in = total_inflow
            flow_out = total_outflow
        else:
            # Exclude the first reading's flows so inflow/outflow match the change between [0] and [-1].
            volume_change = latest.volume_litres - first_reading.volume_litres
            flow_in = sum(r.inflow_litres for r in recent_24h[1:])
            flow_out = sum(r.outflow_litres for r in recent_24h[1:])

        was_full = any(r.level_percent >= 99.9 for r in recent_24h)

        # 3. Possible tank leak
        if flow_in > 0 and not was_full:
            unexplained_loss = flow_in - flow_out - volume_change
            leak_threshold = flow_in * (setting.leak_loss_pct / 100.0)
            if unexplained_loss > leak_threshold:
                loss_pct = (unexplained_loss / flow_in) * 100.0
                alert, created = _upsert_unresolved_alert(
                    tank=tank,
                    alert_type=Alert.AlertType.LEAK,
                    severity=Alert.Severity.CRITICAL,
                    message=(
                        f"Possible tank leak over 24h: unexplained loss {unexplained_loss:.0f} L "
                        f"({loss_pct:.1f}% of inflow, threshold >{setting.leak_loss_pct:.1f}%)."
                    ),
                    suggested_action="Inspect tank and meters",
                )
                if created:
                    created_alerts.append(alert)

        # 5. Overuse
        if daily_demand > 0:
            overuse_threshold = daily_demand * (setting.overuse_pct / 100.0)
            if total_outflow > overuse_threshold:
                ratio_pct = (total_outflow / daily_demand) * 100.0
                alert, created = _upsert_unresolved_alert(
                    tank=tank,
                    alert_type=Alert.AlertType.OVERUSE,
                    severity=Alert.Severity.WARNING,
                    message=(
                        f"Overuse over 24h: outflow {total_outflow:.0f} L "
                        f"({ratio_pct:.1f}% of expected daily demand)."
                    ),
                    suggested_action="Inspect the area",
                )
                if created:
                    created_alerts.append(alert)

    return created_alerts


def evaluate_alerts_for_all_tanks(setting=None):
    """Evaluate all alert rules across every active tank."""
    if setting is None:
        setting = get_settings()
    created = []
    for tank in Tank.objects.filter(active=True).prefetch_related("supply_windows"):
        created.extend(evaluate_alerts_for_tank(tank, setting=setting))
    return created


URGENT_COMPLAINT_CATEGORIES = {
    Complaint.Category.NO_WATER,
    Complaint.Category.LEAKAGE,
    Complaint.Category.TANK_OVERFLOW,
    Complaint.Category.WATER_QUALITY,
}


def get_complaint_priority_and_due(category, created_at=None, setting=None):
    """Return (priority, due_datetime) from Setting SLA rules (24h urgent, 48h standard)."""
    if setting is None:
        setting = get_settings()
    if created_at is None:
        created_at = timezone.now()
    if category in URGENT_COMPLAINT_CATEGORIES:
        return Complaint.Priority.HIGH, created_at + timedelta(hours=setting.urgent_sla_hours)
    return Complaint.Priority.NORMAL, created_at + timedelta(hours=setting.standard_sla_hours)


def generate_complaint_code():
    """Generate the next sequential complaint tracking code, e.g. AQ-000001."""
    last = Complaint.objects.order_by("-id").first()
    next_num = (last.id + 1) if last else 1
    code = f"AQ-{next_num:06d}"
    while Complaint.objects.filter(code=code).exists():
        next_num += 1
        code = f"AQ-{next_num:06d}"
    return code


def normalize_phone(phone):
    """Strip spaces, dashes, and parentheses for consistent phone matching."""
    return "".join(ch for ch in str(phone or "") if ch.isdigit())
