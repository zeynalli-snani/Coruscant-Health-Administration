from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import role_required
from clinic.services import audit
from clinic.services.access import patient_for, visible_patients
from documents.crypto import DecryptionError
from documents.forms import DocumentUploadForm
from documents.models import Document

ROLES = (User.Role.PATIENT, User.Role.DOCTOR, User.Role.DEPARTMENT, User.Role.ADMIN)


def can_read(user, document):
    if user.is_department:
        return document.order_id is not None and document.order.department_id == user.staff_profile.department_id
    return visible_patients(user).filter(pk=document.patient_id).exists()


@require_POST
@role_required(User.Role.PATIENT, User.Role.DOCTOR, User.Role.ADMIN)
def upload(request, patient_pk):
    patient = patient_for(request.user, patient_pk)
    form = DocumentUploadForm(request.POST, request.FILES)
    target = redirect("/records/?tab=documents" if request.user.is_patient else f"{patient.get_absolute_url()}?tab=documents")
    if not form.is_valid():
        for errors in form.errors.values():
            messages.error(request, " ".join(errors))
        return target
    data, content_type, name = form.payload
    document = Document.store(
        patient=patient,
        uploaded_by=request.user,
        title=form.cleaned_data["title"],
        category=form.cleaned_data["category"],
        original_name=name,
        content_type=content_type,
        data=data,
    )
    audit.record(request, "document.uploaded", f"Uploaded '{document.title}' ({document.size} bytes, encrypted)", patient=patient)
    messages.success(request, f"'{document.title}' was encrypted and stored.")
    return target


@role_required(*ROLES)
def download(request, pk):
    document = get_object_or_404(Document.objects.select_related("order", "patient"), pk=pk)
    if not can_read(request.user, document):
        raise PermissionDenied("You don't have access to this document.")
    try:
        data = document.decrypt()
    except DecryptionError:
        audit.record(request, "document.integrity_failed", f"Integrity check failed for '{document.title}'", patient=document.patient)
        return HttpResponse("This document failed its integrity check and was not returned.", status=500, content_type="text/plain")
    audit.record(request, "document.downloaded", f"Downloaded '{document.title}'", patient=document.patient)
    inline = request.GET.get("view") == "1" and document.content_type in ("application/pdf", "image/png", "image/jpeg")
    response = HttpResponse(data, content_type=document.content_type)
    disposition = "inline" if inline else "attachment"
    safe = document.original_name.replace('"', "").replace("\r", "").replace("\n", "")
    response["Content-Disposition"] = f'{disposition}; filename="{safe}"'
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_POST
@role_required(User.Role.PATIENT, User.Role.DOCTOR, User.Role.ADMIN)
def delete(request, pk):
    document = get_object_or_404(Document, pk=pk)
    if not can_read(request.user, document) or not (request.user.is_administrator or document.uploaded_by_id == request.user.id):
        raise PermissionDenied("Only the person who uploaded this document can delete it.")
    patient = document.patient
    title = document.title
    document.delete()
    audit.record(request, "document.deleted", f"Deleted '{title}'", patient=patient)
    messages.success(request, f"'{title}' was deleted.")
    if request.user.is_patient:
        return redirect("/records/?tab=documents")
    return redirect(f"{patient.get_absolute_url()}?tab=documents")
