import csv
import io
import json
from dataclasses import dataclass, field
from datetime import timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from clinic.models import Reading
from clinic.services.vitals import METRICS

FIELDS = [metric.key for metric in METRICS] + ["steps"]
MAX_ROWS = 5000


@dataclass
class ImportResult:
    created: int = 0
    duplicates: int = 0
    errors: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors


class ReadingImportError(ValueError):
    pass


def _parse_time(value):
    if value in (None, ""):
        raise ReadingImportError("recorded_at is missing")
    moment = parse_datetime(str(value).strip().replace(" ", "T", 1))
    if moment is None:
        raise ReadingImportError(f"recorded_at '{value}' is not a date and time like 2026-12-14T08:30:00")
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, dt_timezone.utc)
    if moment > timezone.now() + timedelta(minutes=5):
        raise ReadingImportError("recorded_at is in the future")
    return moment


def _parse_value(key, value):
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise ReadingImportError(f"{key} '{value}' is not a number")
    if key == "steps":
        if number < 0 or number > 200000:
            raise ReadingImportError(f"steps {value} is out of range")
        return int(number)
    metric = next(m for m in METRICS if m.key == key)
    if not metric.plausible_low <= number <= metric.plausible_high:
        raise ReadingImportError(f"{metric.label.lower()} {value} {metric.unit} is not a realistic value")
    return number.quantize(Decimal("0.1")) if metric.decimals else int(number)


def parse_rows(rows):
    readings, errors = [], []
    for index, row in enumerate(rows, start=1):
        if index > MAX_ROWS:
            errors.append(f"Only {MAX_ROWS} readings can be sent at once")
            break
        if not isinstance(row, dict):
            errors.append(f"Row {index}: expected an object with named values")
            continue
        try:
            values = {key: _parse_value(key, row.get(key)) for key in FIELDS}
            if all(value is None for value in values.values()):
                raise ReadingImportError("no measurements in this row")
            readings.append((_parse_time(row.get("recorded_at")), values))
        except ReadingImportError as error:
            errors.append(f"Row {index}: {error}")
    return readings, errors


def rows_from_upload(upload):
    raw = upload.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ReadingImportError("The file must be UTF-8 text (CSV or JSON)")
    name = (upload.name or "").lower()
    if name.endswith(".json") or text.lstrip().startswith(("[", "{")):
        return rows_from_json(text)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "recorded_at" not in [f.strip() for f in reader.fieldnames]:
        raise ReadingImportError("The CSV needs a header row with a recorded_at column")
    return [{(k or "").strip(): v for k, v in row.items()} for row in reader]


def rows_from_json(payload):
    try:
        data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
    except json.JSONDecodeError:
        raise ReadingImportError("The JSON could not be read")
    if isinstance(data, dict):
        data = data.get("readings", [data])
    if not isinstance(data, list):
        raise ReadingImportError("Send a list of readings")
    return data


def save_readings(patient, rows, source):
    parsed, errors = parse_rows(rows)
    result = ImportResult(errors=errors)
    if errors:
        return result
    times = [moment for moment, _ in parsed]
    existing = set(patient.readings.filter(recorded_at__in=times).values_list("recorded_at", flat=True))
    fresh, seen = [], set()
    for moment, values in parsed:
        if moment in existing or moment in seen:
            result.duplicates += 1
            continue
        seen.add(moment)
        fresh.append(Reading(patient=patient, recorded_at=moment, source=source, **values))
    Reading.objects.bulk_create(fresh)
    result.created = len(fresh)
    return result
