"""Step 1 tests: seed idempotency, services rules, and role-based access control."""
import json
import os
import tempfile
from datetime import datetime, time, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from water.models import ActivityLog, Alert, Complaint, Job, Profile, SourceReading, SupplyWindow, Tank, TankReading, Zone
from water.services import (
    calculate_forecast_error_pct,
    calculate_hours_to_empty,
    calculate_level_percent,
    calculate_people_served,
    calculate_shortage_risk,
    calculate_source_days_of_water,
    calculate_source_percent_full,
    calculate_weekday_forecast,
    compute_next_reading,
    evaluate_alerts_for_all_tanks,
    evaluate_alerts_for_tank,
    get_next_supply_window,
    get_tank_status,
)

TEST_DEMO_PASSWORD = "TestOnly-StrongPassword-987!"


class Step1FoundationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())

    def test_seed_creates_expected_counts_and_is_idempotent(self):
        self.assertEqual(Zone.objects.count(), 3)
        self.assertEqual(Tank.objects.count(), 10)
        self.assertEqual(SupplyWindow.objects.count(), 20)
        self.assertEqual(Profile.objects.count(), 7)
        self.assertEqual(get_user_model().objects.count(), 7)

        # Running seed a second time must not duplicate records.
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())

        self.assertEqual(Zone.objects.count(), 3)
        self.assertEqual(Tank.objects.count(), 10)
        self.assertEqual(SupplyWindow.objects.count(), 20)
        self.assertEqual(Profile.objects.count(), 7)

    def test_service_calculations(self):
        self.assertAlmostEqual(calculate_level_percent(3_000_000, 6_000_000), 50.0)
        self.assertEqual(get_tank_status(75.0), "Normal")
        self.assertEqual(get_tank_status(50.0), "Warning")
        self.assertEqual(get_tank_status(20.1), "Warning")
        self.assertEqual(get_tank_status(20.0), "Critical")
        self.assertEqual(get_tank_status(0.0), "Critical")
        # 6,000,000 * 0.6 / 135 = 26,666.67 -> rounded to nearest 100 = 26,700
        self.assertEqual(calculate_people_served(6_000_000, 135), 26_700)

    def test_public_pages_accessible_and_show_warning(self):
        tank = Tank.objects.first()
        for url in ["/", f"/area/{tank.id}/", "/report/", "/track/", "/sources/"]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Failed for {url}")
            self.assertContains(resp, "155313")
            self.assertContains(resp, "independent project")

    def test_sources_page_shows_no_data_not_fake_figures(self):
        resp = self.client.get("/sources/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No data")

    def test_anonymous_staff_pages_redirect_to_login(self):
        tank = Tank.objects.first()
        for url in ["/control/", "/officer/", f"/tanks/{tank.id}/", "/jobs/"]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login/", resp["Location"])

    def test_admin_can_access_control_officer_and_all_tanks(self):
        self.client.login(username="admin", password=TEST_DEMO_PASSWORD)
        self.assertEqual(self.client.get("/control/").status_code, 200)
        self.assertEqual(self.client.get("/officer/").status_code, 200)
        for tank in Tank.objects.all():
            self.assertEqual(self.client.get(f"/tanks/{tank.id}/").status_code, 200)
        # Technician-only screen is refused for admin role
        self.assertEqual(self.client.get("/jobs/").status_code, 403)

    def test_officer_can_access_own_zone_only(self):
        self.client.login(username="officer_serilingampally", password=TEST_DEMO_PASSWORD)
        self.assertEqual(self.client.get("/officer/").status_code, 200)
        self.assertEqual(self.client.get("/control/").status_code, 403)
        self.assertEqual(self.client.get("/jobs/").status_code, 403)

        own_tank = Tank.objects.filter(zone__name="Serilingampally").first()
        other_tank = Tank.objects.filter(zone__name="Alwal").first()
        self.assertEqual(self.client.get(f"/tanks/{own_tank.id}/").status_code, 200)
        other_resp = self.client.get(f"/tanks/{other_tank.id}/")
        self.assertEqual(other_resp.status_code, 403)
        self.assertContains(other_resp, "Access denied", status_code=403)

    def test_technician_can_access_jobs_only(self):
        self.client.login(username="tech_alwal", password=TEST_DEMO_PASSWORD)
        self.assertEqual(self.client.get("/jobs/").status_code, 200)
        self.assertEqual(self.client.get("/control/").status_code, 403)
        self.assertEqual(self.client.get("/officer/").status_code, 403)
        tank = Tank.objects.first()
        self.assertEqual(self.client.get(f"/tanks/{tank.id}/").status_code, 403)

    def test_login_redirects_each_role_to_own_dashboard(self):
        cases = [
            ("admin", "/control/"),
            ("officer_quthbullapur", "/officer/"),
            ("tech_serilingampally", "/jobs/"),
        ]
        for username, expected_url in cases:
            self.client.logout()
            resp = self.client.post("/login/", {"username": username, "password": TEST_DEMO_PASSWORD})
            self.assertRedirects(resp, expected_url, fetch_redirect_response=False)


