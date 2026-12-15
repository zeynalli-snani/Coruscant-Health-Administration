from datetime import date

from django.urls import reverse

from accounts.models import User
from clinic.models import AuditEvent, Department, DoctorProfile
from tests.factories import PASSWORD, ClinicTestCase, make_doctor, make_patient, make_user


class RegistrationTests(ClinicTestCase):
    def register(self, **overrides):
        data = {
            "role": "patient",
            "first_name": "Ilsa",
            "last_name": "Norr",
            "email": "Ilsa@Example.com",
            "password1": PASSWORD,
            "password2": PASSWORD,
            "date_of_birth": "1990-05-05",
            "sex": "female",
        }
        data.update(overrides)
        return self.client.post(reverse("accounts:register"), data)

    def test_patient_registration_creates_pending_account_and_record(self):
        response = self.register()
        self.assertRedirects(response, reverse("accounts:registered"))
        user = User.objects.get(email="ilsa@example.com")
        self.assertEqual(user.status, User.Status.PENDING)
        self.assertEqual(user.patient_profile.date_of_birth, date(1990, 5, 5))
        self.assertTrue(user.patient_profile.record_number.startswith("CHA-"))
        self.assertTrue(AuditEvent.objects.filter(action="auth.register").exists())

    def test_doctor_registration_needs_license(self):
        response = self.register(role="doctor", email="doc@example.com", date_of_birth="")
        self.assertEqual(response.status_code, 200)
        self.assertIn("license_number", response.context["form"].errors)
        self.register(role="doctor", email="doc@example.com", specialty="Neurology", license_number="cha-md-1")
        self.assertEqual(DoctorProfile.objects.get().license_number, "CHA-MD-1")

    def test_weak_or_mismatched_passwords_are_rejected(self):
        response = self.register(password1="12345678", password2="12345678")
        self.assertIn("password1", response.context["form"].errors)
        response = self.register(password2="something-else-entirely")
        self.assertIn("password2", response.context["form"].errors)
        self.assertFalse(User.objects.exists())

    def test_duplicate_email_is_rejected(self):
        make_user("ilsa@example.com", User.Role.PATIENT)
        response = self.register()
        self.assertIn("email", response.context["form"].errors)


class ApprovalTests(ClinicTestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", User.Role.ADMIN)
        self.doctor = make_doctor()
        self.patient = make_patient("new@example.com", status=User.Status.PENDING)

    def sign_in(self, email):
        return self.client.post(reverse("accounts:login"), {"username": email, "password": PASSWORD})

    def test_pending_user_cannot_sign_in(self):
        response = self.sign_in("new@example.com")
        self.assertContains(response, "waiting for an administrator")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_admin_approves_and_assigns_doctor(self):
        self.login(self.admin)
        response = self.client.post(
            reverse("accounts:review", args=[self.patient.user.pk]), {"decision": "approve", "primary_doctor": self.doctor.pk}
        )
        self.assertRedirects(response, reverse("accounts:approvals"))
        self.patient.refresh_from_db()
        self.patient.user.refresh_from_db()
        self.assertEqual(self.patient.user.status, User.Status.APPROVED)
        self.assertEqual(self.patient.user.reviewed_by, self.admin)
        self.assertEqual(self.patient.primary_doctor, self.doctor)
        self.client.logout()
        self.assertRedirects(self.sign_in("new@example.com"), reverse("dashboard"), fetch_redirect_response=False)

    def test_rejection_needs_a_note_and_blocks_sign_in(self):
        self.login(self.admin)
        self.client.post(reverse("accounts:review", args=[self.patient.user.pk]), {"decision": "reject"})
        self.patient.user.refresh_from_db()
        self.assertEqual(self.patient.user.status, User.Status.PENDING)
        self.client.post(reverse("accounts:review", args=[self.patient.user.pk]), {"decision": "reject", "note": "Not on file"})
        self.patient.user.refresh_from_db()
        self.assertEqual(self.patient.user.status, User.Status.REJECTED)
        self.client.logout()
        self.assertContains(self.sign_in("new@example.com"), "not approved")

    def test_only_admins_reach_admin_pages(self):
        self.login(self.doctor.user)
        for name in ("accounts:approvals", "accounts:people", "accounts:system", "accounts:create_staff"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.login(self.admin)
        for name in ("accounts:approvals", "accounts:people", "accounts:system", "accounts:create_staff"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_admin_creates_department_staff(self):
        self.login(self.admin)
        response = self.client.post(
            reverse("accounts:create_staff"),
            {"role": "department", "first_name": "Dovan", "last_name": "Hesk", "email": "rad@example.com", "department": Department.objects.get(slug="radiology").pk, "password": PASSWORD},
        )
        self.assertRedirects(response, reverse("accounts:people"))
        staff = User.objects.get(email="rad@example.com")
        self.assertTrue(staff.is_approved)
        self.assertEqual(staff.staff_profile.department.slug, "radiology")

    def test_system_page_reports_schema_up_to_date(self):
        self.login(self.admin)
        response = self.client.get(reverse("accounts:system"))
        self.assertEqual(response.context["pending_migrations"], [])
        self.assertTrue(response.context["database_ok"])


class PublicPageTests(ClinicTestCase):
    def test_home_health_and_login_pages_load(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:login")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:register")).status_code, 200)
        self.assertEqual(self.client.get("/health/").json()["status"], "ok")

    def test_security_headers_are_sent(self):
        response = self.client.get("/")
        self.assertIn("default-src 'self'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next=/dashboard/", fetch_redirect_response=False)

    def test_unknown_page_uses_custom_404(self):
        response = self.client.get("/no-such-page/")
        self.assertEqual(response.status_code, 404)
