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
        return ResolveResult(error=f'This cell is empty. Put the person\'s username, for example test_user.')
    name = str(raw).strip()
    matches = list(User.objects.filter(username__iexact=name))
    if not matches:
        return ResolveResult(error=f'Could not find a user named "{name}". Check the spelling of their username.')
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
        return ResolveResult(error=f'Could not find a tool named "{name}". Check the spelling.')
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
            return ResolveResult(error="Could not pick a PTA because the user is missing.")
        projects = list(user.active_projects())
        if not projects:
            return ResolveResult(
                error=f"Could not pick a PTA for {user.username}. They have no active project."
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
        error=f'Could not find a project or PTA named "{text}". Check the spelling.'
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
                error=f'Could not read "{raw}" as a date and time. Example: 2026-08-10 15:30 or 08/10/2026 3:30 PM.'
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
                        f'Could not read "{text}" as a date and time. '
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
    return ResolveResult(error=f'Could not read "{raw}" as yes/no. Use Yes or No.')


def parse_date(raw, *, column_title="Effective date") -> ResolveResult:
    """Parse a calendar date from ISO text, Excel serial, or common US formats."""
    from datetime import date, datetime, timedelta

    from django.conf import settings

    if _empty(raw):
        return ResolveResult(value=None, display="")

    d = None
    if isinstance(raw, datetime):
        d = raw.date()
    elif isinstance(raw, date):
        d = raw
    elif isinstance(raw, (int, float)):
        try:
            d = (datetime(1899, 12, 30) + timedelta(days=float(raw))).date()
        except (OverflowError, ValueError, OSError):
            return ResolveResult(
                error=f'Could not read "{raw}" as a date. Example: 2026-09-01 or 09/01/2026.'
            )
    else:
        text = str(raw).strip()
        formats = list(getattr(settings, "DATE_INPUT_FORMATS", []) or [])
        for fmt in [
            "%Y-%m-%d",
            *formats,
            "%m/%d/%Y",
            "%m/%d/%y",
            "%Y/%m/%d",
        ]:
            try:
                d = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue
        if d is None:
            try:
                d = (datetime(1899, 12, 30) + timedelta(days=float(text))).date()
            except (ValueError, OverflowError, OSError):
                return ResolveResult(
                    error=f'Could not read "{text}" as a date. Example: 2026-09-01 or 09/01/2026.'
                )

    return ResolveResult(value=d, display=d.isoformat())


def parse_decimal(raw, *, column_title="Amount") -> ResolveResult:
    from decimal import Decimal, InvalidOperation

    if _empty(raw):
        return ResolveResult(value=None, display="")
    if isinstance(raw, Decimal):
        return ResolveResult(value=raw, display=f"{raw:.2f}")
    if isinstance(raw, (int, float)):
        try:
            val = Decimal(str(raw))
        except InvalidOperation:
            return ResolveResult(error=f'Could not read "{raw}" as an amount.')
        return ResolveResult(value=val, display=f"{val:.2f}")

    text = str(raw).strip().replace(",", "").replace("$", "")
    try:
        val = Decimal(text)
    except InvalidOperation:
        return ResolveResult(
            error=f'Could not read "{raw}" as an amount. Example: 55.00 or $55.'
        )
    return ResolveResult(value=val, display=f"{val:.2f}")


def resolve_rate_type(raw, *, column_title="Rate type") -> ResolveResult:
    from NEMO_billing.rates.models import RateType

    if _empty(raw):
        return ResolveResult(
            error="This cell is empty. Put a rate type, for example Tool usage or TOOL_USAGE."
        )
    text = str(raw).strip()
    by_code = list(RateType.objects.filter(type__iexact=text))
    if len(by_code) == 1:
        rt = by_code[0]
        return ResolveResult(value=rt, display=rt.get_type_display())
    if len(by_code) > 1:
        return ResolveResult(error=f'More than one rate type is coded "{text}".')

    matches = []
    for rt in RateType.objects.all():
        if rt.get_type_display().strip().lower() == text.lower():
            matches.append(rt)
        elif text.lower() in (
            "consumable",
            "consumable/supply",
            "consumables",
        ) and rt.type == RateType.Type.CONSUMABLE:
            matches.append(rt)
    seen = set()
    unique = []
    for m in matches:
        if m.pk not in seen:
            seen.add(m.pk)
            unique.append(m)
    if len(unique) == 1:
        rt = unique[0]
        return ResolveResult(value=rt, display=rt.get_type_display())
    if len(unique) > 1:
        return ResolveResult(error=f'More than one rate type matches "{text}".')
    return ResolveResult(
        error=f'Could not find a rate type named "{text}". '
        "Examples: Tool usage, TOOL_USAGE, Consumable/Supply, Staff charge."
    )


def resolve_rate_category(raw, *, column_title="Category") -> ResolveResult:
    from NEMO_billing.rates.models import RateCategory

    if _empty(raw):
        return ResolveResult(value=None, display="")
    text = str(raw).strip()
    by_name = list(RateCategory.objects.filter(name__iexact=text))
    if len(by_name) == 1:
        c = by_name[0]
        return ResolveResult(value=c, display=str(c))
    if len(by_name) > 1:
        return ResolveResult(error=f'More than one rate category is named "{text}".')
    by_code = list(RateCategory.objects.filter(code__iexact=text))
    if len(by_code) == 1:
        c = by_code[0]
        return ResolveResult(value=c, display=str(c))
    if len(by_code) > 1:
        return ResolveResult(error=f'More than one rate category has code "{text}".')
    return ResolveResult(
        error=f'Could not find a rate category named "{text}". Check the spelling.'
    )


def resolve_rate_time(raw, *, column_title="Schedule") -> ResolveResult:
    from NEMO_billing.rates.models import RateTime

    if _empty(raw):
        return ResolveResult(value=None, display="")
    text = str(raw).strip()
    matches = list(RateTime.objects.filter(name__iexact=text))
    if len(matches) == 1:
        t = matches[0]
        return ResolveResult(value=t, display=t.name)
    if len(matches) > 1:
        return ResolveResult(error=f'More than one schedule is named "{text}".')
    return ResolveResult(error=f'Could not find a schedule named "{text}". Check the spelling.')


def resolve_rate_item(raw, rate_type=None, *, column_title="Item") -> ResolveResult:
    """
    Resolve Item into tool / area / consumable based on rate_type.
    Returns value as a dict of field_name -> model instance (may be empty).
    """
    from NEMO.models import Area, Consumable, Tool

    empty_item = _empty(raw)

    if rate_type is None:
        if empty_item:
            return ResolveResult(value={}, display="")
        return ResolveResult(error="Could not resolve the item because the rate type is missing.")

    if rate_type.is_staff_charge_rate():
        # NEMO-billing forbids tool/area/consumable on staff charge rates regardless of flags
        if not empty_item:
            return ResolveResult(
                error='Staff charge rates do not use an Item. Leave the cell blank.'
            )
        return ResolveResult(value={}, display="")

    item_specific = bool(rate_type.item_specific)

    if not item_specific:
        if not empty_item:
            return ResolveResult(
                error=(
                    f'This rate type ("{rate_type.get_type_display()}") is not item-specific. '
                    "Leave the Item cell blank."
                )
            )
        return ResolveResult(value={}, display="")

    if empty_item:
        return ResolveResult(
            error=(
                f'This rate type ("{rate_type.get_type_display()}") needs an item. '
                "Put the tool, area, or consumable name."
            )
        )

    name = str(raw).strip()

    if rate_type.is_tool_rate():
        matches = list(Tool.objects.filter(name__iexact=name))
        if not matches:
            return ResolveResult(error=f'Could not find a tool named "{name}". Check the spelling.')
        if len(matches) > 1:
            return ResolveResult(
                error=f'More than one tool is named "{name}". Ask an admin to rename the duplicate.'
            )
        tool = matches[0]
        return ResolveResult(value={"tool": tool}, display=tool.name)

    if rate_type.is_area_rate():
        matches = list(Area.objects.filter(name__iexact=name))
        if not matches:
            return ResolveResult(error=f'Could not find an area named "{name}". Check the spelling.')
        if len(matches) > 1:
            return ResolveResult(
                error=f'More than one area is named "{name}". Ask an admin to rename the duplicate.'
            )
        area = matches[0]
        return ResolveResult(value={"area": area}, display=area.name)

    if rate_type.is_consumable_rate():
        matches = list(Consumable.objects.filter(name__iexact=name))
        if not matches:
            return ResolveResult(
                error=f'Could not find a consumable named "{name}". Check the spelling.'
            )
        if len(matches) > 1:
            return ResolveResult(
                error=(
                    f'More than one consumable is named "{name}". '
                    "Ask an admin to rename the duplicate."
                )
            )
        consumable = matches[0]
        return ResolveResult(value={"consumable": consumable}, display=consumable.name)

    return ResolveResult(
        error=f'Could not resolve an item for rate type "{rate_type.get_type_display()}".'
    )


RESOLVERS = {
    "user": resolve_user,
    "tool": resolve_tool,
    "project": resolve_project,
    "datetime": parse_datetime,
    "boolean": parse_boolean,
    "date": parse_date,
    "decimal": parse_decimal,
    "rate_type": resolve_rate_type,
    "rate_category": resolve_rate_category,
    "rate_time": resolve_rate_time,
    "rate_item": resolve_rate_item,
}
