from django.contrib import admin

from clinic.models import AuditEvent, Department, DepartmentStaff, DoctorProfile, Message, Order, Patient, Reading, Report


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ["record_number", "first_name", "last_name", "district", "source", "primary_doctor", "created_at"]
    list_filter = ["source", "triage", "sex"]
    search_fields = ["record_number", "first_name", "last_name"]
    exclude = ["device_token_hash"]


@admin.register(Reading)
class ReadingAdmin(admin.ModelAdmin):
    list_display = ["patient", "recorded_at", "heart_rate", "systolic", "diastolic", "glucose", "spo2", "temperature", "source"]
    list_filter = ["source"]
    date_hierarchy = "recorded_at"


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["service", "patient", "department", "priority", "status", "created_at"]
    list_filter = ["status", "priority", "department"]


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ["created_at", "actor", "action", "summary", "ip_address"]
    list_filter = ["action"]
    search_fields = ["summary"]

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False


admin.site.register([Department, DoctorProfile, DepartmentStaff, Report, Message])
