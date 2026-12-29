"""Step 1 tests: seed idempotency, services rules, and role-based access control."""
import os
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from water.models import Profile, SupplyWindow, Tank, Zone
from water.services import calculate_level_percent, calculate_people_served, get_tank_status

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
