from django.contrib import admin

from NEMO_bulk_upload.models import BulkUploadLog


@admin.register(BulkUploadLog)
class BulkUploadLogAdmin(admin.ModelAdmin):
    list_display = ("created", "user", "type_slug", "filename", "row_count", "outcome")
    list_filter = ("outcome", "type_slug")
    search_fields = ("filename", "message", "user__username")
    readonly_fields = ("user", "type_slug", "filename", "row_count", "outcome", "message", "created")