class Step2SimulatorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())

    def test_simulate_is_idempotent_and_covers_all_tanks(self):
        # Run 3 days in tests for speed, and verify running twice creates 0 duplicates.
        call_command("simulate", "--days", "3", "--seed", "42", stdout=StringIO())
        first_count = TankReading.objects.count()
        self.assertGreater(first_count, 0)

        for tank in Tank.objects.all():
            # 3 full days (3 * 96 = 288) plus today's slots so far.
            self.assertGreaterEqual(tank.readings.count(), 3 * 96)

        call_command("simulate", "--days", "3", "--seed", "42", stdout=StringIO())
        second_count = TankReading.objects.count()
        self.assertEqual(first_count, second_count)

    def test_normal_readings_stay_between_20_and_95_percent(self):
        call_command("simulate", "--days", "5", "--seed", "7", stdout=StringIO())
        levels = list(TankReading.objects.values_list("level_percent", flat=True))
        self.assertGreater(len(levels), 0)
        self.assertGreaterEqual(min(levels), 20.0)
        self.assertLessEqual(max(levels), 95.0)

    def test_fault_switches_modify_readings(self):
        tank = Tank.objects.first()
        windows = list(tank.supply_windows.all())
        tz = timezone.get_current_timezone()
        # 10:00 is outside both 06:00-08:00 and 17:00-19:00 supply windows.
        outside_dt = timezone.make_aware(datetime.combine(timezone.localdate(), time(10, 0)), tz)
        start_vol = tank.capacity_litres * 0.75

        tank.active_fault = "none"
        normal = compute_next_reading(tank, outside_dt, start_vol, windows)

        tank.active_fault = "overflow"
        overflow = compute_next_reading(tank, outside_dt, start_vol, windows)
        self.assertAlmostEqual(overflow.inflow_litres, normal.inflow_litres * 3, delta=0.05)

        tank.active_fault = "no_supply"
        no_supply = compute_next_reading(tank, outside_dt, start_vol, windows)
        self.assertEqual(no_supply.inflow_litres, 0.0)

        tank.active_fault = "off_hours"
        off_hours = compute_next_reading(tank, outside_dt, start_vol, windows)
        self.assertGreater(off_hours.outflow_litres, 0.0)

        tank.active_fault = "leak"
        leak = compute_next_reading(tank, outside_dt, start_vol, windows)
        unexplained = leak.inflow_litres - leak.outflow_litres - (leak.volume_litres - start_vol)
        self.assertAlmostEqual(unexplained, leak.inflow_litres * 0.10, delta=1.0)


