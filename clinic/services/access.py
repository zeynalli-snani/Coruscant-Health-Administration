from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404

from clinic.models import Patient


def visible_patients(user):
    patients = Patient.objects.select_related("primary_doctor__user", "user")
    if not user.is_authenticated or not user.is_approved:
        return patients.none()
    if user.is_administrator:
        return patients
    if user.is_doctor:
        doctor = user.doctor_profile
        return patients.filter(Q(primary_doctor=doctor) | Q(orders__ordered_by=doctor) | Q(reports__doctor=doctor)).distinct()
    if user.is_department:
        return patients.filter(orders__department=user.staff_profile.department).distinct()
    if user.is_emergency:
        return patients.filter(created_by=user)
    if user.is_patient:
        return patients.filter(user=user)
    return patients.none()


def patient_for(user, pk):
    patient = get_object_or_404(Patient, pk=pk)
    if not visible_patients(user).filter(pk=patient.pk).exists():
        raise PermissionDenied("You are not part of this patient's care team.")
    return patient


def can_write_clinical(user, patient):
    if user.is_administrator:
        return True
    return user.is_doctor and visible_patients(user).filter(pk=patient.pk).exists()


def can_message(user, patient):
    if user.is_patient:
        return patient.user_id == user.id
    return user.is_doctor and patient.primary_doctor_id == getattr(getattr(user, "doctor_profile", None), "id", None)
