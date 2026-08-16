from typing import Optional

from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.utils.timezone import get_current_timezone
from django.views.decorators.http import require_GET, require_http_methods

from NEMO_bulk_upload.excel import build_csv_template, build_errors_xlsx, build_xlsx_template
from NEMO_bulk_upload.models import BulkUploadLog
from NEMO_bulk_upload.parse import parse_upload
from NEMO_bulk_upload.registry import get_type, list_types, types_for_user
from NEMO_bulk_upload.validate import CheckResult, create_from_check, run_check

SESSION_KEY = "bulk_upload_check"


def _ensure_types():
    from NEMO_bulk_upload.types import register_types

    register_types()


def _header_warning_title(check: CheckResult, header: str) -> str:
    for warning in check.file_warnings:
        if f'"{header}"' in warning:
            return warning
    return "This column is not used and will be ignored."


def _preview_headers(check: Optional[CheckResult]):
    if not check:
        return []
    ignored = set(check.ignored_headers())
    return [
        {
            "name": h,
            "css": "cell-warning" if h in ignored else "",
            "title": _header_warning_title(check, h) if h in ignored else "",
        }
        for h in check.parse.headers
    ]


def _preview_rows(check: Optional[CheckResult], show_pta: bool = True):
    if not check:
        return []
    rows = []
    header_map = check.parse.header_map or {}
    # Reverse: original header -> canonical title for issue matching
    orig_to_canon = {v: k for k, v in header_map.items() if v}
    ignored = set(check.ignored_headers())

    for row in check.rows:
        cells = []
        for h in check.parse.headers:
            css = row.cell_class(h)
            title = row.cell_title(h)
            if not css:
                canon = orig_to_canon.get(h)
                if canon:
                    css = row.cell_class(canon)
                    title = row.cell_title(canon)
            if not css and h in ignored:
                css = "cell-warning"
                title = _header_warning_title(check, h)
            cells.append({"value": row.display_value(h), "css": css, "title": title})
        entry = {
            "row_number": row.row_number,
            "cells": cells,
            "pta": "",
            "pta_css": "",
            "pta_title": "",
        }
        if show_pta:
            entry["pta"] = row.resolved_pta()
            entry["pta_css"] = (
                row.cell_class("Project / PTA") or row.cell_class("Project") or row.cell_class("PTA")
            )
            entry["pta_title"] = (
                row.cell_title("Project / PTA") or row.cell_title("Project") or row.cell_title("PTA")
            )
        rows.append(entry)
    return rows


def _user_can_use(user) -> bool:
    return user.is_authenticated and user.has_perm("bulk_upload.use_bulk_upload")


def _upload_context(request, upload_type, **extra):
    show_pta = upload_type.has_project_column()
    ctx = {
        "upload_type": upload_type,
        "timezone_name": str(get_current_timezone()),
        "has_add_perm": request.user.has_perm(upload_type.add_permission),
        "can_create": False,
        "preview_rows": [],
        "preview_headers": [],
        "show_pta_column": show_pta,
        "pta_header_css": "",
    }
    ctx.update(extra)
    check = ctx.get("check_result")
    if check:
        ctx["preview_rows"] = _preview_rows(check, show_pta=show_pta)
        ctx["preview_headers"] = _preview_headers(check)
        if show_pta:
            ctx["pta_header_css"] = (
                "cell-warning"
                if any(r.get("pta_css") == "cell-warning" for r in ctx["preview_rows"])
                else ""
            )
    return ctx


@login_required
@permission_required("bulk_upload.use_bulk_upload", raise_exception=True)
@require_GET
def bulk_upload_picker(request):
    _ensure_types()
    types = types_for_user(request.user)
    # Also show types they can view but not create? Plan: only types with add_ permission.
    # If they have use_bulk_upload but no add_usageevent, still show the type but Create will fail.
    all_types = list_types()
    return render(
        request,
        "NEMO_bulk_upload/picker.html",
        {
            "upload_types": all_types,
            "creatable_slugs": {t.slug for t in types},
        },
    )


