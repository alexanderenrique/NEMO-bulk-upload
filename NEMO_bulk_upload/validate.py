"""Check for errors: resolve names, serializer dry-run, type extras. Zero writes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from django.db import transaction

from NEMO_bulk_upload.parse import ParseResult, cell_value
from NEMO_bulk_upload.registry import ColumnSpec, UploadType
from NEMO_bulk_upload.resolve import RESOLVERS, ResolveResult


@dataclass
class CellIssue:
    column: str  # spreadsheet column title (original or canonical)
    message: str
    level: str = "error"  # error | warning


@dataclass
class RowResult:
    row_number: int  # 1-based spreadsheet row (header is 1, first data is 2)
    raw: Dict[str, Any]
    preview: Dict[str, Any] = field(default_factory=dict)  # friendly display values
    payload: Dict[str, Any] = field(default_factory=dict)  # serializer-ready (PKs, aware dts)
    issues: List[CellIssue] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.level == "error")

    @property
    def has_errors(self) -> bool:
        return self.error_count > 0

    def issue_for_column(self, column: str):
        for issue in self.issues:
            if issue.column == column:
                return issue
        return None

    def cell_class(self, column: str) -> str:
        issue = self.issue_for_column(column)
        if not issue:
            return ""
        return "cell-error" if issue.level == "error" else "cell-warning"

    def cell_title(self, column: str) -> str:
        issue = self.issue_for_column(column)
        return issue.message if issue else ""

    def display_value(self, header: str):
        val = self.raw.get(header, "")
        if val is None:
            return ""
        if hasattr(val, "isoformat"):
            return val.isoformat(sep=" ", timespec="seconds")
        return val

    def resolved_pta(self):
        return self.preview.get("Project / PTA", "")


@dataclass
class CheckResult:
    upload_type: UploadType
    parse: ParseResult
    rows: List[RowResult] = field(default_factory=list)
    file_errors: List[str] = field(default_factory=list)
    file_warnings: List[str] = field(default_factory=list)
    operator_user: Any = None

    @property
    def error_count(self) -> int:
        n = len(self.file_errors)
        for r in self.rows:
            n += r.error_count
        return n

    @property
    def warning_count(self) -> int:
        n = len(self.file_warnings)
        for r in self.rows:
            n += sum(1 for i in r.issues if i.level == "warning")
        return n

    @property
    def ok(self) -> bool:
        return self.error_count == 0 and bool(self.rows)

    def summary_errors(self) -> List[str]:
        out = list(self.file_errors)
        for r in self.rows:
            for issue in r.issues:
                if issue.level == "error":
                    out.append(f"Row {r.row_number} — {issue.column}: {issue.message}")
        return out

    def summary_warnings(self) -> List[str]:
        out = list(self.file_warnings)
        for r in self.rows:
            for issue in r.issues:
                if issue.level == "warning":
                    out.append(f"Row {r.row_number} — {issue.column}: {issue.message}")
        return out

    def ignored_headers(self) -> List[str]:
        mapped = {v for v in (self.parse.header_map or {}).values() if v}
        return [h for h in self.parse.headers if h and h not in mapped and h.strip().lower() != "id"]

    def payloads(self) -> List[Dict[str, Any]]:
        return [r.payload for r in self.rows]


def run_check(parse: ParseResult, upload_type: UploadType, operator) -> CheckResult:
    result = CheckResult(
        upload_type=upload_type,
        parse=parse,
        file_errors=list(parse.errors),
        file_warnings=list(parse.warnings),
        operator_user=operator,
    )
    if parse.errors:
        # Still try to surface row issues when possible, but missing required headers
        # may leave us without usable data.
        if not parse.rows:
            return result

    for idx, raw_row in enumerate(parse.rows):
        row_number = idx + 2  # header is row 1
        row_result = _check_row(raw_row, row_number, parse, upload_type, operator)
        result.rows.append(row_result)

    _flag_in_file_duplicates(result, upload_type)
    return result


def _flag_in_file_duplicates(result: CheckResult, upload_type: UploadType) -> None:
    """Mark rows that share the same identity_key within this file."""
    if not upload_type.identity_key:
        return
    seen: Dict[Any, int] = {}
    for row in result.rows:
        if row.has_errors or not row.payload:
            continue
        resolved = row.preview.get("_resolved_objs") or {}
        try:
            key = upload_type.identity_key(resolved, row.payload)
        except Exception:
            continue
        if key is None:
            continue
        if key in seen:
            first = seen[key]
            row.issues.append(
                CellIssue(
                    "Row",
                    f"This row duplicates row {first} in this file "
                    "(same type, item, category, schedule, and effective date).",
                )
            )
        else:
            seen[key] = row.row_number


def _is_model_instance(val: Any) -> bool:
    return hasattr(val, "pk") and hasattr(val, "_meta") and not isinstance(val, type)


def _check_row(
    raw: Dict[str, Any],
    row_number: int,
    parse: ParseResult,
    upload_type: UploadType,
    operator,
) -> RowResult:
    rr = RowResult(row_number=row_number, raw=dict(raw))
    resolved: Dict[str, Any] = {}
    user_obj = None

    # Pass 1: resolve username first so project default can use it
    for col in upload_type.columns:
        if col.resolver == "user" and col.field == "user":
            _resolve_column(rr, raw, parse, col, resolved, operator=operator)
            user_obj = resolved.get("user")
            break

    # Pass 1b: resolve rate type before item (item depends on type)
    for col in upload_type.columns:
        if col.resolver == "rate_type" and col.field == "type":
            _resolve_column(rr, raw, parse, col, resolved, operator=operator)
            break

    for col in upload_type.columns:
        if col.resolver == "user" and col.field == "user":
            continue
        if col.resolver == "rate_type" and col.field == "type":
            continue
        if col.field == "operator" and col.resolver == "user":
            raw_val = cell_value(raw, parse.header_map, col.title)
            if raw_val is None or (isinstance(raw_val, str) and not str(raw_val).strip()):
                if operator is not None:
                    resolved["operator"] = operator
                    rr.preview[col.title] = getattr(operator, "username", str(operator))
                else:
                    rr.issues.append(
                        CellIssue(col.title, "This cell is empty. Could not default the operator.")
                    )
                continue
            _resolve_column(rr, raw, parse, col, resolved, operator=operator)
            continue
        if col.field == "project" and col.resolver == "project":
            raw_val = cell_value(raw, parse.header_map, col.title)
            from NEMO_bulk_upload.resolve import resolve_project

            res = resolve_project(raw_val, user=user_obj, allow_default=True)
            _apply_resolve(rr, col, res, resolved)
            continue
        if col.resolver == "rate_item":
            _resolve_rate_item(rr, raw, parse, col, resolved)
            continue
        _resolve_column(rr, raw, parse, col, resolved, operator=operator, user_obj=user_obj)

    if rr.has_errors:
        return rr

    # Build serializer payload (PKs for any model FK instances)
    payload = {}
    column_fields = {c.field for c in upload_type.columns}
    for col in upload_type.columns:
        if col.field not in resolved:
            continue
        if col.resolver == "rate_item":
            # Item resolves into tool / area / consumable, not a single "item" field
            continue
        val = resolved[col.field]
        if _is_model_instance(val):
            payload[col.field] = val.pk
        else:
            payload[col.field] = val

    # rate_item (and similar) may stash extra FK keys on resolved
    for key, val in resolved.items():
        if key in payload or key in column_fields:
            continue
        if _is_model_instance(val):
            payload[key] = val.pk
        elif val is not None and not isinstance(val, dict):
            payload[key] = val

    # Extra type validation before serializer
    if upload_type.extra_validate:
        upload_type.extra_validate(rr, resolved, payload)

    if rr.has_errors:
        return rr

    serializer = upload_type.serializer_class(data=payload)
    if not serializer.is_valid():
        _map_serializer_errors(rr, upload_type, serializer.errors)
        return rr

    rr.payload = payload
    # Keep resolved objects for create-time extras / identity keys if needed
    rr.preview["_resolved"] = {k: getattr(v, "pk", v) for k, v in resolved.items()}
    rr.preview["_resolved_objs"] = resolved
    return rr


def _resolve_rate_item(
    rr: RowResult,
    raw: Dict[str, Any],
    parse: ParseResult,
    col: ColumnSpec,
    resolved: Dict[str, Any],
) -> None:
    """Resolve Item into tool / area / consumable based on already-resolved Rate type."""
    from NEMO_bulk_upload.resolve import resolve_rate_item

    raw_val = cell_value(raw, parse.header_map, col.title)
    original_header = parse.header_map.get(col.title) or col.title
    rate_type = resolved.get("type")
    res = resolve_rate_item(raw_val, rate_type=rate_type)
    if res.error:
        rr.issues.append(CellIssue(original_header, res.error))
        return
    if res.warning:
        rr.issues.append(CellIssue(original_header, res.warning, level="warning"))
    # res.value is a dict of field -> model instance (or empty)
    item_fields = res.value or {}
    for field_name, obj in item_fields.items():
        resolved[field_name] = obj
    if res.display is not None:
        rr.preview[col.title] = res.display


def _resolve_column(
    rr: RowResult,
    raw: Dict[str, Any],
    parse: ParseResult,
    col: ColumnSpec,
    resolved: Dict[str, Any],
    operator=None,
    user_obj=None,
) -> None:
    raw_val = cell_value(raw, parse.header_map, col.title)
    original_header = parse.header_map.get(col.title) or col.title

    if col.kind == "text" and col.resolver is None:
        if col.required and (raw_val is None or (isinstance(raw_val, str) and not str(raw_val).strip())):
            rr.issues.append(CellIssue(original_header, "This cell is empty."))
            return
        if raw_val is None:
            return
        text = str(raw_val).strip() if not isinstance(raw_val, (int, float)) else raw_val
        resolved[col.field] = text
        rr.preview[col.title] = text
        return

    resolver_key = col.resolver or col.kind
    fn = RESOLVERS.get(resolver_key)
    if not fn:
        if raw_val is not None:
            resolved[col.field] = raw_val
            rr.preview[col.title] = raw_val
        return

    # Optional empty cells: skip without calling the resolver
    if not col.required and (
        raw_val is None or (isinstance(raw_val, str) and not str(raw_val).strip())
    ):
        if resolver_key == "boolean":
            # Booleans default to False when blank (matches usage Remote work / Training)
            res = fn(raw_val)
            _apply_resolve(rr, col, res, resolved, display_column=original_header)
        return

    kwargs = {}
    if resolver_key == "project":
        kwargs["user"] = user_obj
        kwargs["allow_default"] = True
    res: ResolveResult = fn(raw_val, **kwargs) if kwargs else fn(raw_val)
    if res.error is None and res.value is None and col.required:
        rr.issues.append(CellIssue(original_header, "This cell is empty."))
        return
    _apply_resolve(rr, col, res, resolved, display_column=original_header)


def _apply_resolve(
    rr: RowResult,
    col: ColumnSpec,
    res: ResolveResult,
    resolved: Dict[str, Any],
    display_column: Optional[str] = None,
) -> None:
    column = display_column or col.title
    if res.error:
        if col.required or res.value is None:
            # For optional project with default failure, still error
            rr.issues.append(CellIssue(column, res.error))
        return
    if res.warning:
        rr.issues.append(CellIssue(column, res.warning, level="warning"))
    if res.value is not None:
        resolved[col.field] = res.value
        rr.preview[col.title] = res.display if res.display is not None else res.value


def _map_serializer_errors(rr: RowResult, upload_type: UploadType, errors) -> None:
    field_to_title = {c.field: c.title for c in upload_type.columns}
    if isinstance(errors, dict):
        for key, msgs in errors.items():
            title = field_to_title.get(key, key)
            if isinstance(msgs, (list, tuple)):
                for m in msgs:
                    rr.issues.append(CellIssue(title, _plain(m)))
            elif isinstance(msgs, dict):
                rr.issues.append(CellIssue(title, _plain(msgs)))
            else:
                rr.issues.append(CellIssue(title, _plain(msgs)))
    else:
        rr.issues.append(CellIssue("Row", _plain(errors)))


def _plain(msg) -> str:
    text = str(msg)
    # Strip common DRF list wrappers
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip("'\"")
    return text


def create_from_check(check: CheckResult) -> List[Any]:
    """Create all rows in one transaction. Re-validates each row with the serializer."""
    if not check.ok:
        raise ValueError("Cannot create: check has errors.")

    created = []
    upload_type = check.upload_type
    operator = check.operator_user
    with transaction.atomic():
        for row in check.rows:
            payload = _normalize_payload(row.payload)
            serializer = upload_type.serializer_class(data=payload)
            if not serializer.is_valid():
                raise ValueError(f"Row {row.row_number} failed re-validation: {serializer.errors}")
            if upload_type.save_instance:
                obj = upload_type.save_instance(serializer, operator)
            else:
                obj = serializer.save()
            created.append(obj)
    return created


def _normalize_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Convert ISO datetime/date strings (from session) back for the serializer."""
    from datetime import date, datetime
    from decimal import Decimal, InvalidOperation

    from django.utils.dateparse import parse_date, parse_datetime
    from django.utils.timezone import get_current_timezone, is_naive, make_aware

    out = {}
    for k, v in payload.items():
        if isinstance(v, str) and k in ("start", "end"):
            dt = parse_datetime(v)
            if dt is None:
                try:
                    dt = datetime.fromisoformat(v)
                except ValueError:
                    out[k] = v
                    continue
            if is_naive(dt):
                dt = make_aware(dt, get_current_timezone())
            out[k] = dt
        elif isinstance(v, str) and k == "effective_date":
            d = parse_date(v)
            if d is None:
                try:
                    d = date.fromisoformat(v)
                except ValueError:
                    out[k] = v
                    continue
            out[k] = d
        elif isinstance(v, str) and k in ("amount", "minimum_charge", "service_fee"):
            try:
                out[k] = Decimal(v)
            except (InvalidOperation, ValueError):
                out[k] = v
        else:
            out[k] = v
    return out
