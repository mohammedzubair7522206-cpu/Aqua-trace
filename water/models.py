"""Database models for AquaTrace Hyderabad.

All water volumes are stored in litres (1 ML = 1,000,000 litres).
All timestamps use Django timezone-aware datetimes (displayed in Asia/Kolkata).
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Zone(models.Model):
    name = models.CharField(max_length=100, unique=True)
    in_shortage_plan = models.BooleanField(
        default=False,
        help_text="Whether this zone is listed wholly or partly in the HMWSSB shortage plan.",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Tank(models.Model):
    class TankType(models.TextChoices):
        GLSR = "GLSR", "GLSR (Ground-Level Service Reservoir)"
        ELSR = "ELSR", "ELSR (Elevated-Level Service Reservoir)"

    class FaultType(models.TextChoices):
        NONE = "none", "None (normal operation)"
        OVERFLOW = "overflow", "Overflow (inflow 3x normal)"
        LEAK = "leak", "Leak (10% inflow lost)"
        OFF_HOURS = "off_hours", "Off-hours flow (2% demand outside window)"
        NO_SUPPLY = "no_supply", "No supply (inflow zero)"

    name = models.CharField(max_length=150)
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, related_name="tanks")
    type = models.CharField(max_length=10, choices=TankType.choices, default=TankType.GLSR)
    capacity_litres = models.BigIntegerField(
        help_text="Total storage capacity in litres (1 ML = 1,000,000 litres)."
    )
    people_served = models.IntegerField(
        help_text="Assumed population served (capacity_litres * 0.6 / 135, rounded to nearest 100)."
    )
    verified = models.BooleanField(
        default=False,
        help_text="False means 'to be verified' against official HMWSSB records.",
    )
    active = models.BooleanField(default=True)
    active_fault = models.CharField(
        max_length=20,
        choices=FaultType.choices,
        default=FaultType.NONE,
        help_text="Demo fault switch used by the simulator (Step 2 & Step 4).",
    )

    class Meta:
        ordering = ["zone__name", "name"]
        unique_together = [("zone", "name")]

    @property
    def capacity_ml(self):
        return round(self.capacity_litres / 1_000_000, 2)

    def __str__(self):
        return f"{self.name} ({self.zone.name})"


class Profile(models.Model):
    """Stores staff role and assigned zone. Citizens do not need an account."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        OFFICER = "officer", "Monitoring Officer"
        TECHNICIAN = "technician", "Field Technician"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    zone = models.ForeignKey(
        Zone,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="staff_profiles",
        help_text="Leave empty for Admin. Required for Monitoring Officer and Field Technician.",
    )
    phone = models.CharField(max_length=20, blank=True)

    def clean(self):
        # Officers and technicians must belong to a zone; admins oversee all zones.
        if self.role in (self.Role.OFFICER, self.Role.TECHNICIAN) and not self.zone_id:
            raise ValidationError("Officers and Technicians must be assigned to a zone.")
        if self.role == self.Role.ADMIN and self.zone_id:
            raise ValidationError("Admin profile should leave zone empty.")

    def __str__(self):
        zone_label = f" - {self.zone.name}" if self.zone_id else " - All zones"
        return f"{self.user.username} ({self.get_role_display()}{zone_label})"


class SupplyWindow(models.Model):
    """Scheduled daily water supply hours for a tank (Assumed until verified)."""

    tank = models.ForeignKey(Tank, on_delete=models.CASCADE, related_name="supply_windows")
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        ordering = ["tank", "start_time"]
        unique_together = [("tank", "start_time", "end_time")]

    def __str__(self):
        return f"{self.tank.name}: {self.start_time:%H:%M}–{self.end_time:%H:%M}"


class TankReading(models.Model):
    class Origin(models.TextChoices):
        SIMULATED = "simulated", "Simulated"
        MANUAL = "manual", "Manual"
        SENSOR = "sensor", "Sensor"

    tank = models.ForeignKey(Tank, on_delete=models.CASCADE, related_name="readings")
    time = models.DateTimeField(db_index=True)
    volume_litres = models.FloatField()
    level_percent = models.FloatField()
    inflow_litres = models.FloatField(default=0)
    outflow_litres = models.FloatField(default=0)
    origin = models.CharField(max_length=20, choices=Origin.choices, default=Origin.SIMULATED)

    class Meta:
        ordering = ["-time"]
        unique_together = [("tank", "time")]
        indexes = [
            models.Index(fields=["tank", "-time"]),
        ]

    def __str__(self):
        return f"{self.tank.name} @ {self.time:%Y-%m-%d %H:%M} ({self.level_percent:.1f}%)"


class SourceReading(models.Model):
    """Real source reservoir data imported from HMWSSB open data mirror or entered by Admin."""

    reservoir = models.CharField(max_length=100, db_index=True)
    date = models.DateField(db_index=True)
    level = models.FloatField(null=True, blank=True)
    full_level = models.FloatField(null=True, blank=True)
    unit = models.CharField(max_length=20, blank=True, default="ft")
    storage_tmc = models.FloatField(null=True, blank=True)
    capacity_tmc = models.FloatField(null=True, blank=True)
    drawl_mld = models.FloatField(null=True, blank=True)
    origin = models.CharField(max_length=50, default="Real (HMWSSB open data mirror)")
    source_url = models.URLField(blank=True)

    class Meta:
        ordering = ["-date", "reservoir"]
        unique_together = [("reservoir", "date")]

    def __str__(self):
        return f"{self.reservoir} ({self.date})"


