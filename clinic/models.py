import hashlib
import secrets
from datetime import date

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Department(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DoctorProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="doctor_profile")
    specialty = models.CharField(max_length=80)
    license_number = models.CharField(max_length=40, unique=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["user__last_name", "user__first_name"]

    def __str__(self):
        return f"Dr. {self.user.get_full_name() or self.user.email}"


class DepartmentStaff(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff_profile")
    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name="staff")

    def __str__(self):
        return f"{self.user} ({self.department})"


class Patient(models.Model):
    class Sex(models.TextChoices):
        FEMALE = "female", "Female"
        MALE = "male", "Male"
        OTHER = "other", "Other"
        UNKNOWN = "unknown", "Unknown"

    class Source(models.TextChoices):
        REGISTRATION = "registration", "Self registration"
        EMERGENCY = "emergency", "Emergency intake"
        STAFF = "staff", "Added by staff"

    class Triage(models.TextChoices):
        RED = "red", "Red: immediate"
        ORANGE = "orange", "Orange: very urgent"
        YELLOW = "yellow", "Yellow: urgent"
        GREEN = "green", "Green: standard"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="patient_profile"
    )
    record_number = models.CharField(max_length=20, unique=True, editable=False)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    sex = models.CharField(max_length=10, choices=Sex.choices, default=Sex.UNKNOWN)
    blood_type = models.CharField(max_length=4, blank=True)
    district = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    emergency_contact = models.CharField(max_length=120, blank=True)
    allergies = models.TextField(blank=True)
    conditions = models.TextField("known conditions", blank=True)
    primary_doctor = models.ForeignKey(
        DoctorProfile, null=True, blank=True, on_delete=models.SET_NULL, related_name="patients"
    )
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.REGISTRATION)
    triage = models.CharField(max_length=10, choices=Triage.choices, blank=True)
    chief_complaint = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_patients"
    )
    device_token_hash = models.CharField(max_length=64, blank=True, db_index=True)
    device_token_hint = models.CharField(max_length=12, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return self.full_name

    def save(self, *args, **kwargs):
        if not self.record_number:
            self.record_number = f"CHA-{secrets.token_hex(3).upper()}"
            while Patient.objects.filter(record_number=self.record_number).exists():
                self.record_number = f"CHA-{secrets.token_hex(3).upper()}"
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("clinic:patient_detail", args=[self.pk])

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def initials(self):
        return "".join(part[0] for part in (self.first_name, self.last_name) if part).upper()

    @property
    def age(self):
        if not self.date_of_birth:
            return None
        today = date.today()
        born = self.date_of_birth
        return today.year - born.year - ((today.month, today.day) < (born.month, born.day))

    def issue_device_token(self):
        token = f"cha_{secrets.token_urlsafe(32)}"
        self.device_token_hash = hash_token(token)
        self.device_token_hint = token[-6:]
        self.save(update_fields=["device_token_hash", "device_token_hint"])
        return token

    def revoke_device_token(self):
        self.device_token_hash = ""
        self.device_token_hint = ""
        self.save(update_fields=["device_token_hash", "device_token_hint"])


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Reading(models.Model):
    class Source(models.TextChoices):
        DEVICE = "device", "Wearable device"
        UPLOAD = "upload", "File upload"
        MANUAL = "manual", "Entered by staff"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="readings")
    recorded_at = models.DateTimeField(db_index=True)
    heart_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    systolic = models.PositiveSmallIntegerField(null=True, blank=True)
    diastolic = models.PositiveSmallIntegerField(null=True, blank=True)
    glucose = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    spo2 = models.PositiveSmallIntegerField("SpO2", null=True, blank=True)
    temperature = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    steps = models.PositiveIntegerField(null=True, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.DEVICE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [models.UniqueConstraint(fields=["patient", "recorded_at"], name="unique_reading_time")]

    def __str__(self):
        return f"{self.patient} at {self.recorded_at:%Y-%m-%d %H:%M}"


class Report(models.Model):
    class Trend(models.TextChoices):
        IMPROVING = "improving", "Improving"
        STABLE = "stable", "Stable"
        WORSENING = "worsening", "Worsening"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="reports")
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.PROTECT, related_name="reports")
    title = models.CharField(max_length=120)
    assessment = models.TextField()
    recommendations = models.TextField(help_text="Advice and next steps the patient will see")
    prescription = models.TextField(blank=True)
    trend = models.CharField("condition", max_length=10, choices=Trend.choices)
    follow_up = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class Order(models.Model):
    class Service(models.TextChoices):
        CT_SCAN = "ct_scan", "CT scan"
        PET_SCAN = "pet_scan", "PET scan"
        MRI = "mri", "MRI"
        XRAY = "xray", "X-ray"
        ULTRASOUND = "ultrasound", "Ultrasound"
        BLOOD_PANEL = "blood_panel", "Blood panel"
        URINALYSIS = "urinalysis", "Urinalysis"
        ECG = "ecg", "ECG"
        STRESS_TEST = "stress_test", "Cardiac stress test"
        VACCINATION = "vaccination", "Vaccination"
        QUARANTINE = "quarantine", "Quarantine screening"

    class Priority(models.TextChoices):
        ROUTINE = "routine", "Routine"
        URGENT = "urgent", "Urgent"
        STAT = "stat", "STAT"

    class Status(models.TextChoices):
        ORDERED = "ordered", "Ordered"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    SERVICE_DEPARTMENTS = {
        "ct_scan": "radiology",
        "pet_scan": "radiology",
        "mri": "radiology",
        "xray": "radiology",
        "ultrasound": "radiology",
        "blood_panel": "laboratory",
        "urinalysis": "laboratory",
        "ecg": "cardiology",
        "stress_test": "cardiology",
        "vaccination": "infectious-disease",
        "quarantine": "infectious-disease",
    }

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="orders")
    ordered_by = models.ForeignKey(DoctorProfile, on_delete=models.PROTECT, related_name="orders")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="orders")
    service = models.CharField(max_length=20, choices=Service.choices)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.ROUTINE)
    clinical_notes = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ORDERED)
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="handled_orders"
    )
    result_summary = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_service_display()} for {self.patient}"

    @property
    def is_open(self):
        return self.status in (self.Status.ORDERED, self.Status.IN_PROGRESS)

    def start(self, user):
        self.status = self.Status.IN_PROGRESS
        self.handled_by = user
        self.started_at = timezone.now()
        self.save(update_fields=["status", "handled_by", "started_at"])

    def complete(self, user, summary):
        self.status = self.Status.COMPLETED
        self.handled_by = user
        self.result_summary = summary
        self.started_at = self.started_at or timezone.now()
        self.completed_at = timezone.now()
        self.save(update_fields=["status", "handled_by", "result_summary", "started_at", "completed_at"])


class Message(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_messages")
    body = models.TextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Message from {self.sender} about {self.patient}"


class AuditEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=60, db_index=True)
    summary = models.CharField(max_length=255)
    patient = models.ForeignKey(Patient, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_events")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"
