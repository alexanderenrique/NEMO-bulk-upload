from django.urls import path

from NEMO_bulk_upload import views

urlpatterns = [
    path("bulk_upload/", views.bulk_upload_picker, name="bulk_upload"),
    path("bulk_upload/<slug:type_slug>/", views.bulk_upload_type, name="bulk_upload_type"),
    path(
        "bulk_upload/<slug:type_slug>/template.xlsx",
        views.bulk_upload_template,
        {"fmt": "xlsx"},
        name="bulk_upload_template_xlsx",
    ),
    path(
        "bulk_upload/<slug:type_slug>/template.csv",
        views.bulk_upload_template,
        {"fmt": "csv"},
        name="bulk_upload_template_csv",
    ),
    path(
        "bulk_upload/<slug:type_slug>/errors.xlsx",
        views.bulk_upload_errors_file,
        name="bulk_upload_errors",
    ),
]
