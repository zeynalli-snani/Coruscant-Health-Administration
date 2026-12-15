from clinic.models import AuditEvent


def client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR") or None


def record(request, action, summary, patient=None, actor=None):
    user = actor or getattr(request, "user", None)
    AuditEvent.objects.create(
        actor=user if user is not None and user.is_authenticated else None,
        action=action,
        summary=summary[:255],
        patient=patient,
        ip_address=client_ip(request) if request is not None else None,
    )
