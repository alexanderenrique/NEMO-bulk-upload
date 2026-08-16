"""Bulk upload type for NEMO-billing Rate rows (create-only with effective date)."""

from NEMO_bulk_upload.registry import ColumnSpec, UploadType, register


def _rate_extra_validate(row_result, resolved, payload):
    """Rate-specific checks beyond the serializer (category required when applicable)."""
    from NEMO_billing.rates.models import RateCategory
    from NEMO_bulk_upload.validate import CellIssue

    rate_type = resolved.get("type")
    category = resolved.get("category")
    if rate_type and rate_type.category_specific and RateCategory.objects.exists() and not category:
        row_result.issues.append(
            CellIssue(
                "Category",
                f'This rate type ("{rate_type.get_type_display()}") needs a category '
                "(for example Local or Industry).",
            )
        )


def _rate_identity_key(resolved, payload):
    """Unique identity for in-file duplicates: type + category + item + time + effective_date."""
    rate_type = resolved.get("type")
    type_id = getattr(rate_type, "pk", None) or payload.get("type")
    category = resolved.get("category")
    category_id = getattr(category, "pk", None) if category is not None else payload.get("category")
    time_obj = resolved.get("time")
    time_id = getattr(time_obj, "pk", None) if time_obj is not None else payload.get("time")
    tool = resolved.get("tool")
    area = resolved.get("area")
    consumable = resolved.get("consumable")
    item_key = (
        ("tool", getattr(tool, "pk", None) or payload.get("tool")),
        ("area", getattr(area, "pk", None) or payload.get("area")),
        ("consumable", getattr(consumable, "pk", None) or payload.get("consumable")),
    )
    effective = resolved.get("effective_date") or payload.get("effective_date")
    if hasattr(effective, "isoformat"):
        effective = effective.isoformat()
    return (type_id, category_id, time_id, item_key, effective)


def _save_rate_with_user(serializer, operator):
    """Create Rate using save_with_user for RateLog audit trail."""
    from NEMO_billing.rates.models import Rate

    validated = dict(serializer.validated_data)
    rate = Rate(**validated)
    if operator is not None and hasattr(rate, "save_with_user"):
        rate.save_with_user(operator)
    else:
        rate.save()
    return rate


def _get_serializer():
    from NEMO_billing.rates.api import RateSerializer

    return RateSerializer


BillingRateUploadType = UploadType(
    slug="rates",
    title="Billing rates",
    description=(
        "Tool, area, consumable, and staff charge rates for NEMO-billing. "
        "Creates new rates with an Effective date (for annual FY changes)."
    ),
    add_permission="rates.add_rate",
    serializer_class=None,  # set in register_types()
    columns=[
        ColumnSpec(
            title="Rate type",
            field="type",
            required=True,
            aliases=("Type",),
            example="Tool usage",
            help_text="Rate type name or code (Tool usage, TOOL_USAGE, Consumable/Supply, Staff charge, …).",
            kind="resolve",
            resolver="rate_type",
        ),
        ColumnSpec(
            title="Item",
            field="item",
            required=False,
            aliases=("Tool", "Tool name", "Area", "Consumable"),
            example="AIX200",
            help_text="Tool, area, or consumable name when the rate type is item-specific. Leave blank otherwise.",
            kind="resolve",
            resolver="rate_item",
        ),
        ColumnSpec(
            title="Category",
            field="category",
            required=False,
            aliases=("Rate category", "Rate class"),
            example="Local",
            help_text="Rate category name or code (Local, Industry, …). Required when the type is category-specific.",
            kind="resolve",
            resolver="rate_category",
        ),
        ColumnSpec(
            title="Amount",
            field="amount",
            required=True,
            aliases=("Rate", "Price"),
            example="55.00",
            help_text="Dollar amount (hourly unless Flat is Yes).",
            kind="resolve",
            resolver="decimal",
        ),
        ColumnSpec(
            title="Effective date",
            field="effective_date",
            required=True,
            aliases=("Effective", "Start date"),
            example="2026-09-01",
            help_text="Date this rate becomes effective (e.g. fiscal year start).",
            kind="resolve",
            resolver="date",
        ),
        ColumnSpec(
            title="Flat",
            field="flat",
            required=False,
            example="No",
            help_text="Yes for a flat charge (independent of time). Consumable rates must be flat.",
            kind="boolean",
            resolver="boolean",
        ),
        ColumnSpec(
            title="Daily",
            field="daily",
            required=False,
            example="No",
            help_text="Yes to charge once per day (tool/area usage only; implies Flat).",
            kind="boolean",
            resolver="boolean",
        ),
        ColumnSpec(
            title="Schedule",
            field="time",
            required=False,
            aliases=("Rate time", "Time"),
            example="",
            help_text="Optional rate schedule name (RateTime). Leave blank for all hours.",
            kind="resolve",
            resolver="rate_time",
        ),
        ColumnSpec(
            title="Minimum charge",
            field="minimum_charge",
            required=False,
            aliases=("Minimum",),
            example="",
            help_text="Optional minimum charge amount.",
            kind="resolve",
            resolver="decimal",
        ),
        ColumnSpec(
            title="Service fee",
            field="service_fee",
            required=False,
            aliases=("Fee",),
            example="",
            help_text="Optional service fee (always applies).",
            kind="resolve",
            resolver="decimal",
        ),
    ],
    confirm_template=(
        "This will create {count} billing rates. "
        "Existing rates for earlier dates are left alone. You cannot undo this from this page."
    ),
    success_template="Created {count} billing rates. They will apply from each row's effective date.",
    hidden_fields=("id", "deleted"),
    extra_validate=_rate_extra_validate,
    identity_key=_rate_identity_key,
    save_instance=_save_rate_with_user,
)


def billing_rates_available() -> bool:
    try:
        from django.apps import apps

        return apps.is_installed("NEMO_billing.rates")
    except Exception:
        return False


def register_types():
    if not billing_rates_available():
        return
    if BillingRateUploadType.serializer_class is None:
        BillingRateUploadType.serializer_class = _get_serializer()
    from NEMO_bulk_upload.registry import get_type

    if get_type(BillingRateUploadType.slug) is None:
        register(BillingRateUploadType)
