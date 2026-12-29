"""Views for AquaTrace Step 1: foundation, authentication, and role access."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Alert, Complaint, Job, Profile, SourceReading, Tank, TankReading, Zone
from .permissions import role_required, user_can_access_tank
from .services import (
    calculate_source_days_of_water,
    calculate_source_percent_full,
    evaluate_alerts_for_all_tanks,
    generate_complaint_code,
    get_admin_city_charts,
    get_complaint_priority_and_due,
    get_dashboard_url_for_user,
    get_next_supply_window,
    get_settings,
    get_tank_chart_series,
    get_tank_predictions,
    get_tank_status,
    get_tank_summary,
    get_user_profile,
    log_activity,
    normalize_phone,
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
    """Public citizen tank status page with 7-day level graph and next supply window.

    Never exposes internal alerts, fault switches, staff details, or complaint data.
    """
    tank = get_object_or_404(Tank.objects.select_related("zone"), pk=tank_id, active=True)
    latest = tank.readings.order_by("-time").first()
    status = get_tank_status(latest.level_percent) if latest else "No data"
    windows = tank.supply_windows.all()
    next_supply = get_next_supply_window(tank)
    chart_series = get_tank_chart_series(tank, hours=168)
    return render(
        request,
        "water/area_detail.html",
        {
            "tank": tank,
            "latest": latest,
            "status": status,
            "windows": windows,
            "next_supply": next_supply,
            "chart_series": {
                "labels": chart_series["labels"],
                "levels": chart_series["levels"],
            },
        },
    )


def report_complaint(request):
    """Public complaint submission form (no login required, labeled Demo)."""
    tanks = Tank.objects.select_related("zone").filter(active=True)
    created_complaint = None
    error_message = None

    if request.method == "POST":
        tank_id = request.POST.get("tank", "").strip()
        category = request.POST.get("category", "").strip()
        description = request.POST.get("description", "").strip()
        address = request.POST.get("address", "").strip()
        citizen_name = request.POST.get("citizen_name", "").strip()
        phone = normalize_phone(request.POST.get("phone", ""))

        valid_categories = {c[0] for c in Complaint.Category.choices}
        tank = Tank.objects.filter(pk=tank_id, active=True).first() if tank_id.isdigit() else None

        if not tank:
            error_message = "Please choose a valid tank area."
        elif category not in valid_categories:
            error_message = "Please choose a valid issue category."
        elif not description or not address or not citizen_name:
            error_message = "Please fill in your name, address, and description."
        elif len(phone) < 10:
            error_message = "Please enter a valid 10-digit phone number (used to track your complaint)."
        else:
            now = timezone.now()
            priority, due = get_complaint_priority_and_due(category, created_at=now)
            created_complaint = Complaint.objects.create(
                code=generate_complaint_code(),
                tank=tank,
                category=category,
                description=description,
                address=address,
                citizen_name=citizen_name,
                phone=phone,
                priority=priority,
                status=Complaint.Status.NEW,
                created=now,
                due=due,
            )

    return render(
        request,
        "water/report.html",
        {
            "tanks": tanks,
            "categories": Complaint.Category.choices,
            "created_complaint": created_complaint,
            "error_message": error_message,
        },
    )


def track_complaint(request):
    """Public complaint lookup using BOTH complaint ID and phone number.

    Never shows staff names, internal notes, or other citizens' details.
    """
    complaint = None
    error_message = None
    code_input = (request.GET.get("code") or request.POST.get("code") or "").strip().upper()
    phone_input = normalize_phone(request.GET.get("phone") or request.POST.get("phone") or "")

    if code_input or phone_input:
        if not code_input or not phone_input:
            error_message = "Enter both your complaint ID (e.g. AQ-000001) and phone number."
        else:
            candidate = Complaint.objects.select_related("tank", "tank__zone").filter(code__iexact=code_input).first()
            if candidate and normalize_phone(candidate.phone) == phone_input:
                complaint = candidate
            else:
                error_message = "No matching complaint found for that ID and phone number."

    return render(
        request,
        "water/track.html",
        {
            "complaint": complaint,
            "code_input": code_input,
            "phone_input": phone_input,
            "error_message": error_message,
        },
    )


@require_POST
def track_confirm(request):
    """Citizen confirms a verified fix (Closed) or reopens it (Reopened)."""
    code = request.POST.get("code", "").strip().upper()
    phone = normalize_phone(request.POST.get("phone", ""))
    decision = request.POST.get("decision", "").strip()

    complaint = Complaint.objects.filter(code__iexact=code).first()
    if not complaint or normalize_phone(complaint.phone) != phone:
        messages.error(request, "Invalid complaint ID or phone number.")
        return redirect("track")

    if complaint.status != Complaint.Status.FIX_VERIFIED:
        messages.error(request, "This complaint is not waiting for confirmation.")
        return redirect(f"/track/?code={complaint.code}&phone={phone}")

    if decision == "confirm":
        complaint.status = Complaint.Status.CLOSED
        complaint.save(update_fields=["status"])
        log_activity(None, "citizen_confirm_close", complaint.code, old_value="fix_verified", new_value="closed")
        messages.success(request, f"Thank you. Complaint {complaint.code} is now closed.")
    elif decision == "reopen":
        complaint.status = Complaint.Status.REOPENED
        complaint.fix_verified_at = None
        complaint.save(update_fields=["status", "fix_verified_at"])
        log_activity(None, "citizen_reopen", complaint.code, old_value="fix_verified", new_value="reopened")
        messages.warning(request, f"Complaint {complaint.code} has been reopened for further action.")
    else:
        messages.error(request, "Unknown confirmation choice.")

    return redirect(f"/track/?code={complaint.code}&phone={phone}")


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
    """Admin city overview with overdue work, fault switches, and Chart.js city graphs."""
    zones = Zone.objects.prefetch_related("tanks").all()
    now = timezone.now()
    overdue_complaints = (
        Complaint.objects.exclude(status__in=["closed", "rejected"])
        .filter(due__lt=now)
        .select_related("tank", "tank__zone")
        .order_by("due")
    )
    overdue_jobs = (
        Job.objects.exclude(status="done")
        .filter(due__lt=now)
        .select_related("technician", "complaint__tank", "alert__tank")
        .order_by("due")
    )
    counts = {
        "zones": zones.count(),
        "tanks": Tank.objects.filter(active=True).count(),
        "readings": TankReading.objects.count(),
        "staff": Profile.objects.count(),
        "open_alerts": Alert.objects.filter(status__in=["open", "assigned"]).count(),
        "open_complaints": Complaint.objects.exclude(status__in=["closed", "rejected"]).count(),
        "open_jobs": Job.objects.exclude(status="done").count(),
        "overdue_total": overdue_complaints.count() + overdue_jobs.count(),
    }
    recent_alerts = Alert.objects.select_related("tank", "tank__zone").order_by("-created")[:15]
    city_charts = get_admin_city_charts()
    return render(
        request,
        "water/control.html",
        {
            "zones": zones,
            "counts": counts,
            "fault_choices": Tank.FaultType.choices,
            "recent_alerts": recent_alerts,
            "overdue_complaints": overdue_complaints,
            "overdue_jobs": overdue_jobs,
            "city_charts": city_charts,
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
        technicians = (
            get_user_model()
            .objects.filter(profile__role=Profile.Role.TECHNICIAN, profile__zone=profile.zone)
            .select_related("profile")
        )
        zone_title = profile.zone.name
    else:
        tanks_qs = Tank.objects.select_related("zone").filter(active=True)
        technicians = (
            get_user_model()
            .objects.filter(profile__role=Profile.Role.TECHNICIAN)
            .select_related("profile", "profile__zone")
        )
        zone_title = "All zones"

    summaries = [get_tank_summary(tank, setting=setting) for tank in tanks_qs]
    status_counts = {"Normal": 0, "Warning": 0, "Critical": 0, "No data": 0}
    for s in summaries:
        status_counts[s["status"]] = status_counts.get(s["status"], 0) + 1

    alerts = (
        Alert.objects.filter(tank__in=tanks_qs, status__in=["open", "assigned"])
        .select_related("tank", "tank__zone")
        .order_by("-created")
    )
    complaints = (
        Complaint.objects.filter(tank__in=tanks_qs)
        .exclude(status__in=["closed", "rejected"])
        .select_related("tank", "tank__zone")
        .order_by("-created")
    )

    now = timezone.now()
    no_reply_cutoff = now - timedelta(hours=48)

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
            "technicians": technicians,
            "no_reply_cutoff": no_reply_cutoff,
            "is_admin": profile.role == "admin",
        },
    )


@require_POST
@role_required("officer", "admin")
def officer_complaint_action(request, complaint_id):
    """Officer/Admin transitions for complaints: verify, reject, verify_fix, close_no_reply."""
    complaint = get_object_or_404(Complaint.objects.select_related("tank", "tank__zone"), pk=complaint_id)
    if not user_can_access_tank(request.user, complaint.tank):
        return render(request, "water/access_denied.html", {"reason": "Different zone."}, status=403)

    action = request.POST.get("action", "").strip()
    reason = request.POST.get("reason", "").strip()
    old_status = complaint.status

    if action == "verify" and complaint.status == Complaint.Status.NEW:
        complaint.status = Complaint.Status.VERIFIED
        complaint.save(update_fields=["status"])
        log_activity(request.user, "verify_complaint", complaint.code, old_status, complaint.status)
        messages.success(request, f"Complaint {complaint.code} verified.")
    elif action == "reject" and complaint.status == Complaint.Status.NEW:
        if not reason:
            messages.error(request, "Please provide a reason to reject a complaint.")
            return redirect("officer")
        complaint.status = Complaint.Status.REJECTED
        complaint.reject_reason = reason
        complaint.save(update_fields=["status", "reject_reason"])
        log_activity(request.user, "reject_complaint", complaint.code, old_status, f"rejected: {reason}")
        messages.warning(request, f"Complaint {complaint.code} rejected.")
    elif action == "verify_fix" and complaint.status == Complaint.Status.FIXED:
        complaint.status = Complaint.Status.FIX_VERIFIED
        complaint.fix_verified_at = timezone.now()
        complaint.save(update_fields=["status", "fix_verified_at"])
        log_activity(request.user, "verify_fix", complaint.code, old_status, complaint.status)
        messages.success(request, f"Fix verified for {complaint.code}. Waiting for citizen confirmation.")
    elif action == "close_no_reply" and complaint.status == Complaint.Status.FIX_VERIFIED:
        if complaint.fix_verified_at and timezone.now() - complaint.fix_verified_at >= timedelta(hours=48):
            complaint.status = Complaint.Status.CLOSED
            complaint.save(update_fields=["status"])
            log_activity(request.user, "close_no_reply", complaint.code, old_status, "closed")
            messages.success(request, f"Complaint {complaint.code} closed (48h passed without citizen reply).")
        else:
            messages.error(request, "Cannot close yet — 48 hours have not passed since fix verification.")
    else:
        messages.error(request, f"Action '{action}' is not allowed while complaint is {complaint.get_status_display()}.")

    return redirect("officer")


@require_POST
@role_required("officer", "admin")
def officer_assign_complaint(request, complaint_id):
    """Assign a verified or reopened complaint to a Field Technician in the same zone."""
    complaint = get_object_or_404(Complaint.objects.select_related("tank", "tank__zone"), pk=complaint_id)
    if not user_can_access_tank(request.user, complaint.tank):
        return render(request, "water/access_denied.html", {"reason": "Different zone."}, status=403)

    if complaint.status not in (Complaint.Status.VERIFIED, Complaint.Status.REOPENED):
        messages.error(request, "Only Verified or Reopened complaints can be assigned.")
        return redirect("officer")

    tech_id = request.POST.get("technician", "").strip()
    instructions = request.POST.get("instructions", "").strip() or f"Resolve complaint {complaint.code}: {complaint.get_category_display()}."
    tech = get_user_model().objects.filter(pk=tech_id, profile__role=Profile.Role.TECHNICIAN).select_related("profile").first()
    if not tech or tech.profile.zone_id != complaint.tank.zone_id:
        messages.error(request, "Choose a technician assigned to this tank's zone.")
        return redirect("officer")

    Job.objects.create(
        complaint=complaint,
        technician=tech,
        instructions=instructions,
        status=Job.Status.ASSIGNED,
        assigned_by=request.user,
        due=complaint.due,
    )
    old_status = complaint.status
    complaint.status = Complaint.Status.ASSIGNED
    complaint.save(update_fields=["status"])
    log_activity(request.user, "assign_complaint_job", complaint.code, old_status, f"assigned to {tech.username}")
    messages.success(request, f"Assigned {complaint.code} to {tech.username}.")
    return redirect("officer")


@require_POST
@role_required("officer", "admin")
def officer_assign_alert(request, alert_id):
    """Assign an open alert to a Field Technician in the same zone."""
    alert = get_object_or_404(Alert.objects.select_related("tank", "tank__zone"), pk=alert_id)
    if not user_can_access_tank(request.user, alert.tank):
        return render(request, "water/access_denied.html", {"reason": "Different zone."}, status=403)

    if alert.status != Alert.Status.OPEN:
        messages.error(request, "Only Open alerts can be assigned.")
        return redirect("officer")

    tech_id = request.POST.get("technician", "").strip()
    instructions = request.POST.get("instructions", "").strip() or f"{alert.get_type_display()}: {alert.suggested_action}"
    tech = get_user_model().objects.filter(pk=tech_id, profile__role=Profile.Role.TECHNICIAN).select_related("profile").first()
    if not tech or tech.profile.zone_id != alert.tank.zone_id:
        messages.error(request, "Choose a technician assigned to this tank's zone.")
        return redirect("officer")

    setting = get_settings()
    Job.objects.create(
        alert=alert,
        technician=tech,
        instructions=instructions,
        status=Job.Status.ASSIGNED,
        assigned_by=request.user,
        due=timezone.now() + timedelta(hours=setting.urgent_sla_hours),
    )
    alert.status = Alert.Status.ASSIGNED
    alert.save(update_fields=["status"])
    log_activity(request.user, "assign_alert_job", f"Alert #{alert.id}", "open", f"assigned to {tech.username}")
    messages.success(request, f"Assigned alert on {alert.tank.name} to {tech.username}.")
    return redirect("officer")


@require_POST
@role_required("officer", "admin")
def officer_dismiss_alert(request, alert_id):
    """Dismiss an open alert with a required reason."""
    alert = get_object_or_404(Alert.objects.select_related("tank", "tank__zone"), pk=alert_id)
    if not user_can_access_tank(request.user, alert.tank):
        return render(request, "water/access_denied.html", {"reason": "Different zone."}, status=403)

    reason = request.POST.get("reason", "").strip()
    if not reason:
        messages.error(request, "Please provide a reason to dismiss an alert.")
        return redirect("officer")

    old_status = alert.status
    alert.status = Alert.Status.DISMISSED
    alert.dismiss_reason = reason
    alert.resolved = timezone.now()
    alert.save(update_fields=["status", "dismiss_reason", "resolved"])
    log_activity(request.user, "dismiss_alert", f"Alert #{alert.id}", old_status, f"dismissed: {reason}")
    messages.info(request, f"Dismissed alert on {alert.tank.name}.")
    return redirect("officer")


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
    predictions = get_tank_predictions(tank)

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
            "predictions": predictions,
        },
    )


@role_required("technician")
def technician_jobs(request):
    """Phone-first technician job list showing only the logged-in technician's jobs."""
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


