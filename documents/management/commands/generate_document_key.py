from django.core.management.base import BaseCommand

from documents.crypto import generate_master_key


class Command(BaseCommand):
    help = "Print a new random 256-bit master key for DOCUMENT_ENCRYPTION_KEYS"

    def handle(self, *args, **options):
        self.stdout.write(generate_master_key())
