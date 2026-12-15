from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.db import transaction

from accounts.models import User
from clinic.models import Department, DepartmentStaff, DoctorProfile, Patient

BLOOD_TYPES = [("", "Not sure")] + [(t, t) for t in ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+")]


class LoginForm(AuthenticationForm):
    username = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}))

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "That email and password don't match an account.",
        "pending": "Your account is waiting for an administrator to approve it. You'll be able to sign in once it's approved.",
        "rejected": "Your registration was not approved. Contact the Coruscant Health office if you think this is a mistake.",
    }

    def clean_username(self):
        return self.cleaned_data["username"].lower()

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.status == User.Status.PENDING:
            raise forms.ValidationError(self.error_messages["pending"], code="pending")
        if user.status == User.Status.REJECTED:
            raise forms.ValidationError(self.error_messages["rejected"], code="rejected")


class RegistrationForm(forms.Form):
    role = forms.ChoiceField(
        choices=[(User.Role.PATIENT, "Patient"), (User.Role.DOCTOR, "Doctor")],
        widget=forms.RadioSelect,
        initial=User.Role.PATIENT,
    )
    first_name = forms.CharField(max_length=80)
    last_name = forms.CharField(max_length=80)
    email = forms.EmailField()
    phone = forms.CharField(max_length=40, required=False)
    password1 = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Repeat password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    date_of_birth = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    sex = forms.ChoiceField(choices=Patient.Sex.choices, required=False, initial=Patient.Sex.UNKNOWN)
    blood_type = forms.ChoiceField(choices=BLOOD_TYPES, required=False)
    district = forms.CharField(max_length=80, required=False)
    allergies = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    specialty = forms.CharField(max_length=80, required=False)
    license_number = forms.CharField(max_length=40, required=False, label="Medical license number")
    department = forms.ModelChoiceField(queryset=Department.objects.all(), required=False)

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean_license_number(self):
        number = self.cleaned_data.get("license_number", "").strip().upper()
        if number and DoctorProfile.objects.filter(license_number=number).exists():
            raise forms.ValidationError("This license number is already registered.")
        return number

    def clean(self):
        data = super().clean()
        if data.get("password1") and data.get("password2") and data["password1"] != data["password2"]:
            self.add_error("password2", "The passwords don't match.")
        if data.get("role") == User.Role.PATIENT and not data.get("date_of_birth"):
            self.add_error("date_of_birth", "We need your date of birth to match your records.")
        if data.get("role") == User.Role.DOCTOR:
            for field in ("specialty", "license_number"):
                if not data.get(field):
                    self.add_error(field, "Required for doctors.")
        if data.get("password1") and not self.errors.get("password1"):
            candidate = User(email=data.get("email", ""), first_name=data.get("first_name", ""), last_name=data.get("last_name", ""))
            try:
                password_validation.validate_password(data["password1"], candidate)
            except forms.ValidationError as error:
                self.add_error("password1", error)
        return data

    @transaction.atomic
    def save(self):
        data = self.cleaned_data
        user = User.objects.create_user(
            email=data["email"],
            password=data["password1"],
            first_name=data["first_name"],
            last_name=data["last_name"],
            phone=data.get("phone", ""),
            role=data["role"],
            status=User.Status.PENDING,
        )
        if user.is_patient:
            Patient.objects.create(
                user=user,
                first_name=user.first_name,
                last_name=user.last_name,
                date_of_birth=data["date_of_birth"],
                sex=data.get("sex") or Patient.Sex.UNKNOWN,
                blood_type=data.get("blood_type", ""),
                district=data.get("district", ""),
                phone=user.phone,
                allergies=data.get("allergies", ""),
                source=Patient.Source.REGISTRATION,
            )
        else:
            DoctorProfile.objects.create(
                user=user,
                specialty=data["specialty"],
                license_number=data["license_number"],
                department=data.get("department"),
            )
        return user


class ReviewForm(forms.Form):
    decision = forms.ChoiceField(choices=[("approve", "Approve"), ("reject", "Reject")])
    primary_doctor = forms.ModelChoiceField(
        queryset=DoctorProfile.objects.filter(user__status=User.Status.APPROVED).select_related("user"),
        required=False,
        empty_label="Assign later",
    )
    note = forms.CharField(max_length=255, required=False)

    def clean(self):
        data = super().clean()
        if data.get("decision") == "reject" and not data.get("note"):
            self.add_error("note", "Say briefly why, so the applicant knows what to fix.")
        return data


class StaffAccountForm(forms.Form):
    role = forms.ChoiceField(
        choices=[
            (User.Role.DEPARTMENT, "Department staff"),
            (User.Role.EMERGENCY, "Emergency services"),
            (User.Role.ADMIN, "Administrator"),
        ]
    )
    first_name = forms.CharField(max_length=80)
    last_name = forms.CharField(max_length=80)
    email = forms.EmailField()
    department = forms.ModelChoiceField(queryset=Department.objects.all(), required=False)
    password = forms.CharField(label="Temporary password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        data = super().clean()
        if data.get("role") == User.Role.DEPARTMENT and not data.get("department"):
            self.add_error("department", "Pick the department this person works in.")
        if data.get("password"):
            try:
                password_validation.validate_password(data["password"])
            except forms.ValidationError as error:
                self.add_error("password", error)
        return data

    @transaction.atomic
    def save(self, reviewer):
        data = self.cleaned_data
        user = User.objects.create_user(
            email=data["email"],
            password=data["password"],
            first_name=data["first_name"],
            last_name=data["last_name"],
            role=data["role"],
            status=User.Status.APPROVED,
            reviewed_by=reviewer,
            is_staff=data["role"] == User.Role.ADMIN,
        )
        if user.is_department:
            DepartmentStaff.objects.create(user=user, department=data["department"])
        return user
