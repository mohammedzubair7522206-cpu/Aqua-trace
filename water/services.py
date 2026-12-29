"""Single source of truth for AquaTrace calculations and business rules.

All views, commands, and tests should call these functions so every screen
shows consistent values calculated from the database.
"""
import random
from datetime import timedelta

from django.utils import timezone

from .models import ActivityLog, Setting, TankReading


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
