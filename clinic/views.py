from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, Max, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.models import User
from accounts.permissions import role_required
from clinic.forms import AssignDoctorForm, CompleteOrderForm, IntakeForm, MessageForm, OrderForm, ReadingUploadForm, ReportForm
from clinic.models import AuditEvent, Department, Message, Order, Patient, Reading, Report, hash_token
from clinic.services import audit, vitals
from clinic.services.access import can_message, can_write_clinical, patient_for, visible_patients
from clinic.services.readings import ReadingImportError, rows_from_json, rows_from_upload, save_readings
from documents.forms import DocumentUploadForm
from documents.models import Document
from documents.validation import inspect_upload

PATIENT, DOCTOR, DEPARTMENT, EMERGENCY, ADMIN = (
    User.Role.PATIENT,
    User.Role.DOCTOR,
    User.Role.DEPARTMENT,
    User.Role.EMERGENCY,
    User.Role.ADMIN,
)
CHART_DAYS = 90


def home(request):
    if request.user.is_authenticated and request.user.is_approved:
        return redirect("dashboard")
    return render(request, "clinic/home.html")


@require_GET
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return JsonResponse({"status": "ok", "database": "ok", "version": settings.APP_VERSION})
    except Exception:
        return JsonResponse({"status": "error", "database": "unreachable", "version": settings.APP_VERSION}, status=503)


@login_required
def dashboard(request):
    user = request.user
    if not user.is_approved:
        raise PermissionDenied("Your account has not been approved yet.")
    if user.is_administrator:
        return admin_dashboard(request)
    if user.is_doctor:
        return doctor_dashboard(request)
    if user.is_department:
        return redirect("clinic:orders")
    if user.is_emergency:
        return redirect("clinic:intake")
    return patient_dashboard(request)


def patient_summary(patient):
    readings = list(patient.readings.filter(recorded_at__gte=timezone.now() - timedelta(days=CHART_DAYS)))
    cards = vitals.latest_values(readings)
    return {
        "readings": readings,
        "cards": cards,
        "trend": vitals.assess_trend(patient),
        "chart": vitals.chart_series(readings),
        "alerts": [card for card in cards if card["status"] in ("warning", "critical")],
    }


def patient_dashboard(request):
    patient = get_object_or_404(Patient, user=request.user)
    summary = patient_summary(patient)
    context = {
        "patient": patient,
        **summary,
        "latest_report": patient.reports.select_related("doctor__user").first(),
        "reports": patient.reports.select_related("doctor__user")[:5],
        "orders": patient.orders.select_related("department")[:6],
        "documents": patient.documents.select_related("uploaded_by")[:5],
        "recent_messages": list(patient.messages.select_related("sender").order_by("-created_at")[:3])[::-1],
        "upload_form": ReadingUploadForm(),
    }
    return render(request, "clinic/patient_dashboard.html", context)


def doctor_dashboard(request):
    doctor = request.user.doctor_profile
    patients = (
        visible_patients(request.user)
        .annotate(last_reading=Max("readings__recorded_at"), open_orders=Count("orders", filter=Q(orders__status__in=["ordered", "in_progress"]), distinct=True))
        .order_by("-last_reading")
    )
    rows = []
    for patient in patients[:50]:
        latest = patient.readings.first()
        cards = vitals.latest_values([latest] if latest else [])
        flagged = [c for c in cards if c["status"] in ("warning", "critical")]
        rows.append(
            {
                "patient": patient,
                "trend": vitals.assess_trend(patient)["overall"],
                "flags": flagged,
                "critical": any(c["status"] == "critical" for c in flagged),
            }
        )
    rows.sort(key=lambda row: (not row["critical"], not row["flags"], row["patient"].last_name))
    context = {
        "doctor": doctor,
        "rows": rows,
        "attention": sum(1 for row in rows if row["flags"]),
        "worsening": sum(1 for row in rows if row["trend"] == "worsening"),
        "results": Order.objects.filter(ordered_by=doctor, status=Order.Status.COMPLETED).select_related("patient", "department")[:6],
        "waiting": Order.objects.filter(ordered_by=doctor, status__in=[Order.Status.ORDERED, Order.Status.IN_PROGRESS]).count(),
        "inbox": Message.objects.filter(patient__primary_doctor=doctor)
        .exclude(sender=request.user)
        .select_related("patient", "sender")
        .order_by("-created_at")[:6],
    }
    return render(request, "clinic/doctor_dashboard.html", context)


