from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError

ALLOWED = {
    ".pdf": ("application/pdf", (b"%PDF-",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".dcm": ("application/dicom", ()),
    ".txt": ("text/plain", ()),
    ".csv": ("text/csv", ()),
}


def inspect_upload(upload):
    extension = Path(upload.name or "").suffix.lower()
    if extension not in ALLOWED:
        raise ValidationError("Upload a PDF, PNG, JPG, DICOM, TXT or CSV file.")
    if upload.size > settings.DOCUMENT_MAX_BYTES:
        raise ValidationError(f"Files can be up to {settings.DOCUMENT_MAX_BYTES // (1024 * 1024)} MB.")
    data = upload.read()
    if not data:
        raise ValidationError("The file is empty.")
    content_type, signatures = ALLOWED[extension]
    if signatures and not data.startswith(signatures):
        raise ValidationError("The file contents do not match its extension.")
    if extension == ".dcm" and data[128:132] != b"DICM":
        raise ValidationError("This does not look like a DICOM file.")
    if extension in (".txt", ".csv"):
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationError("Text files must be UTF-8.")
    safe_name = Path(upload.name).name.replace("\x00", "")[:200] or f"document{extension}"
    return data, content_type, safe_name