class Step3OfficerAndSourcesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())
        call_command("simulate", "--days", "2", "--seed", "11", stdout=StringIO())

    def test_officer_dashboard_matches_database_values_and_zone_scope(self):
        self.client.login(username="officer_serilingampally", password=TEST_DEMO_PASSWORD)
        resp = self.client.get("/officer/")
        self.assertEqual(resp.status_code, 200)

        serilingampally_tanks = Tank.objects.filter(zone__name="Serilingampally")
        alwal_tank = Tank.objects.filter(zone__name="Alwal").first()

        for tank in serilingampally_tanks:
            latest = tank.readings.order_by("-time").first()
            self.assertContains(resp, tank.name)
            self.assertContains(resp, f"{latest.level_percent:.2f}%")

        # Another zone's tank must not appear on the officer's dashboard.
        self.assertNotContains(resp, alwal_tank.name)

    def test_tank_detail_chart_json_matches_stored_readings(self):
        tank = Tank.objects.filter(zone__name="Serilingampally").first()
        latest = tank.readings.order_by("-time").first()

        self.client.login(username="officer_serilingampally", password=TEST_DEMO_PASSWORD)
        resp = self.client.get(f"/tanks/{tank.id}/?range=24h")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f"{latest.level_percent:.2f}%")
        self.assertContains(resp, f"{latest.volume_litres:.0f} L")

        content = resp.content.decode("utf-8")
        marker = '<script id="tank-chart-series" type="application/json">'
        self.assertIn(marker, content)
        payload = content.split(marker, 1)[1].split("</script>", 1)[0]
        series = json.loads(payload)

        # Last point in chart series must equal the latest reading in SQLite.
        self.assertGreater(len(series["labels"]), 0)
        self.assertAlmostEqual(series["levels"][-1], round(latest.level_percent, 2), places=2)
        self.assertAlmostEqual(series["inflows"][-1], round(latest.inflow_litres, 1), places=1)
        self.assertAlmostEqual(series["outflows"][-1], round(latest.outflow_litres, 1), places=1)

    def test_source_calculations_use_storage_not_height(self):
        # 2.0 / 4.0 TMC = 50.0%
        self.assertEqual(calculate_source_percent_full(2.0, 4.0), 50.0)
        # 1.0 TMC * 28316.8 / 283.168 MLD = 100.0 days
        self.assertEqual(calculate_source_days_of_water(1.0, 283.168), 100.0)
        self.assertIsNone(calculate_source_percent_full(1.0, 0))
        self.assertIsNone(calculate_source_days_of_water(1.0, 0))

    def test_import_sources_filters_six_reservoirs_and_is_idempotent(self):
        csv_text = (
            "reservoir,date,level,full_level,unit,storage_tmc,capacity_tmc,drawl_mld\n"
            "Osman Sagar,2026-12-28,1780,1790,ft,2.0,4.0,100.0\n"
            "Himayat Sagar,2026-12-28,1750,1763.5,ft,1.5,3.0,50.0\n"
            "Unknown Lake,2026-12-28,100,200,ft,1.0,2.0,10.0\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "reservoirs_daily.csv"
            csv_path.write_text(csv_text, encoding="utf-8")

            out = StringIO()
            call_command("import_sources", str(csv_path), stdout=out)
            self.assertEqual(SourceReading.objects.count(), 2)
            self.assertIn("CSV columns found:", out.getvalue())

            # Running a second time must update, not duplicate.
            call_command("import_sources", str(csv_path), stdout=StringIO())
            self.assertEqual(SourceReading.objects.count(), 2)

        resp = self.client.get("/sources/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Osman Sagar")
        self.assertContains(resp, "50.0%")
        self.assertContains(resp, "rough estimate")
        self.assertNotContains(resp, "Unknown Lake")


class Step4AlertsAndFaultsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())

    def test_normal_simulated_data_raises_no_alerts(self):
        call_command("simulate", "--days", "3", "--seed", "99", stdout=StringIO())
        created = evaluate_alerts_for_all_tanks()
        self.assertEqual(len(created), 0)
        self.assertEqual(Alert.objects.count(), 0)

    def test_low_water_warns_then_escalates_without_duplicate(self):
        tank = Tank.objects.first()
        now = timezone.now()
        TankReading.objects.create(
            tank=tank,
            time=now - timedelta(minutes=15),
            volume_litres=tank.capacity_litres * 0.40,
            level_percent=40.0,
            inflow_litres=1000,
            outflow_litres=1000,
        )
        evaluate_alerts_for_tank(tank)
        self.assertEqual(Alert.objects.filter(tank=tank, type="low_water").count(), 1)
        self.assertEqual(Alert.objects.get(tank=tank, type="low_water").severity, "warning")

        TankReading.objects.create(
            tank=tank,
            time=now,
            volume_litres=tank.capacity_litres * 0.15,
            level_percent=15.0,
            inflow_litres=0,
            outflow_litres=1000,
        )
        evaluate_alerts_for_tank(tank)
        self.assertEqual(Alert.objects.filter(tank=tank, type="low_water").count(), 1)
        self.assertEqual(Alert.objects.get(tank=tank, type="low_water").severity, "critical")

    def test_overflow_and_off_hours_alerts_raise_once(self):
        tank = Tank.objects.first()
        tz = timezone.get_current_timezone()
        # 10:00 is outside both 06:00-08:00 and 17:00-19:00 supply windows.
        outside_dt = timezone.make_aware(datetime.combine(timezone.localdate(), time(10, 0)), tz)
        daily_demand = tank.people_served * 135

        TankReading.objects.create(
            tank=tank,
            time=outside_dt,
            volume_litres=tank.capacity_litres * 0.97,
            level_percent=97.0,
            inflow_litres=daily_demand * 0.05,
            outflow_litres=daily_demand * 0.02,
        )
        evaluate_alerts_for_tank(tank)
        evaluate_alerts_for_tank(tank)
        self.assertEqual(Alert.objects.filter(tank=tank, type="overflow").count(), 1)
        self.assertEqual(Alert.objects.filter(tank=tank, type="off_hours").count(), 1)

    def test_leak_alert_detects_loss_and_skips_when_zero_inflow_or_full(self):
        tank = Tank.objects.first()
        now = timezone.now()
        daily_demand = tank.people_served * 135

        # Case 1: 10% unexplained loss over 24h -> raises leak alert once.
        start_vol = tank.capacity_litres * 0.70
        inflow_total = daily_demand
        TankReading.objects.create(
            tank=tank,
            time=now - timedelta(hours=24),
            volume_litres=start_vol,
            level_percent=70.0,
            inflow_litres=0,
            outflow_litres=0,
        )
        TankReading.objects.create(
            tank=tank,
            time=now,
            volume_litres=start_vol + inflow_total * 0.90,
            level_percent=80.0,
            inflow_litres=inflow_total,
            outflow_litres=0,
        )
        evaluate_alerts_for_tank(tank)
        evaluate_alerts_for_tank(tank)
        self.assertEqual(Alert.objects.filter(tank=tank, type="leak").count(), 1)

        # Case 2: zero inflow should skip leak check.
        Alert.objects.all().delete()
        TankReading.objects.all().delete()
        TankReading.objects.create(
            tank=tank,
            time=now - timedelta(hours=24),
            volume_litres=start_vol,
            level_percent=70.0,
            inflow_litres=0,
            outflow_litres=0,
        )
        TankReading.objects.create(
            tank=tank,
            time=now,
            volume_litres=start_vol - 50000,
            level_percent=65.0,
            inflow_litres=0,
            outflow_litres=0,
        )
        evaluate_alerts_for_tank(tank)
        self.assertEqual(Alert.objects.filter(tank=tank, type="leak").count(), 0)

        # Case 3: tank was full (100%) should skip leak check.
        TankReading.objects.all().delete()
        TankReading.objects.create(
            tank=tank,
            time=now - timedelta(hours=24),
            volume_litres=tank.capacity_litres,
            level_percent=100.0,
            inflow_litres=0,
            outflow_litres=0,
        )
        TankReading.objects.create(
            tank=tank,
            time=now,
            volume_litres=tank.capacity_litres,
            level_percent=100.0,
            inflow_litres=inflow_total,
            outflow_litres=0,
        )
        evaluate_alerts_for_tank(tank)
        self.assertEqual(Alert.objects.filter(tank=tank, type="leak").count(), 0)

    def test_overuse_alert_raises_once(self):
        tank = Tank.objects.first()
        now = timezone.now()
        daily_demand = tank.people_served * 135
        TankReading.objects.create(
            tank=tank,
            time=now - timedelta(hours=12),
            volume_litres=tank.capacity_litres * 0.80,
            level_percent=80.0,
            inflow_litres=daily_demand * 0.5,
            outflow_litres=daily_demand * 0.7,
        )
        TankReading.objects.create(
            tank=tank,
            time=now,
            volume_litres=tank.capacity_litres * 0.70,
            level_percent=70.0,
            inflow_litres=daily_demand * 0.5,
            outflow_litres=daily_demand * 0.7,
        )
        evaluate_alerts_for_tank(tank)
        evaluate_alerts_for_tank(tank)
        self.assertEqual(Alert.objects.filter(tank=tank, type="overuse").count(), 1)

    def test_admin_fault_switch_logs_activity_and_blocks_non_admin(self):
        tank = Tank.objects.first()
        url = f"/control/fault/{tank.id}/"

        self.client.login(username="officer_serilingampally", password=TEST_DEMO_PASSWORD)
        self.assertEqual(self.client.post(url, {"active_fault": "leak"}).status_code, 403)
        self.client.logout()

        self.client.login(username="admin", password=TEST_DEMO_PASSWORD)
        resp = self.client.post(url, {"active_fault": "leak"})
        self.assertRedirects(resp, "/control/")
        tank.refresh_from_db()
        self.assertEqual(tank.active_fault, "leak")
        self.assertTrue(ActivityLog.objects.filter(action="set_tank_fault", new_value="leak").exists())


