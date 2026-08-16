from NEMO_bulk_upload.registry import ColumnSpec, UploadType, register


def _usage_extra_validate(row_result, resolved, payload):
    """Usage-specific dry-run checks beyond the serializer."""
    from NEMO.exceptions import ItemNotAllowedForProjectException, NotAllowedToChargeProjectException
    from NEMO.models import UsageEvent
    from NEMO.policy import policy_class as policy
    from NEMO_bulk_upload.validate import CellIssue

    end = resolved.get("end")
    start = resolved.get("start")
    if end is None:
        row_result.issues.append(
            CellIssue("End", "End is required. Blank end means the tool is still on; use a finished time.")
        )
        return
    if start and end and end < start:
        row_result.issues.append(CellIssue("End", "The end must be on or after the start."))

    user = resolved.get("user")
    tool = resolved.get("tool")
    project = resolved.get("project")
    if user and tool and start and end:
        dup = UsageEvent.objects.filter(user=user, tool=tool, start=start, end=end).exists()
        if dup:
            row_result.issues.append(
                CellIssue(
                    "Start",
                    "A tool usage charge with this user, tool, start, and end already exists.",
                )
            )

    if user and project and tool:
        try:
            policy.check_billing_to_project(project, user, tool, None)
        except NotAllowedToChargeProjectException:
            row_result.issues.append(
                CellIssue(
                    "Project / PTA",
                    f'This user is not on that PTA ("{project.application_identifier or project.name}").',
                )
            )
        except ItemNotAllowedForProjectException as e:
            row_result.issues.append(CellIssue("Project / PTA", str(e)))
        except Exception as e:
            row_result.issues.append(CellIssue("Project / PTA", str(e)))


def _get_serializer():
    from NEMO.serializers import UsageEventSerializer

    return UsageEventSerializer


UsageEventType = UploadType(
    slug="usage_events",
    title="Tool usage",
    description="Tool usage — charges that show on the calendar and in monthly billing.",
    add_permission="NEMO.add_usageevent",
    serializer_class=None,  # set in register_types()
    columns=[
        ColumnSpec(
            title="Username",
            field="user",
            required=True,
            aliases=("User",),
            example="test_user",
            help_text="The lab member's username (not their display name).",
            kind="resolve",
            resolver="user",
        ),
        ColumnSpec(
            title="Operator",
            field="operator",
            required=False,
            example="",
            help_text="Who entered the charge. Leave blank to use yourself.",
            kind="resolve",
            resolver="user",
        ),
        ColumnSpec(
            title="Tool name",
            field="tool",
            required=True,
            aliases=("Tool",),
            example="EBPG Late Cancel",
            help_text="Exact tool name as in NEMO.",
            kind="resolve",
            resolver="tool",
        ),
        ColumnSpec(
            title="Project / PTA",
            field="project",
            required=False,
            aliases=("Project", "PTA"),
            example="1-ABC-123",
            help_text="PTA or project name. Leave blank to use the user's first active project.",
            kind="resolve",
            resolver="project",
        ),
        ColumnSpec(
            title="Start",
            field="start",
            required=True,
            example="2026-08-10 15:30:00",
            help_text="Start date and time.",
            kind="datetime",
            resolver="datetime",
        ),
        ColumnSpec(
            title="End",
            field="end",
            required=True,
            example="2026-08-10 15:55:00",
            help_text="End date and time (required for bulk upload).",
            kind="datetime",
            resolver="datetime",
        ),
        ColumnSpec(
            title="Note",
            field="note",
            required=False,
            aliases=("Notes",),
            example="EBPG Late Cancelation, partial time charged.",
            help_text="Optional note on the charge.",
            kind="text",
        ),
        ColumnSpec(
            title="Remote work",
            field="remote_work",
            required=False,
            example="No",
            help_text="Yes or No.",
            kind="boolean",
            resolver="boolean",
        ),
        ColumnSpec(
            title="Training",
            field="training",
            required=False,
            example="No",
            help_text="Yes or No.",
            kind="boolean",
            resolver="boolean",
        ),
    ],
    confirm_template="This will create {count} tool usage charges. You cannot undo this from this page.",
    success_template="Created {count} tool usage charges. They will show on the calendar and in billing.",
    hidden_fields=(
        "id",
        "has_ended",
        "staff_charge",
        "validated",
        "validated_by",
        "pre_run_data",
        "run_data",
        "waived",
        "waived_on",
        "waived_by",
    ),
    extra_validate=_usage_extra_validate,
)


def register_types():
    if UsageEventType.serializer_class is None:
        UsageEventType.serializer_class = _get_serializer()
    from NEMO_bulk_upload.registry import get_type

    if get_type(UsageEventType.slug) is None:
        register(UsageEventType)
