from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="BulkUploadLog",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("type_slug", models.CharField(max_length=64)),
                ("filename", models.CharField(blank=True, default="", max_length=255)),
                ("row_count", models.PositiveIntegerField(default=0)),
                (
                    "outcome",
                    models.CharField(
                        choices=[("checked", "Checked"), ("created", "Created"), ("failed", "Failed")],
                        max_length=16,
                    ),
                ),
                ("message", models.TextField(blank=True, default="")),
                ("created", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="bulk_upload_logs",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Bulk upload log",
                "verbose_name_plural": "Bulk upload logs",
                "ordering": ["-created"],
                "permissions": [("use_bulk_upload", "Can use bulk upload")],
            },
        ),
    ]
