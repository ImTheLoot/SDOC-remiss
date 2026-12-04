from django.contrib import admin

from .models import StoredFile, Attachment


@admin.register(StoredFile)
class StoredFileAdmin(admin.ModelAdmin):
    list_display = ("__str__", "mime_type", "size", "uploaded_by", "uploaded_at")
    search_fields = ("sha256",)
    readonly_fields = ("sha256", "size", "uploaded_at")


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ("filename", "stored_file", "content_type", "object_id", "kind",
                    "attached_by", "attached_at", "is_removed")
    list_filter = ("kind", "is_removed")
