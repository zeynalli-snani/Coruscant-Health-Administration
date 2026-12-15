from django import forms
from django.core.exceptions import ValidationError

from documents.models import Document
from documents.validation import inspect_upload


class DocumentUploadForm(forms.Form):
    title = forms.CharField(max_length=120)
    category = forms.ChoiceField(choices=Document.Category.choices, initial=Document.Category.OTHER)
    file = forms.FileField(help_text="PDF, PNG, JPG, DICOM, TXT or CSV, up to 15 MB")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        try:
            self.payload = inspect_upload(upload)
        except ValidationError as error:
            raise forms.ValidationError(error.messages)
        return upload
