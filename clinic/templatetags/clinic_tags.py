from datetime import timedelta

from django import template
from django.utils import timezone
from django.utils.timesince import timesince
from django.utils.html import format_html

from clinic.services.vitals import METRICS_BY_KEY, status

register = template.Library()


@register.filter
def vital_class(value, key):
    metric = METRICS_BY_KEY.get(key)
    if metric is None or value is None:
        return ""
    state = status(metric, value)
    return f"value-{state}" if state in ("warning", "critical") else ""


@register.filter
def initials(person):
    first = getattr(person, "first_name", "") or ""
    last = getattr(person, "last_name", "") or ""
    letters = (first[:1] + last[:1]).upper()
    return letters or (getattr(person, "email", "?")[:1].upper())


@register.simple_tag
def icon(name, extra=""):
    return format_html('<svg class="icon {}" aria-hidden="true"><use href="#i-{}"></use></svg>', extra, name)


@register.filter
def get_item(mapping, key):
    return mapping.get(key) if hasattr(mapping, "get") else None


@register.filter
def ago(moment):
    if not moment:
        return ""
    if timezone.now() - moment < timedelta(minutes=1):
        return "just now"
    return f"{timesince(moment, depth=1)} ago"
