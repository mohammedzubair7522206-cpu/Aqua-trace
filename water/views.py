"""Views for AquaTrace Step 1: foundation, authentication, and role access."""
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Alert, Complaint, Job, Profile, SourceReading, Tank, TankReading, Zone
from .permissions import role_required, user_can_access_tank
from .services import (
    calculate_source_days_of_water,
    calculate_source_percent_full,
    evaluate_alerts_for_all_tanks,
    get_dashboard_url_for_user,
    get_settings,
    get_tank_chart_series,
    get_tank_status,
    get_tank_summary,
    get_user_profile,
    log_activity,
)


def home(request):
    """Public landing page: choose a zone and tank area."""
    zones = Zone.objects.prefetch_related("tanks").all()
    return render(
        request,
        "water/home.html",
        {
            "zones": zones,
        },
    )


def area_detail(request, tank_id):
    """Public tank status page (full 7-day chart arrives in Step 7)."""
    tank = get_object_or_404(Tank.objects.select_related("zone"), pk=tank_id, active=True)
    latest = tank.readings.order_by("-time").first()
    status = get_tank_status(latest.level_percent) if latest else "No data"
    windows = tank.supply_windows.all()
    return render(
        request,
        "water/area_detail.html",
        {
            "tank": tank,
            "latest": latest,
            "status": status,
            "windows": windows,
        },
    )


def report_complaint(request):
    """Public complaint form placeholder (full workflow arrives in Step 5)."""
    return render(request, "water/report.html")


def track_complaint(request):
    """Public complaint tracking placeholder (full workflow arrives in Step 5)."""
    return render(request, "water/track.html")


SIX_RESERVOIRS = [
    "Osman Sagar",
    "Himayat Sagar",
    "Singur",
    "Manjeera",
    "Akkampally",
    "Yellampally",
]


def sources_view(request):
    """Public source reservoir view showing latest reading per reservoir or 'No data'."""
    cards = []
    has_any = False
    for name in SIX_RESERVOIRS:
        latest = SourceReading.objects.filter(reservoir=name).order_by("-date").first()
        if latest:
            has_any = True
            percent_full = calculate_source_percent_full(latest.storage_tmc, latest.capacity_tmc)
            days_of_water = calculate_source_days_of_water(latest.storage_tmc, latest.drawl_mld)
        else:
            percent_full = None
            days_of_water = None
        cards.append(
            {
                "name": name,
                "reading": latest,
                "percent_full": percent_full,
                "days_of_water": days_of_water,
            }
        )

    history = SourceReading.objects.filter(reservoir__in=SIX_RESERVOIRS).order_by("-date", "reservoir")[:60]
    return render(
        request,
        "water/sources.html",
        {
            "has_any": has_any,
            "cards": cards,
            "readings": history,
        },
    )


def staff_login(request):
    """Staff login page. Redirects each role to its own dashboard."""
    if request.user.is_authenticated:
        return redirect(get_dashboard_url_for_user(request.user))

    form = AuthenticationForm(request, data=request.POST or None)
    error_message = None

    if request.method == "POST":
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(get_dashboard_url_for_user(user))
        else:
            error_message = "Invalid username or password."

    return render(
        request,
        "water/login.html",
        {
            "form": form,
            "error_message": error_message,
            "next": request.GET.get("next", ""),
        },
    )


@require_POST
def staff_logout(request):
    """Log out using POST so CSRF protection always applies."""
    logout(request)
    return redirect("/")


@role_required("admin")
def admin_control(request):
    """Admin city overview with fault switch controls and alert evaluator."""
    zones = Zone.objects.prefetch_related("tanks").all()
    counts = {
        "zones": zones.count(),
        "tanks": Tank.objects.filter(active=True).count(),
        "readings": TankReading.objects.count(),
        "staff": Profile.objects.count(),
        "open_alerts": Alert.objects.filter(status__in=["open", "assigned"]).count(),
        "open_complaints": Complaint.objects.exclude(status__in=["closed", "rejected"]).count(),
        "open_jobs": Job.objects.exclude(status="done").count(),
    }
    recent_alerts = Alert.objects.select_related("tank", "tank__zone").order_by("-created")[:15]
    return render(
        request,
        "water/control.html",
        {
            "zones": zones,
            "counts": counts,
            "fault_choices": Tank.FaultType.choices,
            "recent_alerts": recent_alerts,
        },
    )


