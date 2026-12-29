"""Views for AquaTrace Step 1: foundation, authentication, and role access."""
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Alert, Complaint, Job, Profile, SourceReading, Tank, TankReading, Zone
from .permissions import role_required, user_can_access_tank
from .services import get_dashboard_url_for_user, get_tank_status, get_user_profile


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


def sources_view(request):
    """Public source reservoir view showing 'No data' until real CSV is imported."""
    readings = SourceReading.objects.all()[:60]
    return render(
        request,
        "water/sources.html",
        {
            "readings": readings,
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
    """Admin city overview (Step 1: live counts from database; graphs in Step 6)."""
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
    return render(
        request,
        "water/control.html",
        {
            "zones": zones,
            "counts": counts,
        },
    )


@role_required("officer", "admin")
def officer_dashboard(request):
    """Zone dashboard. Officers see only their assigned zone; Admins see all."""
    profile = get_user_profile(request.user)
    if profile.role == "officer":
        tanks = Tank.objects.select_related("zone").filter(zone=profile.zone, active=True)
        zone_title = profile.zone.name
    else:
        tanks = Tank.objects.select_related("zone").filter(active=True)
        zone_title = "All zones"

    return render(
        request,
        "water/officer.html",
        {
            "zone_title": zone_title,
            "tanks": tanks,
            "is_admin": profile.role == "admin",
        },
    )


@role_required("officer", "admin")
def tank_detail(request, tank_id):
    """Tank detail view. Officers attempting another zone get HTTP 403."""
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

    latest = tank.readings.order_by("-time").first()
    status = get_tank_status(latest.level_percent) if latest else "No data"
    windows = tank.supply_windows.all()
    return render(
        request,
        "water/tank_detail.html",
        {
            "tank": tank,
            "latest": latest,
            "status": status,
            "windows": windows,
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
