from django.contrib.auth.views import LogoutView
from django.urls import path

from accounts import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("register/sent/", views.registered, name="registered"),
    path("admin/approvals/", views.approvals, name="approvals"),
    path("admin/approvals/<int:pk>/", views.review, name="review"),
    path("admin/people/", views.people, name="people"),
    path("admin/people/new/", views.create_staff, name="create_staff"),
    path("admin/system/", views.system, name="system"),
]
