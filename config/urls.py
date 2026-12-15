from django.contrib import admin
from django.urls import include, path

from clinic import views as clinic_views

admin.site.site_header = "Coruscant Health Administration"
admin.site.site_title = "CHA data admin"

urlpatterns = [
    path("", clinic_views.home, name="home"),
    path("dashboard/", clinic_views.dashboard, name="dashboard"),
    path("health/", clinic_views.health, name="health"),
    path("api/device/readings/", clinic_views.device_readings_api, name="device_api"),
    path("accounts/", include("accounts.urls")),
    path("documents/", include("documents.urls")),
    path("django-admin/", admin.site.urls),
    path("", include("clinic.urls")),
]

handler403 = "config.errors.forbidden"
handler404 = "config.errors.not_found"
handler500 = "config.errors.server_error"
