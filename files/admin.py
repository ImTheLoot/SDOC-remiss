from django.contrib import admin

from .models import StoredFile, Attachment


@admin.register(StoredFile)
class StoredFileAdmin(admin.ModelAdmin):
    list_display = ("original_name", "mime_type", "size", "uploaded_by", "uploaded_at")
    search_fields = ("original_name", "sha256")
    readonly_fields = ("sha256", "size", "uploaded_at")


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ("stored_file", "content_type", "object_id", "kind",
                    "attached_by", "attached_at", "is_removed")
    list_filter = ("kind", "is_removed")
