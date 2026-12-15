from django.contrib import admin

from documents.models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ["title", "patient", "category", "size", "key_id", "created_at"]
    list_filter = ["category", "key_id"]
    fields = ["title", "patient", "order", "category", "original_name", "content_type", "size", "sha256", "key_id", "uploaded_by", "created_at"]
    readonly_fields = fields

    def has_add_permission(self, request):
        return False
