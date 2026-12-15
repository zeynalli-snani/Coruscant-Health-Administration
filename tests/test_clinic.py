import json
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from clinic.models import Message, Order, Patient, Reading, Report
from clinic.services import vitals
from clinic.services.readings import rows_from_json, save_readings
from tests.factories import ClinicTestCase, add_readings, make_doctor, make_patient, make_staff, make_user


class AccessTests(ClinicTestCase):
    def setUp(self):
        self.doctor = make_doctor()
        self.other_doctor = make_doctor("other@example.com")
        self.patient = make_patient(doctor=self.doctor)
        self.stranger = make_patient("stranger@example.com", doctor=self.other_doctor)

    def test_doctor_sees_own_patient_but_not_others(self):
        self.login(self.doctor.user)
        self.assertEqual(self.client.get(self.patient.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(self.stranger.get_absolute_url()).status_code, 403)

    def test_patient_cannot_open_another_record(self):
        self.login(self.patient.user)
        self.assertEqual(self.client.get(self.stranger.get_absolute_url()).status_code, 403)
        self.assertEqual(self.client.get(reverse("clinic:patients")).status_code, 403)

    def test_each_role_lands_on_its_own_start_page(self):
        staff = make_staff("rad@example.com", "radiology")
        crew = make_user("crew@example.com", User.Role.EMERGENCY)
        expected = [(self.patient.user, 200, None), (self.doctor.user, 200, None), (staff, 302, reverse("clinic:orders")), (crew, 302, reverse("clinic:intake"))]
        for user, status, target in expected:
            self.login(user)
            response = self.client.get(reverse("dashboard"))
            self.assertEqual(response.status_code, status, user.role)
            if target:
                self.assertEqual(response["Location"], target)

    def test_viewing_a_record_is_audited(self):
        self.login(self.doctor.user)
        self.client.get(self.patient.get_absolute_url())
        self.assertTrue(self.patient.audit_events.filter(action="patient.viewed", actor=self.doctor.user).exists())


class ReadingImportTests(ClinicTestCase):
    def setUp(self):
        self.patient = make_patient()

    def upload(self, content, name="export.csv"):
        self.login(self.patient.user)
        return self.client.post(
            reverse("clinic:upload_readings", args=[self.patient.pk]), {"file": SimpleUploadedFile(name, content.encode())}, follow=True
        )

    def test_csv_upload_saves_readings_and_skips_duplicates(self):
        csv = "recorded_at,heart_rate,systolic,diastolic,glucose,spo2,temperature,steps\n2026-01-02T08:00:00,72,118,76,96,98,36.7,1200\n2026-01-02T12:00:00,80,,,,97,,\n"
        response = self.upload(csv)
        self.assertContains(response, "Saved 2 readings")
        first = self.patient.readings.order_by("recorded_at").first()
        self.assertEqual((first.heart_rate, first.systolic, str(first.temperature)), (72, 118, "36.7"))
        self.assertEqual(first.source, Reading.Source.UPLOAD)
        response = self.upload(csv)
        self.assertContains(response, "2 already on file were skipped")
        self.assertEqual(self.patient.readings.count(), 2)

    def test_json_upload_is_accepted(self):
        payload = json.dumps([{"recorded_at": "2026-01-03T09:00:00Z", "heart_rate": 64, "spo2": 99}])
        self.assertContains(self.upload(payload, "export.json"), "Saved 1 reading")

    def test_impossible_values_reject_the_whole_file(self):
        csv = "recorded_at,heart_rate\n2026-01-02T08:00:00,72\n2026-01-02T09:00:00,900\n"
        response = self.upload(csv)
        self.assertContains(response, "Row 2: heart rate 900 bpm is not a realistic value")
        self.assertEqual(self.patient.readings.count(), 0)

    def test_bad_dates_and_missing_columns_are_explained(self):
        self.assertContains(self.upload("time,heart_rate\nyesterday,70\n"), "recorded_at column")
        self.assertContains(self.upload("recorded_at,heart_rate\nyesterday,70\n"), "is not a date and time")
        future = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S")
        self.assertContains(self.upload(f"recorded_at,heart_rate\n{future},70\n"), "in the future")

    def test_parser_handles_wrapped_json(self):
        rows = rows_from_json('{"readings": [{"recorded_at": "2026-01-01T00:00:00Z", "glucose": "101.26"}]}')
        result = save_readings(self.patient, rows, Reading.Source.DEVICE)
        self.assertEqual(result.created, 1)
        self.assertEqual(str(self.patient.readings.get().glucose), "101.3")


class DeviceApiTests(ClinicTestCase):
    def setUp(self):
        self.patient = make_patient()
        self.token = self.patient.issue_device_token()

    def post(self, body, token=None):
        return self.client.post(
            reverse("device_api"), data=json.dumps(body), content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token or self.token}"
        )

    def test_token_is_stored_only_as_a_hash(self):
        self.patient.refresh_from_db()
        self.assertNotIn(self.token, self.patient.device_token_hash)
        self.assertEqual(len(self.patient.device_token_hash), 64)
        self.assertEqual(self.patient.device_token_hint, self.token[-6:])

    def test_device_sends_readings(self):
        response = self.post([{"recorded_at": "2026-02-01T08:00:00Z", "heart_rate": 70}, {"recorded_at": "2026-02-01T09:00:00Z", "heart_rate": 74}])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {"created": 2, "duplicates": 0})
        self.assertEqual(self.patient.readings.filter(source=Reading.Source.DEVICE).count(), 2)
        self.assertEqual(self.post([{"recorded_at": "2026-02-01T08:00:00Z", "heart_rate": 70}]).json(), {"created": 0, "duplicates": 1})

    def test_bad_token_and_bad_data_are_refused(self):
        self.assertEqual(self.post([], token="cha_wrong_token_value_here").status_code, 401)
        self.assertEqual(self.client.post(reverse("device_api"), data="[]", content_type="application/json").status_code, 401)
        response = self.post([{"recorded_at": "2026-02-01T08:00:00Z", "spo2": 140}])
        self.assertEqual(response.status_code, 400)
        self.assertIn("Row 1", response.json()["details"][0])

    def test_revoked_token_stops_working(self):
        self.patient.revoke_device_token()
        self.assertEqual(self.post([{"recorded_at": "2026-02-01T08:00:00Z", "heart_rate": 70}]).status_code, 401)

    def test_patient_issues_token_from_device_page(self):
        self.login(self.patient.user)
        response = self.client.post(reverse("clinic:device"), {"action": "issue"})
        token = response.context["token"]
        self.assertTrue(token.startswith("cha_"))
        self.assertEqual(self.post([{"recorded_at": "2026-02-02T08:00:00Z", "heart_rate": 70}], token=token).status_code, 201)