@login_required
@permission_required("bulk_upload.use_bulk_upload", raise_exception=True)
@require_http_methods(["GET", "POST"])
def bulk_upload_type(request, type_slug: str):
    _ensure_types()
    upload_type = get_type(type_slug)
    if not upload_type:
        raise Http404("Unknown upload type")

    check_result = None
    session_ok = False
    session_data = request.session.get(SESSION_KEY) or {}

    if request.method == "POST":
        action = request.POST.get("action", "check")
        if action == "create":
            return _handle_create(request, upload_type, session_data)
        return _handle_check(request, upload_type)

    # GET: restore check preview from session if same type
    if session_data.get("type_slug") == type_slug and session_data.get("ok") is not None:
        session_ok = bool(session_data.get("ok"))
        check_result = _hydrate_check_from_session(session_data, upload_type)

    return render(
        request,
        "NEMO_bulk_upload/upload.html",
        _upload_context(
            request,
            upload_type,
            check_result=check_result,
            can_create=session_ok and request.user.has_perm(upload_type.add_permission),
            confirm_message=upload_type.confirm_template.format(count=session_data.get("row_count", 0))
            if session_ok
            else "",
            filename=session_data.get("filename", ""),
        ),
    )


def _handle_check(request, upload_type):
    uploaded = request.FILES.get("file")
    if not uploaded:
        return render(
            request,
            "NEMO_bulk_upload/upload.html",
            _upload_context(request, upload_type, form_error="Choose an Excel or CSV file first."),
        )

    parse = parse_upload(uploaded, upload_type, filename=uploaded.name)
    check = run_check(parse, upload_type, operator=request.user)

    # Store serializable check in session for Create gate
    _store_check_session(request, check)

    BulkUploadLog.objects.create(
        user=request.user,
        type_slug=upload_type.slug,
        filename=uploaded.name,
        row_count=len(check.rows),
        outcome=BulkUploadLog.Outcome.CHECKED,
        message=f"{check.error_count} errors, {check.warning_count} warnings",
    )

    return render(
        request,
        "NEMO_bulk_upload/upload.html",
        _upload_context(
            request,
            upload_type,
            check_result=check,
            can_create=check.ok and request.user.has_perm(upload_type.add_permission),
            confirm_message=upload_type.confirm_template.format(count=len(check.rows)) if check.ok else "",
            filename=uploaded.name,
        ),
    )


def _handle_create(request, upload_type, session_data):
    if not request.user.has_perm(upload_type.add_permission):
        return HttpResponseForbidden("You do not have permission to create these records.")

    if session_data.get("type_slug") != upload_type.slug or not session_data.get("ok"):
        return render(
            request,
            "NEMO_bulk_upload/upload.html",
            _upload_context(
                request,
                upload_type,
                form_error="Run Check for errors on this file and fix any problems before creating records.",
            ),
        )

    # Rebuild check from stored payloads for re-validation
    from NEMO_bulk_upload.parse import ParseResult
    from NEMO_bulk_upload.validate import CheckResult, RowResult

    parse = ParseResult(
        headers=session_data.get("headers", []),
        header_map=session_data.get("header_map", {}),
        content_hash=session_data.get("content_hash", ""),
        filename=session_data.get("filename", ""),
    )
    check = CheckResult(upload_type=upload_type, parse=parse, operator_user=request.user)
    for item in session_data.get("rows", []):
        rr = RowResult(
            row_number=item["row_number"],
            raw=item.get("raw", {}),
            preview=item.get("preview", {}),
            payload=item["payload"],
        )
        check.rows.append(rr)

    try:
        created = create_from_check(check)
    except Exception as e:
        BulkUploadLog.objects.create(
            user=request.user,
            type_slug=upload_type.slug,
            filename=session_data.get("filename", ""),
            row_count=len(check.rows),
            outcome=BulkUploadLog.Outcome.FAILED,
            message=str(e),
        )
        return render(
            request,
            "NEMO_bulk_upload/upload.html",
            _upload_context(
                request,
                upload_type,
                form_error=f"Create failed: {e}",
                check_result=_hydrate_check_from_session(session_data, upload_type),
                can_create=True,
                confirm_message=upload_type.confirm_template.format(count=len(check.rows)),
            ),
        )

    BulkUploadLog.objects.create(
        user=request.user,
        type_slug=upload_type.slug,
        filename=session_data.get("filename", ""),
        row_count=len(created),
        outcome=BulkUploadLog.Outcome.CREATED,
        message=upload_type.success_template.format(count=len(created)),
    )
    # Clear session gate
    if SESSION_KEY in request.session:
        del request.session[SESSION_KEY]

    return render(
        request,
        "NEMO_bulk_upload/upload.html",
        _upload_context(
            request,
            upload_type,
            success_message=upload_type.success_template.format(count=len(created)),
        ),
    )