class Alert(models.Model):
    class AlertType(models.TextChoices):
        LOW_WATER = "low_water", "Low water"
        OVERFLOW = "overflow", "Overflow risk"
        LEAK = "leak", "Possible tank leak"
        OFF_HOURS = "off_hours", "Off-hours flow"
        OVERUSE = "overuse", "Overuse"

    class Severity(models.TextChoices):
        WARNING = "warning", "Warning"
        CRITICAL = "critical", "Critical"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ASSIGNED = "assigned", "Assigned"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"

    tank = models.ForeignKey(Tank, on_delete=models.CASCADE, related_name="alerts")
    type = models.CharField(max_length=20, choices=AlertType.choices)
    severity = models.CharField(max_length=20, choices=Severity.choices, default=Severity.WARNING)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    message = models.TextField()
    suggested_action = models.CharField(max_length=255)
    dismiss_reason = models.TextField(blank=True)
    created = models.DateTimeField(default=timezone.now)
    resolved = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.get_type_display()} - {self.tank.name} ({self.get_status_display()})"


class Complaint(models.Model):
    class Category(models.TextChoices):
        NO_WATER = "no_water", "No water"
        LOW_PRESSURE = "low_pressure", "Low pressure"
        LEAKAGE = "leakage", "Leakage"
        TANK_OVERFLOW = "tank_overflow", "Tank overflow"
        WATER_QUALITY = "water_quality", "Water quality"
        UNEXPECTED_INTERRUPTION = "unexpected_interruption", "Unexpected interruption"
        OTHER = "other", "Other"

    class Priority(models.TextChoices):
        HIGH = "high", "High (24h target)"
        NORMAL = "normal", "Normal (48h target)"

    class Status(models.TextChoices):
        NEW = "new", "New"
        VERIFIED = "verified", "Verified"
        ASSIGNED = "assigned", "Assigned"
        IN_PROGRESS = "in_progress", "In progress"
        FIXED = "fixed", "Fixed"
        FIX_VERIFIED = "fix_verified", "Fix verified"
        REOPENED = "reopened", "Reopened"
        CLOSED = "closed", "Closed"
        REJECTED = "rejected", "Rejected"

    code = models.CharField(max_length=20, unique=True, help_text="Format: AQ-000001")
    tank = models.ForeignKey(Tank, on_delete=models.PROTECT, related_name="complaints")
    category = models.CharField(max_length=30, choices=Category.choices)
    description = models.TextField()
    address = models.CharField(max_length=255)
    citizen_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20)
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    reject_reason = models.TextField(blank=True)
    created = models.DateTimeField(default=timezone.now)
    due = models.DateTimeField(null=True, blank=True)
    resolution_note = models.TextField(blank=True)
    fix_verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.code} - {self.get_category_display()} ({self.get_status_display()})"


class Job(models.Model):
    class Status(models.TextChoices):
        ASSIGNED = "assigned", "Assigned"
        IN_PROGRESS = "in_progress", "In progress"
        DONE = "done", "Done"

    alert = models.ForeignKey(
        Alert,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
    )
    complaint = models.ForeignKey(
        Complaint,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
    )
    technician = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_jobs",
    )
    instructions = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ASSIGNED)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs_assigned",
    )
    due = models.DateTimeField(null=True, blank=True)
    result_note = models.TextField(blank=True)
    completed = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        target = self.complaint.code if self.complaint_id else (f"Alert #{self.alert_id}" if self.alert_id else "General")
        return f"Job #{self.pk} ({target}) → {self.technician.username}"


class Setting(models.Model):
    """Editable system thresholds and time limits managed by the Admin."""

    low_water_warning_pct = models.FloatField(default=50.0)
    low_water_critical_pct = models.FloatField(default=20.0)
    overflow_pct = models.FloatField(default=95.0)
    leak_loss_pct = models.FloatField(default=5.0)
    off_hours_pct = models.FloatField(default=1.0)
    overuse_pct = models.FloatField(default=120.0)
    litres_per_person = models.IntegerField(default=135)
    urgent_sla_hours = models.IntegerField(
        default=24,
        help_text="Time limit for No water, Leakage, Tank overflow, Water quality.",
    )
    standard_sla_hours = models.IntegerField(
        default=48,
        help_text="Time limit for Low pressure, Unexpected interruption, Other.",
    )

    class Meta:
        verbose_name = "System setting"
        verbose_name_plural = "System settings"

    def __str__(self):
        return f"AquaTrace Settings ({self.litres_per_person} L/person/day)"


class ActivityLog(models.Model):
    """Audit trail recording who changed what, and when."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="activity_logs",
    )
    action = models.CharField(max_length=100)
    object_repr = models.CharField(max_length=255)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)
    time = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-time"]

    def __str__(self):
        who = self.user.username if self.user_id else "System"
        return f"[{self.time:%Y-%m-%d %H:%M}] {who}: {self.action} {self.object_repr}"
