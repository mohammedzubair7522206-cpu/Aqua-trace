from django.urls import path

from . import views

urlpatterns = [
    # Public citizen pages
    path("", views.home, name="home"),
    path("area/<int:tank_id>/", views.area_detail, name="area_detail"),
    path("report/", views.report_complaint, name="report"),
    path("track/", views.track_complaint, name="track"),
    path("sources/", views.sources_view, name="sources"),
    # Staff authentication
    path("login/", views.staff_login, name="login"),
    path("logout/", views.staff_logout, name="logout"),
    # Role-protected dashboards
    path("control/", views.admin_control, name="control"),
    path("control/fault/<int:tank_id>/", views.set_tank_fault, name="set_tank_fault"),
    path("control/evaluate-alerts/", views.run_alert_check, name="run_alert_check"),
    path("officer/", views.officer_dashboard, name="officer"),
    path("tanks/<int:tank_id>/", views.tank_detail, name="tank_detail"),
    path("jobs/", views.technician_jobs, name="jobs"),
]
