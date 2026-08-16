"""Import upload type modules so they can register themselves."""


def register_types():
    from NEMO_bulk_upload.types.usage_event import register_types as register_usage_types

    register_usage_types()

    try:
        from NEMO_bulk_upload.types.rate import register_types as register_rate_types

        register_rate_types()
    except Exception:
        # NEMO-billing not installed, or rates app not ready yet
        pass


register_types()
