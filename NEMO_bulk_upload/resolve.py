"""Friendly-name resolvers. Exact match only; never fall back to primary keys."""

from dataclasses import dataclass
from typing import Any, Optional, Tuple

from django.utils.timezone import get_current_timezone, is_naive, make_aware


@dataclass
class ResolveResult:
    value: Any = None
    error: Optional[str] = None
    warning: Optional[str] = None
    display: Optional[str] = None  # friendly label for preview


def _empty(raw) -> bool:
    if raw is None:
        return True
    if isinstance(raw, str) and not raw.strip():
        return True
    return False


def resolve_user(raw, *, column_title="Username") -> ResolveResult:
    from NEMO.models import User

    if _empty(raw):
        return ResolveResult(error=f'This cell is empty. Put the person\'s username, for example junenani.')
    name = str(raw).strip()
    matches = list(User.objects.filter(username__iexact=name))
    if not matches:
        return ResolveResult(error=f'We could not find a user named "{name}". Check the spelling of their username.')
    if len(matches) > 1:
        return ResolveResult(error=f'More than one user is named "{name}". Ask an admin to fix the duplicate username.')
    user = matches[0]
    return ResolveResult(value=user, display=user.username)


def resolve_tool(raw, *, column_title="Tool name") -> ResolveResult:
    from NEMO.models import Tool

    if _empty(raw):
        return ResolveResult(error="This cell is empty. Put the tool name, for example EBPG Late Cancel.")
    name = str(raw).strip()
    matches = list(Tool.objects.filter(name__iexact=name))
    if not matches:
        return ResolveResult(error=f'We could not find a tool named "{name}". Check the spelling.')
    if len(matches) > 1:
        return ResolveResult(
            error=f'More than one tool is named "{name}". Ask an admin to rename the duplicate before uploading.'
        )
    tool = matches[0]
    return ResolveResult(value=tool, display=tool.name)


def resolve_project(raw, user=None, *, column_title="Project / PTA", allow_default=True) -> ResolveResult:
    """Resolve PTA / project name. If blank and allow_default, use user's first active project."""
    from NEMO.models import Project

    if _empty(raw):
        if not allow_default:
            return ResolveResult(error="This cell is empty. Put the PTA or project name.")
        if user is None:
            return ResolveResult(error="We could not pick a PTA because the user is missing.")
        projects = list(user.active_projects())
        if not projects:
            return ResolveResult(
                error=f"We could not pick a PTA for {user.username}. They have no active project."
            )
        project = projects[0]
        label = project.application_identifier or project.name
        return ResolveResult(
            value=project,
            display=label,
            warning=f'No PTA provided. Using {user.username}\'s first project: {label}.',
        )

    text = str(raw).strip()
    by_id = list(Project.objects.filter(application_identifier__iexact=text))
    if len(by_id) == 1:
        p = by_id[0]
        return ResolveResult(value=p, display=p.application_identifier or p.name)
    if len(by_id) > 1:
        return ResolveResult(error=f'More than one project has PTA "{text}".')

    by_name = list(Project.objects.filter(name__iexact=text))
    if len(by_name) == 1:
        p = by_name[0]
        return ResolveResult(value=p, display=p.application_identifier or p.name)
    if len(by_name) > 1:
        return ResolveResult(error=f'More than one project is named "{text}".')

    return ResolveResult(
        error=f'We could not find a project or PTA named "{text}". Check the spelling.'
    )


def parse_datetime(raw, *, column_title="Start") -> ResolveResult:
    """Parse ISO text, Excel serial/datetime, or site DATETIME_INPUT_FORMATS into aware datetime."""
    from datetime import date, datetime, time, timedelta

    from django.conf import settings
    from django.utils import timezone as dj_tz

    if _empty(raw):
        return ResolveResult(error=f"This cell is empty. Put a date and time.")

    dt = None
    if isinstance(raw, datetime):
        dt = raw
    elif isinstance(raw, date) and not isinstance(raw, datetime):
        dt = datetime.combine(raw, time.min)
    elif isinstance(raw, (int, float)):
        # Excel serial date (days since 1899-12-30)
        try:
            dt = datetime(1899, 12, 30) + timedelta(days=float(raw))
        except (OverflowError, ValueError, OSError):
            return ResolveResult(
                error=f'We could not read "{raw}" as a date and time. Example: 2026-08-10 15:30 or 08/10/2026 3:30 PM.'
            )
    else:
        text = str(raw).strip()
        formats = list(getattr(settings, "DATETIME_INPUT_FORMATS", []) or [])
        # Prefer ISO-friendly formats first for admin spreadsheets
        for fmt in [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M",
            *formats,
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%m/%d/%Y %I:%M:%S %p",
            "%m/%d/%Y %I:%M %p",
        ]:
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            # Last resort: numeric string as Excel serial
            try:
                dt = datetime(1899, 12, 30) + timedelta(days=float(text))
            except (ValueError, OverflowError, OSError):
                return ResolveResult(
                    error=(
                        f'We could not read "{text}" as a date and time. '
                        "Example: 2026-08-10 15:30 or 08/10/2026 3:30 PM."
                    )
                )

    if is_naive(dt):
        dt = make_aware(dt, get_current_timezone())
    return ResolveResult(value=dt, display=dt.strftime("%Y-%m-%d %H:%M"))


def parse_boolean(raw, *, column_title="") -> ResolveResult:
    if _empty(raw):
        return ResolveResult(value=False, display="No")
    if isinstance(raw, bool):
        return ResolveResult(value=raw, display="Yes" if raw else "No")
    text = str(raw).strip().lower()
    if text in ("1", "true", "yes", "y", "t"):
        return ResolveResult(value=True, display="Yes")
    if text in ("0", "false", "no", "n", "f"):
        return ResolveResult(value=False, display="No")
    return ResolveResult(error=f'We could not read "{raw}" as yes/no. Use Yes or No.')


RESOLVERS = {
    "user": resolve_user,
    "tool": resolve_tool,
    "project": resolve_project,
    "datetime": parse_datetime,
    "boolean": parse_boolean,
}
