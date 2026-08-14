from django.conf import settings
from django.db import models
from django.utils import timezone


class BulkUploadLog(models.Model):
    """Audit trail for bulk upload checks and creates."""

    class Outcome(models.TextChoices):
        CHECKED = "checked", "Checked"
        CREATED = "created", "Created"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bulk_upload_logs",
    )
    type_slug = models.CharField(max_length=64)
    filename = models.CharField(max_length=255, blank=True, default="")
    row_count = models.PositiveIntegerField(default=0)
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    message = models.TextField(blank=True, default="")
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created"]
        verbose_name = "Bulk upload log"
        verbose_name_plural = "Bulk upload logs"
        permissions = [("use_bulk_upload", "Can use bulk upload")]

    def __str__(self):
        return f"{self.type_slug} {self.outcome} ({self.row_count} rows) by {self.user}"
