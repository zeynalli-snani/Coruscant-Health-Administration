import base64
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from accounts.models import User
from clinic.models import AuditEvent, Order
from documents import crypto, storage
from documents.models import Document
from tests.factories import ClinicTestCase, make_doctor, make_key, make_patient, make_staff, make_user

PDF = b"%PDF-1.4\nConfidential lab result: haemoglobin 13.9 g/dL\n%%EOF"


class EncryptionTests(ClinicTestCase):
    def setUp(self):
        self.patient = make_patient()

    def store(self, data=PDF):
        return Document.store(
            patient=self.patient, uploaded_by=self.patient.user, title="Lab", category="lab_result",
            original_name="lab.pdf", content_type="application/pdf", data=data,
        )

    def stored_path(self, document):
        return Path(storage.root()) / document.storage_name[:2] / document.storage_name

    def test_file_on_disk_is_not_readable(self):
        document = self.store()
        raw = self.stored_path(document).read_bytes()
        self.assertNotIn(b"haemoglobin", raw)
        self.assertTrue(raw.startswith(crypto.FORMAT_VERSION))
        self.assertEqual(document.decrypt(), PDF)

    def test_every_document_gets_its_own_key(self):
        first, second = self.store(), self.store()
        self.assertNotEqual(bytes(first.wrapped_key), bytes(second.wrapped_key))
        self.assertNotEqual(self.stored_path(first).read_bytes(), self.stored_path(second).read_bytes())

    def test_tampering_is_detected(self):
        document = self.store()
        path = self.stored_path(document)
        raw = bytearray(path.read_bytes())
        raw[-1] ^= 0x01
        path.write_bytes(bytes(raw))
        with self.assertRaises(crypto.DecryptionError):
            document.decrypt()

    def test_swapping_files_between_documents_fails(self):
        first, second = self.store(), self.store(b"%PDF-1.4 other")
        self.stored_path(first).write_bytes(self.stored_path(second).read_bytes())
        with self.assertRaises(crypto.DecryptionError):
            first.decrypt()

    def test_key_rotation_keeps_documents_readable(self):
        document = self.store()
        old = crypto.active_key_id()
        rotated = f"new:{make_key()},{old}:{base64.urlsafe_b64encode(crypto.master_keys()[old]).decode()}"
        with override_settings(DOCUMENT_ENCRYPTION_KEYS=rotated):
            document.rotate_key()
            self.assertEqual(document.key_id, "new")
            self.assertEqual(Document.objects.get(pk=document.pk).decrypt(), PDF)
        with override_settings(DOCUMENT_ENCRYPTION_KEYS=f"new:{make_key()}"):
            with self.assertRaises(crypto.DecryptionError):
                Document.objects.get(pk=document.pk).decrypt()

    def test_missing_or_short_keys_are_refused(self):
        with override_settings(DOCUMENT_ENCRYPTION_KEYS=""):
            with self.assertRaises(ImproperlyConfigured):
                crypto.master_keys()
        with override_settings(DOCUMENT_ENCRYPTION_KEYS="k:c2hvcnQ="):
            with self.assertRaises(ImproperlyConfigured):
                crypto.master_keys()

    def test_deleting_a_document_removes_the_file(self):
        document = self.store()
        path = self.stored_path(document)
        with self.captureOnCommitCallbacks(execute=True):
            document.delete()
        self.assertFalse(path.exists())


class DocumentViewTests(ClinicTestCase):
    def setUp(self):
        self.doctor = make_doctor()
        self.patient = make_patient(doctor=self.doctor)

    def upload(self, name, content, title="Scan"):
        return self.client.post(
            reverse("documents:upload", args=[self.patient.pk]),
            {"title": title, "category": "other", "file": SimpleUploadedFile(name, content)},
            follow=True,
        )

    def test_patient_uploads_and_downloads(self):
        self.login(self.patient.user)
        self.assertContains(self.upload("result.pdf", PDF), "was encrypted and stored")
        document = Document.objects.get()
        response = self.client.get(reverse("documents:download", args=[document.pk]))
        self.assertEqual(response.content, PDF)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(response["Cache-Control"], "no-store, private")
        self.assertTrue(AuditEvent.objects.filter(action="document.downloaded").exists())

    def test_disguised_and_unsupported_files_are_rejected(self):
        self.login(self.patient.user)
        self.assertContains(self.upload("virus.pdf", b"MZ\x90\x00 not a pdf"), "do not match its extension")
        self.assertContains(self.upload("script.exe", b"MZ"), "Upload a PDF")
        self.assertFalse(Document.objects.exists())

    def test_outsiders_cannot_download(self):
        self.login(self.patient.user)
        self.upload("result.pdf", PDF)
        document = Document.objects.get()
        for outsider in (make_doctor("other@example.com").user, make_patient("x@example.com").user, make_staff("rad@example.com", "radiology")):
            self.login(outsider)
            self.assertEqual(self.client.get(reverse("documents:download", args=[document.pk])).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("documents:download", args=[document.pk])).status_code, 302)

    def test_department_reads_only_files_attached_to_its_orders(self):
        staff = make_staff("rad@example.com", "radiology")
        order = Order.objects.create(patient=self.patient, ordered_by=self.doctor, department=staff.staff_profile.department, service="xray")
        attached = Document.store(patient=self.patient, order=order, uploaded_by=staff, title="X-ray", category="imaging", original_name="x.pdf", content_type="application/pdf", data=PDF)
        self.login(staff)
        self.assertEqual(self.client.get(reverse("documents:download", args=[attached.pk])).status_code, 200)

    def test_only_uploader_or_admin_can_delete(self):
        self.login(self.patient.user)
        self.upload("result.pdf", PDF)
        document = Document.objects.get()
        self.login(self.doctor.user)
        self.assertEqual(self.client.post(reverse("documents:delete", args=[document.pk])).status_code, 403)
        self.login(make_user("admin@example.com", User.Role.ADMIN))
        self.client.post(reverse("documents:delete", args=[document.pk]))
        self.assertFalse(Document.objects.exists())