class Step5ComplaintsAndJobsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())

    def test_complaint_full_workflow_report_to_closed(self):
        tank = Tank.objects.filter(zone__name="Serilingampally").first()
        tech = get_user_model().objects.get(username="tech_serilingampally")

        # 1. Citizen submits complaint (no login)
        resp = self.client.post(
            "/report/",
            {
                "tank": tank.id,
                "category": "no_water",
                "citizen_name": "Demo Citizen",
                "phone": "9876543210",
                "address": "Lane 3, Miyapur",
                "description": "No water since morning",
            },
        )
        self.assertEqual(resp.status_code, 200)
        complaint = Complaint.objects.get()
        self.assertEqual(complaint.code, "AQ-000001")
        self.assertEqual(complaint.status, "new")
        self.assertEqual(complaint.priority, "high")

        # Privacy check: wrong phone cannot track
        bad_track = self.client.get(f"/track/?code={complaint.code}&phone=0000000000")
        self.assertContains(bad_track, "No matching complaint found")

        # 2. Officer verifies and assigns to same-zone technician
        self.client.login(username="officer_serilingampally", password=TEST_DEMO_PASSWORD)
        self.client.post(f"/officer/complaints/{complaint.id}/action/", {"action": "verify"})
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "verified")

        self.client.post(f"/officer/complaints/{complaint.id}/assign/", {"technician": tech.id})
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "assigned")
        job = Job.objects.get(complaint=complaint)
        self.client.logout()

        # 3. Technician starts and completes the job
        self.client.login(username="tech_serilingampally", password=TEST_DEMO_PASSWORD)
        self.client.post(f"/jobs/{job.id}/update/", {"action": "start"})
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "in_progress")

        self.client.post(
            f"/jobs/{job.id}/update/",
            {"action": "complete", "result_note": "Opened main line valve and restored supply."},
        )
        job.refresh_from_db()
        complaint.refresh_from_db()
        self.assertEqual(job.status, "done")
        self.assertEqual(complaint.status, "fixed")
        self.client.logout()

        # 4. Officer verifies fix
        self.client.login(username="officer_serilingampally", password=TEST_DEMO_PASSWORD)
        self.client.post(f"/officer/complaints/{complaint.id}/action/", {"action": "verify_fix"})
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "fix_verified")
        self.client.logout()

        # 5. Citizen confirms on /track/ -> Closed (and never sees staff username)
        track_resp = self.client.get(f"/track/?code={complaint.code}&phone=9876543210")
        self.assertContains(track_resp, "Please confirm the fix")
        self.assertNotContains(track_resp, "tech_serilingampally")

        self.client.post(
            "/track/confirm/",
            {"code": complaint.code, "phone": "9876543210", "decision": "confirm"},
        )
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "closed")

    def test_complaint_can_be_reopened_and_reassigned(self):
        tank = Tank.objects.filter(zone__name="Alwal").first()
        tech = get_user_model().objects.get(username="tech_alwal")
        complaint = Complaint.objects.create(
            code="AQ-000010",
            tank=tank,
            category="low_pressure",
            description="Pressure still weak",
            address="Main Road, Alwal",
            citizen_name="Another Citizen",
            phone="9123456789",
            priority="normal",
            status="fix_verified",
            fix_verified_at=timezone.now(),
        )

        self.client.post(
            "/track/confirm/",
            {"code": complaint.code, "phone": "9123456789", "decision": "reopen"},
        )
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "reopened")

        self.client.login(username="officer_alwal", password=TEST_DEMO_PASSWORD)
        self.client.post(f"/officer/complaints/{complaint.id}/assign/", {"technician": tech.id})
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "assigned")

    def test_officer_can_reject_new_complaint_with_reason(self):
        tank = Tank.objects.filter(zone__name="Quthbullapur").first()
        complaint = Complaint.objects.create(
            code="AQ-000020",
            tank=tank,
            category="other",
            description="Test duplicate",
            address="Chintal",
            citizen_name="Demo",
            phone="9000000001",
            status="new",
        )
        self.client.login(username="officer_quthbullapur", password=TEST_DEMO_PASSWORD)
        self.client.post(
            f"/officer/complaints/{complaint.id}/action/",
            {"action": "reject", "reason": "Duplicate entry"},
        )
        complaint.refresh_from_db()
        self.assertEqual(complaint.status, "rejected")
        self.assertEqual(complaint.reject_reason, "Duplicate entry")

    def test_completing_alert_job_clears_tank_fault_and_blocks_other_tech(self):
        tank = Tank.objects.filter(zone__name="Alwal").first()
        tank.active_fault = "leak"
        tank.save(update_fields=["active_fault"])

        alert = Alert.objects.create(
            tank=tank,
            type="leak",
            severity="critical",
            status="open",
            message="Test leak",
            suggested_action="Inspect tank and meters",
        )
        tech = get_user_model().objects.get(username="tech_alwal")

        self.client.login(username="officer_alwal", password=TEST_DEMO_PASSWORD)
        self.client.post(f"/officer/alerts/{alert.id}/assign/", {"technician": tech.id})
        alert.refresh_from_db()
        self.assertEqual(alert.status, "assigned")
        job = Job.objects.get(alert=alert)
        self.client.logout()

        # Different technician must get HTTP 403
        self.client.login(username="tech_quthbullapur", password=TEST_DEMO_PASSWORD)
        resp = self.client.post(
            f"/jobs/{job.id}/update/",
            {"action": "complete", "result_note": "Trying wrong job"},
        )
        self.assertEqual(resp.status_code, 403)
        self.client.logout()

        # Assigned technician completes job -> alert resolved & tank fault cleared
        self.client.login(username="tech_alwal", password=TEST_DEMO_PASSWORD)
        self.client.post(
            f"/jobs/{job.id}/update/",
            {"action": "complete", "result_note": "Sealed valve leak."},
        )
        alert.refresh_from_db()
        tank.refresh_from_db()
        self.assertEqual(alert.status, "resolved")
        self.assertEqual(tank.active_fault, "none")