def _store_check_session(request, check: CheckResult) -> None:
    rows_data = []
    for r in check.rows:
        preview = {
            k: v for k, v in r.preview.items() if k not in ("_resolved", "_resolved_objs")
        }
        # stringify preview values for JSON
        preview_s = {}
        for k, v in preview.items():
            preview_s[k] = v if isinstance(v, (str, int, float, bool)) or v is None else str(v)
        payload = {}
        for k, v in r.payload.items():
            if hasattr(v, "isoformat"):
                payload[k] = v.isoformat()
            elif hasattr(v, "as_tuple"):  # Decimal
                payload[k] = str(v)
            else:
                payload[k] = v
        raw_s = {}
        for k, v in r.raw.items():
            if hasattr(v, "isoformat"):
                raw_s[k] = v.isoformat(sep=" ", timespec="seconds")
            else:
                raw_s[k] = v if isinstance(v, (str, int, float, bool)) or v is None else str(v)
        issues = [{"column": i.column, "message": i.message, "level": i.level} for i in r.issues]
        rows_data.append(
            {
                "row_number": r.row_number,
                "raw": raw_s,
                "preview": preview_s,
                "payload": payload,
                "issues": issues,
            }
        )

    request.session[SESSION_KEY] = {
        "type_slug": check.upload_type.slug,
        "ok": check.ok,
        "content_hash": check.parse.content_hash,
        "filename": check.parse.filename,
        "headers": check.parse.headers,
        "header_map": check.parse.header_map,
        "file_errors": check.file_errors,
        "file_warnings": check.file_warnings,
        "row_count": len(check.rows),
        "rows": rows_data,
    }
    request.session.modified = True


def _hydrate_check_from_session(session_data, upload_type) -> Optional[CheckResult]:
    from NEMO_bulk_upload.parse import ParseResult
    from NEMO_bulk_upload.validate import CellIssue, CheckResult, RowResult

    parse = ParseResult(
        headers=session_data.get("headers", []),
        header_map=session_data.get("header_map", {}),
        content_hash=session_data.get("content_hash", ""),
        filename=session_data.get("filename", ""),
        errors=list(session_data.get("file_errors", [])),
        warnings=list(session_data.get("file_warnings", [])),
    )
    check = CheckResult(
        upload_type=upload_type,
        parse=parse,
        file_errors=list(session_data.get("file_errors", [])),
        file_warnings=list(session_data.get("file_warnings", [])),
    )
    for item in session_data.get("rows", []):
        rr = RowResult(
            row_number=item["row_number"],
            raw=item.get("raw", {}),
            preview=item.get("preview", {}),
            payload=item.get("payload", {}),
        )
        for iss in item.get("issues", []):
            rr.issues.append(CellIssue(iss["column"], iss["message"], iss.get("level", "error")))
        check.rows.append(rr)
    return check


@login_required
@permission_required("bulk_upload.use_bulk_upload", raise_exception=True)
@require_GET
def bulk_upload_template(request, type_slug: str, fmt: str):
    _ensure_types()
    upload_type = get_type(type_slug)
    if not upload_type:
        raise Http404()
    if fmt == "csv":
        data = build_csv_template(upload_type)
        response = HttpResponse(data, content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{type_slug}_template.csv"'
        return response
    data = build_xlsx_template(upload_type)
    response = HttpResponse(
        data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{type_slug}_template.xlsx"'
    return response


@login_required
@permission_required("bulk_upload.use_bulk_upload", raise_exception=True)
@require_GET
def bulk_upload_errors_file(request, type_slug: str):
    _ensure_types()
    upload_type = get_type(type_slug)
    if not upload_type:
        raise Http404()
    session_data = request.session.get(SESSION_KEY) or {}
    if session_data.get("type_slug") != type_slug:
        raise Http404("No checked file in this session.")
    check = _hydrate_check_from_session(session_data, upload_type)
    data = build_errors_xlsx(check)
    response = HttpResponse(
        data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{type_slug}_errors.xlsx"'
    return response
