"""Django Admin registration for AquaTrace models."""
from django.contrib import admin

from .models import (
    ActivityLog,
    Alert,
    Complaint,
    Job,
    Profile,
    Setting,
    SourceReading,
    SupplyWindow,
    Tank,
    TankReading,
    Zone,
)


@admin.register(Zone)
class ZoneAdmin(admin.ModelAdmin):
    list_display = ("name", "in_shortage_plan")
    search_fields = ("name",)


@admin.register(Tank)
class TankAdmin(admin.ModelAdmin):
    list_display = ("name", "zone", "type", "capacity_ml", "people_served", "verified", "active", "active_fault")
    list_filter = ("zone", "type", "verified", "active", "active_fault")
    search_fields = ("name",)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "zone", "phone")
    list_filter = ("role", "zone")
    search_fields = ("user__username", "phone")


@admin.register(SupplyWindow)
class SupplyWindowAdmin(admin.ModelAdmin):
    list_display = ("tank", "start_time", "end_time")
    list_filter = ("tank__zone",)


@admin.register(TankReading)
class TankReadingAdmin(admin.ModelAdmin):
    list_display = ("tank", "time", "level_percent", "volume_litres", "inflow_litres", "outflow_litres", "origin")
    list_filter = ("origin", "tank__zone", "tank")
    date_hierarchy = "time"


@admin.register(SourceReading)
class SourceReadingAdmin(admin.ModelAdmin):
    list_display = ("reservoir", "date", "storage_tmc", "capacity_tmc", "drawl_mld", "origin")
    list_filter = ("reservoir", "origin")
    date_hierarchy = "date"


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ("tank", "type", "severity", "status", "created", "resolved")
    list_filter = ("type", "severity", "status", "tank__zone")


@admin.register(Complaint)
class ComplaintAdmin(admin.ModelAdmin):
    list_display = ("code", "tank", "category", "priority", "status", "created", "due")
    list_filter = ("category", "priority", "status", "tank__zone")
    search_fields = ("code", "address", "citizen_name")


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("id", "technician", "status", "complaint", "alert", "due", "completed")
    list_filter = ("status", "technician")


@admin.register(Setting)
class SettingAdmin(admin.ModelAdmin):
    list_display = (
        "litres_per_person",
        "low_water_warning_pct",
        "low_water_critical_pct",
        "overflow_pct",
        "leak_loss_pct",
        "overuse_pct",
        "urgent_sla_hours",
        "standard_sla_hours",
    )


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ("time", "user", "action", "object_repr")
    list_filter = ("action",)
    readonly_fields = ("time", "user", "action", "object_repr", "old_value", "new_value")
