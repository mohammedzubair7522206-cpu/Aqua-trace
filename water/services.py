"""Single source of truth for AquaTrace calculations and business rules.

All views, commands, and tests should call these functions so every screen
shows consistent values calculated from the database.
"""
from .models import ActivityLog, Setting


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
