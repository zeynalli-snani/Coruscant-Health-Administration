from django.urls import path

from documents import views

app_name = "documents"

urlpatterns = [
    path("patients/<int:patient_pk>/upload/", views.upload, name="upload"),
    path("<uuid:pk>/", views.download, name="download"),
    path("<uuid:pk>/delete/", views.delete, name="delete"),
]