def admin_dashboard(request):
    now = timezone.now()
    context = {
        "pending": User.objects.filter(status=User.Status.PENDING).select_related("doctor_profile").order_by("date_joined")[:6],
        "pending_count": User.objects.filter(status=User.Status.PENDING).count(),
        "patients": Patient.objects.count(),
        "doctors": User.objects.filter(role=DOCTOR, status=User.Status.APPROVED).count(),
        "readings_today": Reading.objects.filter(recorded_at__gte=now - timedelta(days=1)).count(),
        "open_orders": Order.objects.filter(status__in=[Order.Status.ORDERED, Order.Status.IN_PROGRESS]).count(),
        "intakes_today": Patient.objects.filter(source=Patient.Source.EMERGENCY, created_at__gte=now - timedelta(days=1)).count(),
        "unassigned": Patient.objects.filter(primary_doctor__isnull=True).count(),
        "events": audit_feed(),
    }
    return render(request, "clinic/admin_dashboard.html", context)


def audit_feed():
    return AuditEvent.objects.select_related("actor")[:8]


@role_required(DOCTOR, ADMIN)
def patient_list(request):
    patients = visible_patients(request.user).annotate(last_reading=Max("readings__recorded_at"))
    query = request.GET.get("q", "").strip()
    source = request.GET.get("source", "")
    if query:
        patients = patients.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(record_number__icontains=query) | Q(district__icontains=query)
        )
    if source in Patient.Source.values:
        patients = patients.filter(source=source)
    if request.GET.get("unassigned"):
        patients = patients.filter(primary_doctor__isnull=True)
    page = Paginator(patients.order_by("last_name", "first_name"), 20).get_page(request.GET.get("page"))
    return render(request, "clinic/patient_list.html", {"page": page, "q": query, "source": source, "sources": Patient.Source.choices})


@role_required(DOCTOR, ADMIN, PATIENT)
def patient_detail(request, pk):
    patient = patient_for(request.user, pk)
    if request.user.is_patient:
        return redirect("dashboard")
    tab = request.GET.get("tab", "overview")
    summary = patient_summary(patient)
    audit.record(request, "patient.viewed", f"Opened the record of {patient.full_name}", patient=patient)
    context = {
        "patient": patient,
        "tab": tab,
        **summary,
        "table": Paginator(patient.readings.all(), 25).get_page(request.GET.get("page")),
        "reports": patient.reports.select_related("doctor__user"),
        "orders": patient.orders.select_related("department", "ordered_by__user", "handled_by"),
        "documents": patient.documents.select_related("uploaded_by", "order"),
        "thread": patient.messages.select_related("sender"),
        "can_write": can_write_clinical(request.user, patient),
        "can_message": can_message(request.user, patient),
        "report_form": ReportForm(initial={"trend": suggested_trend(summary["trend"])}),
        "order_form": OrderForm(),
        "document_form": DocumentUploadForm(),
        "message_form": MessageForm(),
        "assign_form": AssignDoctorForm(initial={"primary_doctor": patient.primary_doctor}),
        "upload_form": ReadingUploadForm(),
    }
    return render(request, "clinic/patient_detail.html", context)


def suggested_trend(trend):
    return trend["overall"] if trend["overall"] in Report.Trend.values else Report.Trend.STABLE