@require_POST
@role_required("technician")
def technician_update_job(request, job_id):
    """Technician moves ONLY their own job: Assigned -> In progress -> Done.

    - Starting/completing a job updates the linked complaint status automatically.
    - Completing an alert job switches off that tank's demo fault switch and resolves the alert.
    """
    job = get_object_or_404(
        Job.objects.select_related("alert__tank", "complaint__tank"),
        pk=job_id,
    )
    if job.technician_id != request.user.id:
        return render(
            request,
            "water/access_denied.html",
            {"reason": "You can only update jobs assigned to you."},
            status=403,
        )

    action = request.POST.get("action", "").strip()
    result_note = request.POST.get("result_note", "").strip()

    if action == "start" and job.status == Job.Status.ASSIGNED:
        job.status = Job.Status.IN_PROGRESS
        job.save(update_fields=["status"])
        if job.complaint_id and job.complaint.status == Complaint.Status.ASSIGNED:
            job.complaint.status = Complaint.Status.IN_PROGRESS
            job.complaint.save(update_fields=["status"])
        log_activity(request.user, "start_job", f"Job #{job.id}", "assigned", "in_progress")
        messages.success(request, f"Job #{job.id} marked In progress.")
    elif action == "complete" and job.status in (Job.Status.ASSIGNED, Job.Status.IN_PROGRESS):
        if not result_note:
            messages.error(request, "Please record a short result note before marking the job Done.")
            return redirect("jobs")
        old_status = job.status
        job.status = Job.Status.DONE
        job.result_note = result_note
        job.completed = timezone.now()
        job.save(update_fields=["status", "result_note", "completed"])

        if job.complaint_id:
            job.complaint.status = Complaint.Status.FIXED
            job.complaint.resolution_note = result_note
            job.complaint.save(update_fields=["status", "resolution_note"])

        if job.alert_id:
            job.alert.status = Alert.Status.RESOLVED
            job.alert.resolved = timezone.now()
            job.alert.save(update_fields=["status", "resolved"])
            # Rule from specification: completing a job for an alert turns off that tank's fault.
            tank = job.alert.tank
            if tank.active_fault != Tank.FaultType.NONE:
                old_fault = tank.active_fault
                tank.active_fault = Tank.FaultType.NONE
                tank.save(update_fields=["active_fault"])
                log_activity(request.user, "clear_tank_fault", tank, old_fault, "none")

        log_activity(request.user, "complete_job", f"Job #{job.id}", old_status, "done")
        messages.success(request, f"Job #{job.id} completed.")
    else:
        messages.error(request, "That action is not allowed for this job's current status.")

    return redirect("jobs")