class TrendTests(ClinicTestCase):
    def setUp(self):
        self.patient = make_patient()

    def test_falling_blood_pressure_counts_as_improving(self):
        now = timezone.now()
        for day in range(14):
            systolic = 165 if day >= 7 else 125
            Reading.objects.create(patient=self.patient, recorded_at=now - timedelta(days=day, hours=2), systolic=systolic, heart_rate=70)
        result = vitals.assess_trend(self.patient)
        self.assertEqual(result["overall"], "improving")
        systolic = next(d for d in result["details"] if d["metric"].key == "systolic")
        self.assertEqual(systolic["direction"], "improving")

    def test_rising_fever_counts_as_worsening(self):
        now = timezone.now()
        for day in range(14):
            temperature = 36.8 if day >= 7 else 38.6
            Reading.objects.create(patient=self.patient, recorded_at=now - timedelta(days=day, hours=2), temperature=temperature)
        self.assertEqual(vitals.assess_trend(self.patient)["overall"], "worsening")

    def test_unknown_without_two_weeks_of_data(self):
        add_readings(self.patient, 3, heart_rate=70)
        self.assertEqual(vitals.assess_trend(self.patient)["overall"], "unknown")

    def test_status_bands(self):
        heart = vitals.METRICS_BY_KEY["heart_rate"]
        self.assertEqual(vitals.status(heart, 75), "normal")
        self.assertEqual(vitals.status(heart, 105), "warning")
        self.assertEqual(vitals.status(heart, 140), "critical")
        self.assertEqual(vitals.status(heart, None), "missing")