@require_POST
@role_required(ADMIN)
def assign_doctor(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    form = AssignDoctorForm(request.POST)
    if form.is_valid():
        patient.primary_doctor = form.cleaned_data["primary_doctor"]
        patient.save(update_fields=["primary_doctor"])
        audit.record(request, "patient.assigned", f"Primary doctor of {patient.full_name} set to {patient.primary_doctor or 'nobody'}", patient=patient)
        messages.success(request, "Primary doctor updated.")
    return redirect(patient.get_absolute_url())


@require_POST
@role_required(PATIENT, DOCTOR, ADMIN)
def upload_readings(request, pk):
    patient = patient_for(request.user, pk)
    if not (request.user.is_patient or can_write_clinical(request.user, patient)):
        raise PermissionDenied
    form = ReadingUploadForm(request.POST, request.FILES)
    back = redirect("dashboard") if request.user.is_patient else redirect(f"{patient.get_absolute_url()}?tab=readings")
    if not form.is_valid():
        messages.error(request, " ".join(form.errors.get("file", ["Choose a file to upload."])))
        return back
    try:
        rows = rows_from_upload(form.cleaned_data["file"])
    except ReadingImportError as error:
        messages.error(request, str(error))
        return back
    source = Reading.Source.UPLOAD if request.user.is_patient else Reading.Source.MANUAL
    result = save_readings(patient, rows, source)
    if not result.ok:
        shown = result.errors[:5]
        more = len(result.errors) - len(shown)
        messages.error(request, "Nothing was saved. " + " · ".join(shown) + (f" · and {more} more" if more > 0 else ""))
        return back
    audit.record(request, "reading.uploaded", f"Uploaded {result.created} readings for {patient.full_name}", patient=patient)
    note = f" ({result.duplicates} already on file were skipped)" if result.duplicates else ""
    messages.success(request, f"Saved {result.created} readings{note}.")
    return back


@role_required(PATIENT)
def device(request):
    patient = get_object_or_404(Patient, user=request.user)
    token = None
    if request.method == "POST":
        if request.POST.get("action") == "revoke":
            patient.revoke_device_token()
            audit.record(request, "device.revoked", "Device token revoked", patient=patient)
            messages.success(request, "Your device can no longer send readings.")
            return redirect("clinic:device")
        token = patient.issue_device_token()
        audit.record(request, "device.issued", "New device token issued", patient=patient)
    last_sync = patient.readings.filter(source=Reading.Source.DEVICE).aggregate(last=Max("created_at"))["last"]
    endpoint = request.build_absolute_uri("/api/device/readings/")
    return render(request, "clinic/device.html", {"patient": patient, "token": token, "endpoint": endpoint, "last_sync": last_sync})


@csrf_exempt
@require_POST
def device_readings_api(request):
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer ") or len(header) < 20:
        return JsonResponse({"error": "Send your device token as 'Authorization: Bearer <token>'"}, status=401)
    patient = Patient.objects.filter(device_token_hash=hash_token(header[7:].strip())).select_related("user").first()
    if patient is None or not (patient.user and patient.user.is_approved):
        return JsonResponse({"error": "This device token is not valid"}, status=401)
    if len(request.body) > 2 * 1024 * 1024:
        return JsonResponse({"error": "Send at most 2 MB per request"}, status=413)
    try:
        rows = rows_from_json(request.body.decode("utf-8"))
    except (ReadingImportError, UnicodeDecodeError) as error:
        return JsonResponse({"error": str(error)}, status=400)
    result = save_readings(patient, rows, Reading.Source.DEVICE)
    if not result.ok:
        return JsonResponse({"error": "Nothing was saved", "details": result.errors[:50]}, status=400)
    if result.created:
        audit.record(request, "device.sync", f"Device sent {result.created} readings", patient=patient, actor=patient.user)
    return JsonResponse({"created": result.created, "duplicates": result.duplicates}, status=201)


@require_POST
@role_required(DOCTOR, ADMIN)
def create_report(request, pk):
    patient = patient_for(request.user, pk)
    if not request.user.is_doctor:
        raise PermissionDenied("Only doctors can write reports.")
    form = ReportForm(request.POST)
    if form.is_valid():
        report = form.save(commit=False)
        report.patient = patient
        report.doctor = request.user.doctor_profile
        report.save()
        audit.record(request, "report.created", f"Report '{report.title}' written for {patient.full_name}", patient=patient)
        messages.success(request, "Report saved. The patient can read it now.")
    else:
        messages.error(request, "The report was not saved: " + "; ".join(f"{k}: {' '.join(v)}" for k, v in form.errors.items()))
    return redirect(f"{patient.get_absolute_url()}?tab=reports")


@require_POST
@role_required(DOCTOR)
def create_order(request, pk):
    patient = patient_for(request.user, pk)
    form = OrderForm(request.POST)
    if form.is_valid():
        order = form.save(commit=False)
        order.patient = patient
        order.ordered_by = request.user.doctor_profile
        order.department = Department.objects.get(slug=Order.SERVICE_DEPARTMENTS[order.service])
        order.save()
        audit.record(request, "order.created", f"{order.get_service_display()} ordered for {patient.full_name}", patient=patient)
        messages.success(request, f"{order.get_service_display()} sent to {order.department}.")
    else:
        messages.error(request, "The order was not sent. Check the service and priority.")
    return redirect(f"{patient.get_absolute_url()}?tab=orders")


def department_orders(user):
    orders = Order.objects.select_related("patient", "department", "ordered_by__user", "handled_by")
    if user.is_department:
        return orders.filter(department=user.staff_profile.department)
    if user.is_doctor:
        return orders.filter(ordered_by=user.doctor_profile)
    return orders


@role_required(DEPARTMENT, DOCTOR, ADMIN)
def orders(request):
    status = request.GET.get("status", "open")
    queue = department_orders(request.user)
    counts = {
        "open": queue.filter(status__in=[Order.Status.ORDERED, Order.Status.IN_PROGRESS]).count(),
        "completed": queue.filter(status=Order.Status.COMPLETED).count(),
        "all": queue.count(),
    }
    if status == "open":
        queue = queue.filter(status__in=[Order.Status.ORDERED, Order.Status.IN_PROGRESS])
    elif status == "completed":
        queue = queue.filter(status=Order.Status.COMPLETED)
    priority_rank = {"stat": 0, "urgent": 1, "routine": 2}
    items = sorted(queue[:200], key=lambda o: (o.status == "completed", priority_rank.get(o.priority, 3), o.created_at))
    department = getattr(getattr(request.user, "staff_profile", None), "department", None)
    return render(request, "clinic/orders.html", {"orders": items, "status": status, "counts": counts, "department": department})


def order_for(user, pk):
    order = get_object_or_404(Order.objects.select_related("patient", "department", "ordered_by__user", "handled_by"), pk=pk)
    if not department_orders(user).filter(pk=order.pk).exists():
        raise PermissionDenied("This order belongs to another department.")
    return order


@role_required(DEPARTMENT, DOCTOR, ADMIN)
def order_detail(request, pk):
    order = order_for(request.user, pk)
    return render(
        request,
        "clinic/order_detail.html",
        {"order": order, "form": CompleteOrderForm(), "documents": order.documents.all(), "can_handle": request.user.is_department and order.is_open},
    )


@require_POST
@role_required(DEPARTMENT)
def start_order(request, pk):
    order = order_for(request.user, pk)
    if order.status == Order.Status.ORDERED:
        order.start(request.user)
        audit.record(request, "order.started", f"Started {order.get_service_display()} for {order.patient.full_name}", patient=order.patient)
        messages.success(request, "Marked as in progress.")
    return redirect("clinic:order_detail", pk=order.pk)


@require_POST
@role_required(DEPARTMENT)
def complete_order(request, pk):
    order = order_for(request.user, pk)
    if not order.is_open:
        messages.error(request, "This order is already closed.")
        return redirect("clinic:order_detail", pk=order.pk)
    form = CompleteOrderForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, "clinic/order_detail.html", {"order": order, "form": form, "documents": order.documents.all(), "can_handle": True})
    upload = form.cleaned_data.get("file")
    if upload:
        try:
            data, content_type, name = inspect_upload(upload)
        except ValidationError as error:
            form.add_error("file", error)
            return render(request, "clinic/order_detail.html", {"order": order, "form": form, "documents": order.documents.all(), "can_handle": True})
        Document.store(
            patient=order.patient,
            order=order,
            uploaded_by=request.user,
            title=f"{order.get_service_display()} result",
            category=Document.Category.IMAGING if order.department.slug == "radiology" else Document.Category.LAB_RESULT,
            original_name=name,
            content_type=content_type,
            data=data,
        )
    order.complete(request.user, form.cleaned_data["result_summary"])
    audit.record(request, "order.completed", f"Results uploaded for {order.get_service_display()} of {order.patient.full_name}", patient=order.patient)
    messages.success(request, "Results sent to the ordering doctor.")
    return redirect("clinic:orders")


