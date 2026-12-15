import base64
import os
import shutil
import tempfile
from datetime import date, timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from clinic.models import Department, DepartmentStaff, DoctorProfile, Patient, Reading
from documents import crypto

PASSWORD = "Long-enough-password-42"


def make_key():
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def make_user(email, role, status=User.Status.APPROVED, **extra):
    return User.objects.create_user(email=email, password=PASSWORD, role=role, status=status, first_name=email.split("@")[0].title(), last_name="Test", **extra)


def make_doctor(email="doc@example.com", status=User.Status.APPROVED, license_number=None):
    user = make_user(email, User.Role.DOCTOR, status)
    return DoctorProfile.objects.create(user=user, specialty="Internal medicine", license_number=license_number or email.upper())


def make_patient(email="pat@example.com", doctor=None, status=User.Status.APPROVED):
    user = make_user(email, User.Role.PATIENT, status)
    return Patient.objects.create(user=user, first_name=user.first_name, last_name="Test", date_of_birth=date(1990, 1, 1), primary_doctor=doctor)


def make_staff(email, slug):
    user = make_user(email, User.Role.DEPARTMENT)
    DepartmentStaff.objects.create(user=user, department=Department.objects.get(slug=slug))
    return user


def add_readings(patient, days, **values):
    now = timezone.now()
    Reading.objects.bulk_create(
        [Reading(patient=patient, recorded_at=now - timedelta(days=day, hours=1), **values) for day in range(days)]
    )


class ClinicTestCase(TestCase):
    @classmethod
    def setUpClass(cls):
        cls._storage = tempfile.mkdtemp(prefix="cha-test-")
        cls._override = override_settings(DOCUMENT_STORAGE_DIR=cls._storage, DOCUMENT_ENCRYPTION_KEYS=f"test:{make_key()}")
        cls._override.enable()
        crypto._parse_keys.cache_clear()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._override.disable()
        crypto._parse_keys.cache_clear()
        shutil.rmtree(cls._storage, ignore_errors=True)

    def login(self, user):
        self.client.force_login(user)
