from django.urls import path

from . import views

urlpatterns = [
    # Public citizen pages
    path("", views.home, name="home"),
    path("area/<int:tank_id>/", views.area_detail, name="area_detail"),
    path("report/", views.report_complaint, name="report"),
    path("track/", views.track_complaint, name="track"),
    path("track/confirm/", views.track_confirm, name="track_confirm"),
    path("sources/", views.sources_view, name="sources"),
    # Staff authentication
    path("login/", views.staff_login, name="login"),
    path("logout/", views.staff_logout, name="logout"),
    # Role-protected dashboards
    path("control/", views.admin_control, name="control"),
    path("control/fault/<int:tank_id>/", views.set_tank_fault, name="set_tank_fault"),
    path("control/evaluate-alerts/", views.run_alert_check, name="run_alert_check"),
    path("officer/", views.officer_dashboard, name="officer"),
    path("officer/complaints/<int:complaint_id>/action/", views.officer_complaint_action, name="officer_complaint_action"),
    path("officer/complaints/<int:complaint_id>/assign/", views.officer_assign_complaint, name="officer_assign_complaint"),
    path("officer/alerts/<int:alert_id>/assign/", views.officer_assign_alert, name="officer_assign_alert"),
    path("officer/alerts/<int:alert_id>/dismiss/", views.officer_dismiss_alert, name="officer_dismiss_alert"),
    path("tanks/<int:tank_id>/", views.tank_detail, name="tank_detail"),
    path("jobs/", views.technician_jobs, name="jobs"),
    path("jobs/<int:job_id>/update/", views.technician_update_job, name="technician_update_job"),
]
