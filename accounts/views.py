import platform
from datetime import timedelta

import django
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.core.paginator import Paginator
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.forms import LoginForm, RegistrationForm, ReviewForm, StaffAccountForm
from accounts.models import User
from accounts.permissions import role_required
from clinic.models import AuditEvent, Order, Patient, Reading, Report
from clinic.services import audit
from documents.models import Document

ADMIN = User.Role.ADMIN


class LoginView(auth_views.LoginView):
    form_class = LoginForm
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        audit.record(self.request, "auth.login", f"{form.get_user().email} signed in")
        return response


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        audit.record(request, "auth.register", f"{user.email} registered as {user.get_role_display().lower()}", actor=user)
        return redirect("accounts:registered")
    return render(request, "accounts/register.html", {"form": form})


def registered(request):
    return render(request, "accounts/registered.html")


@role_required(ADMIN)
def approvals(request):
    pending = (
        User.objects.filter(status=User.Status.PENDING)
        .select_related("patient_profile", "doctor_profile__department")
        .order_by("date_joined")
    )
    recent = User.objects.filter(reviewed_at__isnull=False).select_related("reviewed_by").order_by("-reviewed_at")[:8]
    return render(request, "accounts/approvals.html", {"pending": pending, "recent": recent, "review_form": ReviewForm()})


@require_POST
@role_required(ADMIN)
def review(request, pk):
    applicant = get_object_or_404(User, pk=pk, status=User.Status.PENDING)
    form = ReviewForm(request.POST)
    if not form.is_valid():
        for errors in form.errors.values():
            messages.error(request, " ".join(errors))
        return redirect("accounts:approvals")
    approved = form.cleaned_data["decision"] == "approve"
    applicant.review(request.user, approved, form.cleaned_data.get("note", ""))
    if approved and applicant.is_patient and form.cleaned_data.get("primary_doctor"):
        Patient.objects.filter(user=applicant).update(primary_doctor=form.cleaned_data["primary_doctor"])
    verb = "approved" if approved else "rejected"
    audit.record(request, f"account.{verb}", f"{applicant.email} ({applicant.get_role_display().lower()}) was {verb}")
    messages.success(request, f"{applicant} was {verb}.")
    return redirect("accounts:approvals")


@role_required(ADMIN)
def people(request):
    users = User.objects.select_related("doctor_profile", "staff_profile__department").order_by("role", "last_name")
    role = request.GET.get("role", "")
    status = request.GET.get("status", "")
    query = request.GET.get("q", "").strip()
    if role in User.Role.values:
        users = users.filter(role=role)
    if status in User.Status.values:
        users = users.filter(status=status)
    if query:
        users = users.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(email__icontains=query))
    page = Paginator(users, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "accounts/people.html",
        {"page": page, "roles": User.Role.choices, "statuses": User.Status.choices, "role": role, "status": status, "q": query},
    )


@role_required(ADMIN)
def create_staff(request):
    form = StaffAccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(request.user)
        audit.record(request, "account.created", f"Created {user.get_role_display().lower()} account for {user.email}")
        messages.success(request, f"Account created for {user}. Share the temporary password with them in person.")
        return redirect("accounts:people")
    return render(request, "accounts/staff_form.html", {"form": form})


def pending_migrations():
    executor = MigrationExecutor(connection)
    return executor.migration_plan(executor.loader.graph.leaf_nodes())


@role_required(ADMIN)
def system(request):
    now = timezone.now()
    day_ago = now - timedelta(days=1)
    role_counts = dict(User.objects.filter(status=User.Status.APPROVED).values_list("role").annotate(n=Count("id")))
    docs = Document.objects.aggregate(count=Count("id"), size=Sum("size"))
    applied = connection.introspection.table_names()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        database_ok = True
    except Exception:
        database_ok = False
    open_orders = (
        Order.objects.filter(status__in=[Order.Status.ORDERED, Order.Status.IN_PROGRESS])
        .values("department__name")
        .annotate(n=Count("id"))
        .order_by("department__name")
    )
    events = AuditEvent.objects.select_related("actor", "patient")
    action = request.GET.get("action", "")
    if action:
        events = events.filter(action__startswith=action)
    context = {
        "version": settings.APP_VERSION,
        "python": platform.python_version(),
        "django": django.get_version(),
        "database_vendor": connection.vendor,
        "database_ok": database_ok,
        "table_count": len(applied),
        "pending_migrations": pending_migrations(),
        "role_counts": [(label, role_counts.get(value, 0)) for value, label in User.Role.choices],
        "pending_accounts": User.objects.filter(status=User.Status.PENDING).count(),
        "patients": Patient.objects.count(),
        "readings_today": Reading.objects.filter(recorded_at__gte=day_ago).count(),
        "readings_total": Reading.objects.count(),
        "reports_week": Report.objects.filter(created_at__gte=now - timedelta(days=7)).count(),
        "open_orders": open_orders,
        "documents": docs["count"] or 0,
        "documents_size": docs["size"] or 0,
        "events": Paginator(events, 30).get_page(request.GET.get("page")),
        "action": action,
        "actions": ["auth", "account", "patient", "reading", "report", "order", "document", "message", "device"],
    }
    return render(request, "accounts/system.html", context)