@require_POST
@role_required(PATIENT, DOCTOR)
def send_message(request, pk):
    patient = patient_for(request.user, pk)
    if not can_message(request.user, patient):
        raise PermissionDenied("You can't message about this patient.")
    form = MessageForm(request.POST)
    if form.is_valid():
        Message.objects.create(patient=patient, sender=request.user, body=form.cleaned_data["body"].strip())
        audit.record(request, "message.sent", f"Message about {patient.full_name}", patient=patient)
    if request.user.is_patient:
        return redirect("clinic:messages")
    return redirect(f"{patient.get_absolute_url()}?tab=messages")


@role_required(PATIENT)
def patient_messages(request):
    patient = get_object_or_404(Patient, user=request.user)
    return render(request, "clinic/patient_messages.html", {"patient": patient, "thread": patient.messages.select_related("sender"), "form": MessageForm()})


@role_required(PATIENT)
def patient_records(request):
    patient = get_object_or_404(Patient, user=request.user)
    return render(
        request,
        "clinic/patient_records.html",
        {
            "patient": patient,
            "reports": patient.reports.select_related("doctor__user"),
            "orders": patient.orders.select_related("department"),
            "documents": patient.documents.select_related("uploaded_by"),
            "table": Paginator(patient.readings.all(), 25).get_page(request.GET.get("page")),
            "document_form": DocumentUploadForm(),
            "upload_form": ReadingUploadForm(),
            "tab": request.GET.get("tab", "reports"),
        },
    )


@role_required(EMERGENCY, ADMIN)
def intake(request):
    form = IntakeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        patient = form.save(commit=False)
        age = form.cleaned_data.get("approximate_age")
        if not patient.date_of_birth and age is not None:
            today = date.today()
            patient.date_of_birth = date(today.year - age, 1, 1)
        patient.source = Patient.Source.EMERGENCY
        patient.created_by = request.user
        patient.save()
        audit.record(request, "patient.intake", f"Emergency intake of {patient.full_name} ({patient.get_triage_display()})", patient=patient)
        messages.success(request, f"{patient.full_name} added as {patient.record_number}.")
        return redirect("clinic:intake")
    recent = Patient.objects.filter(source=Patient.Source.EMERGENCY).select_related("primary_doctor__user")
    if request.user.is_emergency:
        recent = recent.filter(created_by=request.user)
    since = timezone.now() - timedelta(hours=24)
    return render(
        request,
        "clinic/intake.html",
        {"form": form, "recent": recent.order_by("-created_at")[:12], "today": recent.filter(created_at__gte=since).count()},
    )

