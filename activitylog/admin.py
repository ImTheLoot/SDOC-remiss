from django.contrib import admin

from .models import Event, ReadReceipt


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "verb", "actor", "content_type", "object_id")
    list_filter = ("verb", "created_at")
    search_fields = ("verb",)
    readonly_fields = ("actor", "verb", "content_type", "object_id", "metadata", "created_at")

    # Loggen är append-only: ingen får lägga till, ändra eller radera i admin.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReadReceipt)
class ReadReceiptAdmin(admin.ModelAdmin):
    list_display = ("content_type", "object_id", "user",
                    "delivered_at", "first_opened_at", "open_count")
    list_filter = ("delivered_at",)
