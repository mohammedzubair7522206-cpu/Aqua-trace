"""Idempotent seed command for AquaTrace Hyderabad Step 1.

Creates:
- 3 zones (Serilingampally, Quthbullapur, Alwal)
- 10 tanks from the specification (marked verified=False: 'to be verified')
- Default daily supply windows (06:00-08:00 and 17:00-19:00, Assumed)
- Default Setting row
- 7 staff users: 1 admin, 3 officers, 3 technicians (password read from env var)

Safe to run multiple times without creating duplicates.
"""
import os
from datetime import time

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from water.models import Profile, Setting, SupplyWindow, Tank, Zone
from water.services import calculate_people_served

ZONES_AND_TANKS = [
    (
        "Serilingampally",
        True,  # In shortage plan (wholly or partly)
        [
            ("HUDA Miyapur", 6.0, Tank.TankType.GLSR),
            ("Vigyan Vidyalaya (Ayyappa Society)", 4.0, Tank.TankType.GLSR),
            ("Gopanpally", 2.5, Tank.TankType.GLSR),
        ],
    ),
    (
        "Quthbullapur",
        True,  # In shortage plan (wholly or partly)
        [
            ("Suraram", 7.5, Tank.TankType.GLSR),
            ("Chintal", 4.0, Tank.TankType.GLSR),
            ("Shapoornagar", 6.0, Tank.TankType.GLSR),
        ],
    ),
    (
        "Alwal",
        False,  # Not listed in shortage plan (comparison zone)
        [
            ("Alwal Reservoir I", 22.5, Tank.TankType.GLSR),
            ("Alwal Reservoir II", 2.0, Tank.TankType.ELSR),
            ("Yapral", 1.5, Tank.TankType.ELSR),
            ("Kowkoor", 2.0, Tank.TankType.ELSR),
        ],
    ),
]

SUPPLY_WINDOWS = [
    (time(6, 0), time(8, 0)),
    (time(17, 0), time(19, 0)),
]


class Command(BaseCommand):
    help = "Seed AquaTrace zones, tanks, supply windows, settings, and demo staff users."

    @transaction.atomic
    def handle(self, *args, **options):
        demo_password = os.environ.get("AQUATRACE_DEMO_PASSWORD")
        if not demo_password:
            raise CommandError(
                "AQUATRACE_DEMO_PASSWORD is not set. "
                "Add it to your .env file (or set the environment variable) before running seed."
            )

        setting, created = Setting.objects.get_or_create(pk=1)
        if created:
            self.stdout.write("Created default System Settings.")

        zones_by_name = {}
        tanks_created = 0
        windows_created = 0

        for zone_name, in_shortage_plan, tanks in ZONES_AND_TANKS:
            zone, _ = Zone.objects.update_or_create(
                name=zone_name,
                defaults={"in_shortage_plan": in_shortage_plan},
            )
            zones_by_name[zone_name] = zone

            for tank_name, capacity_ml, tank_type in tanks:
                capacity_litres = int(capacity_ml * 1_000_000)
                people_served = calculate_people_served(
                    capacity_litres,
                    setting.litres_per_person,
                )
                tank, t_created = Tank.objects.get_or_create(
                    zone=zone,
                    name=tank_name,
                    defaults={
                        "type": tank_type,
                        "capacity_litres": capacity_litres,
                        "people_served": people_served,
                        "verified": False,
                        "active": True,
                    },
                )
                if t_created:
                    tanks_created += 1

                for start, end in SUPPLY_WINDOWS:
                    _, w_created = SupplyWindow.objects.get_or_create(
                        tank=tank,
                        start_time=start,
                        end_time=end,
                    )
                    if w_created:
                        windows_created += 1

        User = get_user_model()
        users_to_create = [
            ("admin", Profile.Role.ADMIN, None, True, True),
            ("officer_serilingampally", Profile.Role.OFFICER, zones_by_name["Serilingampally"], False, False),
            ("officer_quthbullapur", Profile.Role.OFFICER, zones_by_name["Quthbullapur"], False, False),
            ("officer_alwal", Profile.Role.OFFICER, zones_by_name["Alwal"], False, False),
            ("tech_serilingampally", Profile.Role.TECHNICIAN, zones_by_name["Serilingampally"], False, False),
            ("tech_quthbullapur", Profile.Role.TECHNICIAN, zones_by_name["Quthbullapur"], False, False),
            ("tech_alwal", Profile.Role.TECHNICIAN, zones_by_name["Alwal"], False, False),
        ]

        users_created = 0
        for username, role, zone, is_staff, is_superuser in users_to_create:
            user, u_created = User.objects.get_or_create(
                username=username,
                defaults={
                    "is_staff": is_staff,
                    "is_superuser": is_superuser,
                },
            )
            if u_created:
                user.set_password(demo_password)
                user.save()
                users_created += 1
            else:
                # Ensure admin flags stay consistent on repeated runs without overwriting password.
                if user.is_staff != is_staff or user.is_superuser != is_superuser:
                    user.is_staff = is_staff
                    user.is_superuser = is_superuser
                    user.save()

            Profile.objects.update_or_create(
                user=user,
                defaults={"role": role, "zone": zone},
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed complete: {Zone.objects.count()} zones, {Tank.objects.count()} tanks "
                f"({tanks_created} new), {windows_created} new supply windows, "
                f"{users_created} new staff users (total {Profile.objects.count()} profiles)."
            )
        )
