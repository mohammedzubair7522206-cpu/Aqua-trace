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


def calculate_hours_to_empty(tank):
    """Return (hours_float_or_None, display_text) using the last 1 hour of readings.

    Rule: stored volume ÷ average net outflow per hour over the last hour.
    Show "Not emptying" if average net outflow per hour is zero or less.
    """
    latest = tank.readings.order_by("-time").first()
    if not latest:
        return None, "No data"

    one_hour_ago = latest.time - timedelta(hours=1)
    recent = list(tank.readings.filter(time__gte=one_hour_ago, time__lte=latest.time).order_by("time"))
    if not recent:
        return None, "No data"

    # Each reading represents a 15-minute slot (0.25 hours).
    # Net outflow per hour for a slot = (outflow - inflow) / 0.25 = (outflow - inflow) * 4.
    net_outflow_rates_per_hr = [(r.outflow_litres - r.inflow_litres) * 4.0 for r in recent]
    avg_net_per_hr = sum(net_outflow_rates_per_hr) / len(net_outflow_rates_per_hr)

    if avg_net_per_hr <= 0:
        return None, "Not emptying"

    hours = round(latest.volume_litres / avg_net_per_hr, 1)
    return hours, f"{hours} hours"


def _daily_outflows_by_date(tank, start_date, end_date):
    """Return dict mapping local date -> total outflow litres."""
    totals = {}
    qs = tank.readings.filter(
        time__date__gte=start_date,
        time__date__lte=end_date,
    ).values_list("time", "outflow_litres")
    for dt, outflow in qs:
        local_date = timezone.localtime(dt).date()
        totals[local_date] = totals.get(local_date, 0.0) + float(outflow)
    return totals


def calculate_weekday_forecast(tank, target_date, daily_totals=None):
    """Average daily outflow on target_date's weekday over the previous 4 weeks."""
    candidate_dates = [target_date - timedelta(days=7 * i) for i in range(1, 5)]
    if daily_totals is None:
        daily_totals = _daily_outflows_by_date(tank, candidate_dates[-1], candidate_dates[0])

    samples = [daily_totals[d] for d in candidate_dates if d in daily_totals]
    if not samples:
        return None
    return round(sum(samples) / len(samples), 1)


def calculate_forecast_error_pct(tank, latest_date=None):
    """Average percentage difference between forecast and actual over the last 7 days."""
    if latest_date is None:
        latest = tank.readings.order_by("-time").first()
        if not latest:
            return None
        latest_date = timezone.localtime(latest.time).date()

    # Load 35 days back so every day in the last 7 days can look back 4 weeks.
    start_date = latest_date - timedelta(days=35)
    daily_totals = _daily_outflows_by_date(tank, start_date, latest_date)

    pct_errors = []
    for offset in range(1, 8):
        day = latest_date - timedelta(days=offset)
        actual = daily_totals.get(day)
        if actual is None or actual <= 0:
            continue
        forecast = calculate_weekday_forecast(tank, day, daily_totals=daily_totals)
        if forecast is None:
            continue
        pct_errors.append(abs(actual - forecast) / actual * 100.0)

    if not pct_errors:
        return None
    return round(sum(pct_errors) / len(pct_errors), 1)


def calculate_shortage_risk(level_percent, stored_litres, predicted_daily_demand, setting=None):
    """Classify shortage risk using next window demand = predicted daily demand ÷ 2.

    Rules from specification:
    - Critical: <= 20% and stored water < next window demand
    - High: stored water < next window demand
    - Moderate: <= 50%
    - Low: otherwise
    """
    if setting is None:
        setting = get_settings()
    if level_percent is None or stored_litres is None or predicted_daily_demand is None:
        return "No data", None

    next_window_demand = round(float(predicted_daily_demand) / 2.0, 1)
    if level_percent <= setting.low_water_critical_pct and stored_litres < next_window_demand:
        return "Critical", next_window_demand
    if stored_litres < next_window_demand:
        return "High", next_window_demand
    if level_percent <= setting.low_water_warning_pct:
        return "Moderate", next_window_demand
    return "Low", next_window_demand


def get_tank_predictions(tank, setting=None):
    """Bundle all Step 6 predictions, methods, and error metric for a tank."""
    if setting is None:
        setting = get_settings()
    latest = tank.readings.order_by("-time").first()
    if not latest:
        return {
            "has_data": False,
            "hours_to_empty_text": "No data",
            "next_day_demand": None,
            "forecast_error_pct": None,
            "next_window_demand": None,
            "shortage_risk": "No data",
            "target_date": None,
        }

    local_date = timezone.localtime(latest.time).date()
    target_date = local_date + timedelta(days=1)
    hours_val, hours_text = calculate_hours_to_empty(tank)
    next_day_demand = calculate_weekday_forecast(tank, target_date)
    forecast_error = calculate_forecast_error_pct(tank, latest_date=local_date)
    shortage_risk, next_window_demand = calculate_shortage_risk(
        latest.level_percent,
        latest.volume_litres,
        next_day_demand,
        setting=setting,
    )
    return {
        "has_data": True,
        "hours_to_empty_value": hours_val,
        "hours_to_empty_text": hours_text,
        "next_day_demand": next_day_demand,
        "forecast_error_pct": forecast_error,
        "next_window_demand": next_window_demand,
        "shortage_risk": shortage_risk,
        "target_date": target_date,
    }


