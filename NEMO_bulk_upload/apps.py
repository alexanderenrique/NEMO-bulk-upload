from importlib.metadata import PackageNotFoundError

from django.apps import AppConfig

# Wheel / PyPI name from pyproject.toml [project].name — NOT the same as AppConfig.name
DISTRIBUTION_NAME = "NEMO-bulk-upload"


class BulkUploadConfig(AppConfig):
    name = "NEMO_bulk_upload"
    label = "bulk_upload"
    verbose_name = "Bulk upload"
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        # Register upload types
        from NEMO_bulk_upload import types as _types  # noqa: F401

        try:
            from NEMO.plugins.utils import check_extra_dependencies
        except ImportError:
            return

        for dist_name in (DISTRIBUTION_NAME, "nemo-bulk-upload"):
            try:
                check_extra_dependencies(dist_name, ["NEMO", "NEMO-CE"])
                return
            except PackageNotFoundError:
                continue
