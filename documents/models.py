import hashlib
import uuid

from django.conf import settings
from django.db import models, transaction

from clinic.models import Order, Patient
from documents import crypto, storage


class Document(models.Model):
    class Category(models.TextChoices):
        LAB_RESULT = "lab_result", "Lab result"
        IMAGING = "imaging", "Imaging"
        PRESCRIPTION = "prescription", "Prescription"
        REFERRAL = "referral", "Referral"
        INSURANCE = "insurance", "Insurance"
        DEVICE_EXPORT = "device_export", "Device export"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="documents")
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.SET_NULL, related_name="documents")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="uploaded_documents")
    title = models.CharField(max_length=120)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    key_id = models.CharField(max_length=40)
    wrapped_key = models.BinaryField()
    storage_name = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def context(self):
        return f"document:{self.id}:patient:{self.patient_id}"

    @classmethod
    def store(cls, *, patient, uploaded_by, title, category, original_name, content_type, data, order=None):
        document = cls(
            patient=patient,
            order=order,
            uploaded_by=uploaded_by,
            title=title,
            category=category,
            original_name=original_name,
            content_type=content_type,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
        sealed = crypto.seal(data, document.context)
        document.key_id = sealed.key_id
        document.wrapped_key = sealed.wrapped_key
        document.storage_name = storage.write(sealed.payload)
        try:
            with transaction.atomic():
                document.save()
        except Exception:
            storage.delete(document.storage_name)
            raise
        return document

    def decrypt(self):
        data = crypto.open_sealed(self.key_id, self.wrapped_key, storage.read(self.storage_name), self.context)
        if hashlib.sha256(data).hexdigest() != self.sha256:
            raise crypto.DecryptionError("The document checksum does not match")
        return data

    def rotate_key(self):
        self.key_id, self.wrapped_key = crypto.rewrap(self.key_id, self.wrapped_key, self.context)
        self.save(update_fields=["key_id", "wrapped_key"])

    def delete(self, *args, **kwargs):
        name = self.storage_name
        result = super().delete(*args, **kwargs)
        transaction.on_commit(lambda: storage.delete(name))
        return result