class CareWorkflowTests(ClinicTestCase):
    def setUp(self):
        self.doctor = make_doctor()
        self.patient = make_patient(doctor=self.doctor)
        self.radiology = make_staff("rad@example.com", "radiology")
        self.lab = make_staff("lab@example.com", "laboratory")

    def test_doctor_report_is_visible_to_patient(self):
        self.login(self.doctor.user)
        self.client.post(
            reverse("clinic:create_report", args=[self.patient.pk]),
            {"title": "Review", "trend": "improving", "assessment": "Better", "recommendations": "Keep walking every evening"},
        )
        report = Report.objects.get()
        self.assertEqual(report.doctor, self.doctor)
        self.login(self.patient.user)
        self.assertContains(self.client.get(reverse("dashboard")), "Keep walking every evening")

    def test_patient_cannot_write_reports_or_orders(self):
        self.login(self.patient.user)
        self.assertEqual(self.client.post(reverse("clinic:create_report", args=[self.patient.pk]), {}).status_code, 403)
        self.assertEqual(self.client.post(reverse("clinic:create_order", args=[self.patient.pk]), {}).status_code, 403)

    def test_order_goes_to_the_right_department_and_back(self):
        self.login(self.doctor.user)
        self.client.post(reverse("clinic:create_order", args=[self.patient.pk]), {"service": "ct_scan", "priority": "urgent", "clinical_notes": "Head CT"})
        order = Order.objects.get()
        self.assertEqual(order.department.slug, "radiology")

        self.login(self.lab)
        self.assertEqual(self.client.get(reverse("clinic:order_detail", args=[order.pk])).status_code, 403)
        self.assertNotContains(self.client.get(reverse("clinic:orders")), "CT scan for")

        self.login(self.radiology)
        self.assertContains(self.client.get(reverse("clinic:orders")), self.patient.full_name)
        self.client.post(reverse("clinic:start_order", args=[order.pk]))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.IN_PROGRESS)
        pdf = SimpleUploadedFile("ct.pdf", b"%PDF-1.4 scan result", content_type="application/pdf")
        self.client.post(reverse("clinic:complete_order", args=[order.pk]), {"result_summary": "No lesions found", "file": pdf})
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.COMPLETED)
        self.assertEqual(order.handled_by, self.radiology)
        self.assertEqual(order.documents.get().decrypt(), b"%PDF-1.4 scan result")

        self.login(self.patient.user)
        self.assertContains(self.client.get(reverse("clinic:records") + "?tab=orders"), "No lesions found")

    def test_patient_and_doctor_exchange_messages(self):
        self.login(self.patient.user)
        self.client.post(reverse("clinic:send_message", args=[self.patient.pk]), {"body": "Is the dizziness normal?"})
        self.login(self.doctor.user)
        self.assertContains(self.client.get(reverse("dashboard")), "Is the dizziness normal?")
        self.client.post(reverse("clinic:send_message", args=[self.patient.pk]), {"body": "Yes, stand up slowly."})
        self.assertEqual(list(Message.objects.values_list("sender__email", flat=True)), ["pat@example.com", "doc@example.com"])

    def test_other_doctor_cannot_message_patient(self):
        other = make_doctor("other@example.com")
        self.login(other.user)
        self.assertEqual(self.client.post(reverse("clinic:send_message", args=[self.patient.pk]), {"body": "Hi"}).status_code, 403)


class EmergencyIntakeTests(ClinicTestCase):
    def setUp(self):
        self.crew = make_user("crew@example.com", User.Role.EMERGENCY)
        self.login(self.crew)

    def test_three_fields_are_enough(self):
        response = self.client.post(reverse("clinic:intake"), {"triage": "red", "first_name": "Unknown male", "chief_complaint": "Found unconscious", "sex": "unknown"})
        self.assertRedirects(response, reverse("clinic:intake"))
        patient = Patient.objects.get()
        self.assertEqual((patient.source, patient.triage, patient.created_by), (Patient.Source.EMERGENCY, "red", self.crew))
        self.assertIsNone(patient.user)

    def test_age_is_turned_into_a_birth_year(self):
        self.client.post(reverse("clinic:intake"), {"triage": "green", "first_name": "Hol", "chief_complaint": "Fall", "sex": "male", "approximate_age": 70})
        self.assertEqual(timezone.now().year - Patient.objects.get().date_of_birth.year, 70)

    def test_triage_is_required(self):
        response = self.client.post(reverse("clinic:intake"), {"first_name": "X", "chief_complaint": "Y", "sex": "unknown"})
        self.assertIn("triage", response.context["form"].errors)
        self.assertFalse(Patient.objects.exists())

    def test_crew_cannot_open_medical_records(self):
        patient = make_patient()
        self.assertEqual(self.client.get(patient.get_absolute_url()).status_code, 403)
