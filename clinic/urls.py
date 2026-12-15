from django.urls import path

from clinic import views

app_name = "clinic"

urlpatterns = [
    path("patients/", views.patient_list, name="patients"),
    path("patients/<int:pk>/", views.patient_detail, name="patient_detail"),
    path("patients/<int:pk>/assign/", views.assign_doctor, name="assign_doctor"),
    path("patients/<int:pk>/readings/", views.upload_readings, name="upload_readings"),
    path("patients/<int:pk>/reports/", views.create_report, name="create_report"),
    path("patients/<int:pk>/orders/", views.create_order, name="create_order"),
    path("patients/<int:pk>/messages/", views.send_message, name="send_message"),
    path("orders/", views.orders, name="orders"),
    path("orders/<int:pk>/", views.order_detail, name="order_detail"),
    path("orders/<int:pk>/start/", views.start_order, name="start_order"),
    path("orders/<int:pk>/complete/", views.complete_order, name="complete_order"),
    path("records/", views.patient_records, name="records"),
    path("messages/", views.patient_messages, name="messages"),
    path("device/", views.device, name="device"),
    path("intake/", views.intake, name="intake"),
]