@require_POST
@role_required("admin")
def set_tank_fault(request, tank_id):
    """Toggle a demo fault switch on one tank and write an ActivityLog entry."""
    tank = get_object_or_404(Tank, pk=tank_id)
    new_fault = request.POST.get("active_fault", "").strip()
    valid_faults = {choice[0] for choice in Tank.FaultType.choices}
    if new_fault not in valid_faults:
        messages.error(request, "Invalid fault option.")
        return redirect("control")

    old_fault = tank.active_fault
    if old_fault != new_fault:
        tank.active_fault = new_fault
        tank.save(update_fields=["active_fault"])
        log_activity(
            request.user,
            "set_tank_fault",
            tank,
            old_value=old_fault,
            new_value=new_fault,
        )
        messages.success(
            request,
            f"Updated demo fault for {tank.name}: {tank.get_active_fault_display()}.",
        )
    else:
        messages.info(request, f"No change for {tank.name} (already {tank.get_active_fault_display()}).")
    return redirect("control")


@require_POST
@role_required("admin")
def run_alert_check(request):
    """Manually trigger the alert/wastage evaluation rules from the Admin overview."""
    created = evaluate_alerts_for_all_tanks()
    log_activity(
        request.user,
        "evaluate_alerts",
        "All active tanks",
        new_value=f"{len(created)} new alert(s)",
    )
    messages.success(request, f"Alert check complete: {len(created)} new alert(s) created.")
    return redirect("control")


@role_required("officer", "admin")
def officer_dashboard(request):
    """Zone dashboard with tank status cards, alerts, complaints, and Chart.js summary."""
    profile = get_user_profile(request.user)
    setting = get_settings()

    if profile.role == "officer":
        tanks_qs = Tank.objects.select_related("zone").filter(zone=profile.zone, active=True)
        zone_title = profile.zone.name
    else:
        tanks_qs = Tank.objects.select_related("zone").filter(active=True)
        zone_title = "All zones"

    summaries = [get_tank_summary(tank, setting=setting) for tank in tanks_qs]
    status_counts = {"Normal": 0, "Warning": 0, "Critical": 0, "No data": 0}
    for s in summaries:
        status_counts[s["status"]] = status_counts.get(s["status"], 0) + 1

    alerts = (
        Alert.objects.filter(tank__in=tanks_qs, status__in=["open", "assigned"])
        .select_related("tank")
        .order_by("-created")[:10]
    )
    complaints = (
        Complaint.objects.filter(tank__in=tanks_qs)
        .exclude(status__in=["closed", "rejected"])
        .select_related("tank")
        .order_by("-created")[:10]
    )

    chart_data = {
        "labels": ["Normal", "Warning", "Critical", "No data"],
        "counts": [
            status_counts["Normal"],
            status_counts["Warning"],
            status_counts["Critical"],
            status_counts["No data"],
        ],
    }

    return render(
        request,
        "water/officer.html",
        {
            "zone_title": zone_title,
            "summaries": summaries,
            "status_counts": {
                "normal": status_counts["Normal"],
                "warning": status_counts["Warning"],
                "critical": status_counts["Critical"],
                "no_data": status_counts["No data"],
            },
            "chart_data": chart_data,
            "alerts": alerts,
            "complaints": complaints,
            "is_admin": profile.role == "admin",
        },
    )


@role_required("officer", "admin")
def tank_detail(request, tank_id):
    """Tank detail view with SQLite metrics and Chart.js level + inflow/outflow graphs."""
    tank = get_object_or_404(Tank.objects.select_related("zone"), pk=tank_id)
    if not user_can_access_tank(request.user, tank):
        return render(
            request,
            "water/access_denied.html",
            {
                "reason": f"You do not have permission to view tanks in {tank.zone.name}.",
            },
            status=403,
        )

    range_param = request.GET.get("range", "24h")
    hours = 168 if range_param == "7d" else 24
    if range_param not in ("24h", "7d"):
        range_param = "24h"

    latest = tank.readings.order_by("-time").first()
    status = get_tank_status(latest.level_percent) if latest else "No data"
    windows = tank.supply_windows.all()
    chart_series = get_tank_chart_series(tank, hours=hours)

    return render(
        request,
        "water/tank_detail.html",
        {
            "tank": tank,
            "latest": latest,
            "status": status,
            "windows": windows,
            "range_param": range_param,
            "chart_series": chart_series,
        },
    )


@role_required("technician")
def technician_jobs(request):
    """Phone-first technician job list (Step 1: shows only the logged-in technician's jobs)."""
    jobs = (
        Job.objects.filter(technician=request.user)
        .select_related("alert__tank", "complaint__tank")
        .order_by("due", "-created")
    )
    return render(
        request,
        "water/jobs.html",
        {
            "jobs": jobs,
        },
    )