class Step6PredictionsAndAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())

    def test_hours_to_empty_hand_calculation_and_not_emptying(self):
        tank = Tank.objects.first()
        now = timezone.now()
        # Each 15-min slot: outflow=3000, inflow=500 -> net outflow per 15m = 2500 L
        # Net outflow per hour = 2500 * 4 = 10,000 L/hr.
        # Stored volume = 50,000 L -> 50,000 / 10,000 = 5.0 hours.
        for i in range(4):
            TankReading.objects.create(
                tank=tank,
                time=now - timedelta(minutes=15 * i),
                volume_litres=50000,
                level_percent=50.0,
                inflow_litres=500,
                outflow_litres=3000,
            )
        hours, text = calculate_hours_to_empty(tank)
        self.assertEqual(hours, 5.0)
        self.assertEqual(text, "5.0 hours")

        # When inflow >= outflow -> "Not emptying"
        TankReading.objects.all().delete()
        TankReading.objects.create(
            tank=tank,
            time=now,
            volume_litres=50000,
            level_percent=50.0,
            inflow_litres=3000,
            outflow_litres=1000,
        )
        hours, text = calculate_hours_to_empty(tank)
        self.assertIsNone(hours)
        self.assertEqual(text, "Not emptying")

    def test_weekday_forecast_and_error_hand_calculation(self):
        tank = Tank.objects.first()
        tz = timezone.get_current_timezone()
        today = timezone.localdate()

        # Target = today. Previous 4 same weekdays had outflows: 1000, 2000, 3000, 4000 -> avg = 2500.0
        for weeks_back, amt in [(1, 1000), (2, 2000), (3, 3000), (4, 4000)]:
            d = today - timedelta(days=7 * weeks_back)
            dt = timezone.make_aware(datetime.combine(d, time(8, 0)), tz)
            TankReading.objects.create(
                tank=tank,
                time=dt,
                volume_litres=100000,
                level_percent=60.0,
                inflow_litres=0,
                outflow_litres=amt,
            )

        forecast = calculate_weekday_forecast(tank, today)
        self.assertEqual(forecast, 2500.0)

        # Add yesterday = 2000 and 8 days ago = 1000
        yesterday = today - timedelta(days=1)
        eight_days_ago = today - timedelta(days=8)
        TankReading.objects.create(
            tank=tank,
            time=timezone.make_aware(datetime.combine(eight_days_ago, time(8, 0)), tz),
            volume_litres=100000,
            level_percent=60.0,
            inflow_litres=0,
            outflow_litres=1000,
        )
        TankReading.objects.create(
            tank=tank,
            time=timezone.make_aware(datetime.combine(yesterday, time(8, 0)), tz),
            volume_litres=100000,
            level_percent=60.0,
            inflow_litres=0,
            outflow_litres=2000,
        )
        # Over the last 7 days (offsets 1..7), two days have both actual data and prior same-weekday history:
        # - offset 1 (yesterday): actual=2000, prior avg(8 days ago)=1000 -> |2000-1000|/2000 = 50.0%
        # - offset 7 (1 week ago): actual=1000, prior avg(2,3,4 weeks ago)=3000 -> |1000-3000|/1000 = 200.0%
        # Mean forecast error = (50.0 + 200.0) / 2 = 125.0%
        err = calculate_forecast_error_pct(tank, latest_date=today)
        self.assertEqual(err, 125.0)

    def test_shortage_risk_tiers(self):
        # Predicted daily demand = 2000 -> next window demand = 1000
        self.assertEqual(calculate_shortage_risk(15.0, 500, 2000), ("Critical", 1000.0))
        self.assertEqual(calculate_shortage_risk(40.0, 800, 2000), ("High", 1000.0))
        self.assertEqual(calculate_shortage_risk(40.0, 1500, 2000), ("Moderate", 1000.0))
        self.assertEqual(calculate_shortage_risk(75.0, 1500, 2000), ("Low", 1000.0))

    def test_admin_control_shows_overdue_and_city_charts_json(self):
        tank = Tank.objects.first()
        Complaint.objects.create(
            code="AQ-900001",
            tank=tank,
            category="no_water",
            description="Overdue demo",
            address="Test",
            citizen_name="Citizen",
            phone="9999999999",
            status="new",
            due=timezone.now() - timedelta(hours=2),
        )
        self.client.login(username="admin", password=TEST_DEMO_PASSWORD)
        resp = self.client.get("/control/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "AQ-900001")
        self.assertContains(resp, "Overdue work requiring Admin attention")
        self.assertContains(resp, 'id="admin-city-charts"')

    def test_tank_detail_shows_predictions_and_simulated_label(self):
        tank = Tank.objects.first()
        TankReading.objects.create(
            tank=tank,
            time=timezone.now(),
            volume_litres=tank.capacity_litres * 0.75,
            level_percent=75.0,
            inflow_litres=1000,
            outflow_litres=1000,
        )
        self.client.login(username="admin", password=TEST_DEMO_PASSWORD)
        resp = self.client.get(f"/tanks/{tank.id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Simulated — demonstrates the method, not real demand")
        self.assertContains(resp, "4-week same-weekday average")
        self.assertContains(resp, "Not emptying")


class Step7CitizenAndPolishTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"AQUATRACE_DEMO_PASSWORD": TEST_DEMO_PASSWORD}):
            call_command("seed", stdout=StringIO())
        call_command("simulate", "--days", "7", "--seed", "5", stdout=StringIO())

    def test_area_detail_shows_7day_chart_and_hides_internal_data(self):
        tank = Tank.objects.filter(zone__name="Serilingampally").first()
        tank.active_fault = "leak"
        tank.save(update_fields=["active_fault"])

        Complaint.objects.create(
            code="AQ-777777",
            tank=tank,
            category="no_water",
            description="Private complaint detail",
            address="Secret lane",
            citizen_name="Hidden Citizen",
            phone="9876500000",
            status="new",
        )

        latest = tank.readings.order_by("-time").first()
        resp = self.client.get(f"/area/{tank.id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "155313")
        self.assertContains(resp, "independent project")
        self.assertContains(resp, "shortage plan")
        self.assertContains(resp, "Simulated")

        # Must never leak internal or private info
        self.assertNotContains(resp, "Demo fault switch")
        self.assertNotContains(resp, "officer_serilingampally")
        self.assertNotContains(resp, "Hidden Citizen")
        self.assertNotContains(resp, "9876500000")
        self.assertNotContains(resp, "AQ-777777")

        # Chart JSON must match latest reading in SQLite
        content = resp.content.decode("utf-8")
        marker = '<script id="citizen-chart-series" type="application/json">'
        self.assertIn(marker, content)
        payload = content.split(marker, 1)[1].split("</script>", 1)[0]
        series = json.loads(payload)
        self.assertGreater(len(series["labels"]), 0)
        self.assertAlmostEqual(series["levels"][-1], round(latest.level_percent, 2), places=2)

    def test_next_supply_window_messages(self):
        tank = Tank.objects.first()
        tz = timezone.get_current_timezone()
        d = timezone.localdate()

        before = timezone.make_aware(datetime.combine(d, time(5, 0)), tz)
        during = timezone.make_aware(datetime.combine(d, time(6, 30)), tz)
        after = timezone.make_aware(datetime.combine(d, time(20, 0)), tz)

        self.assertEqual(get_next_supply_window(tank, before), "Today 06:00 – 08:00")
        self.assertEqual(get_next_supply_window(tank, during), "On now until 08:00")
        self.assertEqual(get_next_supply_window(tank, after), "Tomorrow 06:00 – 08:00")
