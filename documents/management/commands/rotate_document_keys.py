from django.core.management.base import BaseCommand

from documents import crypto
from documents.models import Document


class Command(BaseCommand):
    help = "Re-wrap every document key with the active master key"

    def handle(self, *args, **options):
        active = crypto.active_key_id()
        stale = Document.objects.exclude(key_id=active)
        count = 0
        for document in stale.iterator():
            document.rotate_key()
            count += 1
        self.stdout.write(self.style.SUCCESS(f"Re-wrapped {count} document keys with '{active}'"))
