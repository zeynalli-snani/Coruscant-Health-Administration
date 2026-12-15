from django import forms

from accounts.forms import BLOOD_TYPES
from accounts.models import User
from clinic.models import DoctorProfile, Order, Patient, Report


def approved_doctors():
    return DoctorProfile.objects.filter(user__status=User.Status.APPROVED).select_related("user")


class ReadingUploadForm(forms.Form):
    file = forms.FileField(help_text="CSV or JSON export from your device, up to 2 MB")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError("The file is larger than 2 MB. Split it into smaller exports.")
        return upload


class ReportForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ["title", "trend", "assessment", "recommendations", "prescription", "follow_up"]
        widgets = {
            "assessment": forms.Textarea(attrs={"rows": 4}),
            "recommendations": forms.Textarea(attrs={"rows": 4}),
            "prescription": forms.Textarea(attrs={"rows": 2}),
            "follow_up": forms.DateInput(attrs={"type": "date"}),
            "trend": forms.RadioSelect,
        }
        labels = {"trend": "Patient's condition", "recommendations": "Advice for the patient"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["trend"].choices = Report.Trend.choices


class OrderForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ["service", "priority", "clinical_notes"]
        widgets = {"clinical_notes": forms.Textarea(attrs={"rows": 3}), "priority": forms.RadioSelect}
        labels = {"clinical_notes": "Notes for the department"}


class CompleteOrderForm(forms.Form):
    result_summary = forms.CharField(label="Result summary", widget=forms.Textarea(attrs={"rows": 4}))
    file = forms.FileField(required=False, label="Attach result file")


class MessageForm(forms.Form):
    body = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Write a message"}))


class IntakeForm(forms.ModelForm):
    approximate_age = forms.IntegerField(required=False, min_value=0, max_value=130, label="Age (if no birth date)")
    blood_type = forms.ChoiceField(choices=BLOOD_TYPES, required=False)
    primary_doctor = forms.ModelChoiceField(queryset=approved_doctors(), required=False, empty_label="Assign later", label="Hand over to")

    class Meta:
        model = Patient
        fields = [
            "triage",
            "first_name",
            "last_name",
            "date_of_birth",
            "sex",
            "blood_type",
            "chief_complaint",
            "allergies",
            "district",
            "emergency_contact",
            "primary_doctor",
        ]
        widgets = {
            "triage": forms.RadioSelect,
            "first_name": forms.TextInput(attrs={"autofocus": True, "autocomplete": "off"}),
            "last_name": forms.TextInput(attrs={"autocomplete": "off"}),
            "date_of_birth": forms.DateInput(attrs={"type": "date"}),
            "allergies": forms.TextInput(attrs={"placeholder": "None known"}),
        }
        labels = {"chief_complaint": "What happened", "first_name": "First name or description"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["primary_doctor"].queryset = approved_doctors()
        self.fields["triage"].required = True
        self.fields["triage"].choices = Patient.Triage.choices
        self.fields["chief_complaint"].required = True


class AssignDoctorForm(forms.Form):
    primary_doctor = forms.ModelChoiceField(queryset=approved_doctors(), required=False, empty_label="No primary doctor")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["primary_doctor"].queryset = approved_doctors()