def get_next_supply_window(tank, now_dt=None):
    """Return a plain-English label for the tank's next scheduled supply window."""
    windows = list(tank.supply_windows.order_by("start_time"))
    if not windows:
        return "No schedule recorded"
    if now_dt is None:
        now_dt = timezone.now()
    local_time = timezone.localtime(now_dt).time()
    for w in windows:
        if w.start_time <= local_time < w.end_time:
            return f"On now until {w.end_time:%H:%M}"
        if local_time < w.start_time:
            return f"Today {w.start_time:%H:%M} – {w.end_time:%H:%M}"
    first = windows[0]
    return f"Tomorrow {first.start_time:%H:%M} – {first.end_time:%H:%M}"


def get_admin_city_charts():
    """Calculate Admin city-wide Chart.js datasets directly from SQLite."""
    from .models import Zone

    latest_reading = TankReading.objects.order_by("-time").first()
    if latest_reading:
        end_date = timezone.localtime(latest_reading.time).date()
    else:
        end_date = timezone.localdate()

    # 1. Supply vs consumption (inflow vs outflow) over the last 7 days (in ML)
    day_labels = []
    supply_ml = []
    consumption_ml = []
    start_date = end_date - timedelta(days=6)
    in_by_day = {}
    out_by_day = {}
    for dt, infl, outfl in TankReading.objects.filter(
        time__date__gte=start_date, time__date__lte=end_date
    ).values_list("time", "inflow_litres", "outflow_litres"):
        d = timezone.localtime(dt).date()
        in_by_day[d] = in_by_day.get(d, 0.0) + float(infl)
        out_by_day[d] = out_by_day.get(d, 0.0) + float(outfl)

    for i in range(6, -1, -1):
        d = end_date - timedelta(days=i)
        day_labels.append(d.strftime("%b %d"))
        supply_ml.append(round(in_by_day.get(d, 0.0) / 1_000_000, 2))
        consumption_ml.append(round(out_by_day.get(d, 0.0) / 1_000_000, 2))

    # 2. Unexplained losses by zone over the last 24h (in litres, floored at 0)
    zone_labels = []
    zone_losses = []
    for zone in Zone.objects.prefetch_related("tanks").all():
        zone_loss = 0.0
        for tank in zone.tanks.all():
            latest = tank.readings.order_by("-time").first()
            if not latest:
                continue
            cutoff = latest.time - timedelta(hours=24)
            rows = list(tank.readings.filter(time__gte=cutoff, time__lte=latest.time).order_by("time"))
            if len(rows) < 2:
                continue
            prev_before = tank.readings.filter(time__lt=rows[0].time).order_by("-time").first()
            if prev_before:
                vol_change = latest.volume_litres - prev_before.volume_litres
                flow_in = sum(r.inflow_litres for r in rows)
                flow_out = sum(r.outflow_litres for r in rows)
            else:
                vol_change = latest.volume_litres - rows[0].volume_litres
                flow_in = sum(r.inflow_litres for r in rows[1:])
                flow_out = sum(r.outflow_litres for r in rows[1:])
            loss = flow_in - flow_out - vol_change
            if loss > 0:
                zone_loss += loss
        zone_labels.append(zone.name)
        zone_losses.append(round(zone_loss, 0))

    # 3. Complaint trend over the last 7 days (real DB dates up to today)
    today = timezone.localdate()
    c_labels = []
    c_counts = []
    c_by_day = {}
    for dt in Complaint.objects.filter(created__date__gte=today - timedelta(days=6)).values_list("created", flat=True):
        d = timezone.localtime(dt).date()
        c_by_day[d] = c_by_day.get(d, 0) + 1
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        c_labels.append(d.strftime("%b %d"))
        c_counts.append(c_by_day.get(d, 0))

    return {
        "supply_consumption": {
            "labels": day_labels,
            "supply_ml": supply_ml,
            "consumption_ml": consumption_ml,
        },
        "losses_by_zone": {
            "labels": zone_labels,
            "losses_litres": zone_losses,
        },
        "complaint_trend": {
            "labels": c_labels,
            "counts": c_counts,
        },
    }
