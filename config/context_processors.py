from django.conf import settings
from django.urls import reverse

from accounts.models import User

NAVIGATION = {
    User.Role.PATIENT: [
        ("My health", "dashboard", "heart"),
        ("Records", "clinic:records", "folder"),
        ("Messages", "clinic:messages", "chat"),
        ("Device", "clinic:device", "watch"),
    ],
    User.Role.DOCTOR: [
        ("Overview", "dashboard", "grid"),
        ("Patients", "clinic:patients", "users"),
        ("My orders", "clinic:orders", "clipboard"),
    ],
    User.Role.DEPARTMENT: [("Order queue", "clinic:orders", "clipboard")],
    User.Role.EMERGENCY: [("Quick intake", "clinic:intake", "siren")],
    User.Role.ADMIN: [
        ("Overview", "dashboard", "grid"),
        ("Approvals", "accounts:approvals", "check"),
        ("People", "accounts:people", "users"),
        ("Patients", "clinic:patients", "folder"),
        ("Orders", "clinic:orders", "clipboard"),
        ("Intake", "clinic:intake", "siren"),
        ("System", "accounts:system", "pulse"),
    ],
}


def navigation(request):
    user = getattr(request, "user", None)
    items = []
    pending = 0
    if user is not None and user.is_authenticated and user.is_approved:
        role = User.Role.ADMIN if user.is_administrator else user.role
        for label, name, icon in NAVIGATION.get(role, []):
            url = reverse(name)
            active = request.path == url or (url not in ("/dashboard/",) and request.path.startswith(url))
            items.append({"label": label, "url": url, "icon": icon, "active": active})
        if user.is_administrator:
            pending = User.objects.filter(status=User.Status.PENDING).count()
    return {"nav_items": items, "pending_approvals": pending, "app_version": settings.APP_VERSION}
