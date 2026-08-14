"""Parse .xlsx and .csv into rows of dicts keyed by original headers."""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from NEMO_bulk_upload.registry import UploadType, _norm


MAX_ROWS_DEFAULT = 2000


@dataclass
class ParseResult:
    headers: List[str] = field(default_factory=list)  # original headers as in file
    rows: List[Dict[str, Any]] = field(default_factory=list)  # 0-based data; values as read
    sheet_name: str = ""
    errors: List[str] = field(default_factory=list)  # file-level hard errors
    warnings: List[str] = field(default_factory=list)
    # Map canonical title -> original header present in file (or None if missing)
    header_map: Dict[str, Optional[str]] = field(default_factory=dict)
    content_hash: str = ""
    filename: str = ""


def file_content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_upload(file_obj, upload_type: UploadType, filename: str = "") -> ParseResult:
    """Parse uploaded file. file_obj must be readable bytes/file-like."""
    name = filename or getattr(file_obj, "name", "") or ""
    raw = file_obj.read() if hasattr(file_obj, "read") else file_obj
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    result = ParseResult(content_hash=file_content_hash(raw), filename=name)
    lower = name.lower()

    if lower.endswith(".csv"):
        _parse_csv(raw, result)
    elif lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        _parse_xlsx(raw, result)
    else:
        result.errors.append(
            "Please upload an Excel workbook (.xlsx) or a CSV file (.csv)."
        )
        return result

    if result.errors:
        return result

    _map_headers(result, upload_type)
    max_rows = upload_type.max_rows or MAX_ROWS_DEFAULT
    if len(result.rows) > max_rows:
        result.errors.append(
            f"This file has {len(result.rows)} rows. The limit is {max_rows}. Split the file and try again."
        )
    return result


def _parse_csv(raw: bytes, result: ParseResult) -> None:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("latin-1")
        except UnicodeDecodeError:
            result.errors.append("We could not read this CSV. Save it as UTF-8 and try again.")
            return
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        result.errors.append("This CSV is empty.")
        return
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    if not any(headers):
        result.errors.append("The first row must have column headers.")
        return
    result.headers = headers
    result.sheet_name = "csv"
    for row in rows[1:]:
        if not any(str(c).strip() for c in row if c is not None):
            continue
        d = {}
        for i, h in enumerate(headers):
            if not h:
                continue
            d[h] = row[i] if i < len(row) else ""
        result.rows.append(d)


def _parse_xlsx(raw: bytes, result: ParseResult) -> None:
    try:
        from openpyxl import load_workbook
    except ImportError:
        result.errors.append("Excel support requires openpyxl. Ask an admin to install it.")
        return

    try:
        wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
    except Exception:
        result.errors.append("We could not open this Excel file. Save it as .xlsx and try again.")
        return

    if not wb.sheetnames:
        result.errors.append("This workbook has no sheets.")
        return

    ws = wb[wb.sheetnames[0]]
    result.sheet_name = wb.sheetnames[0]
    rows_iter = ws.iter_rows(values_only=True)
    try:
        header_row = next(rows_iter)
    except StopIteration:
        result.errors.append("The first sheet is empty.")
        return

    headers = []
    for cell in header_row:
        if cell is None:
            headers.append("")
        else:
            headers.append(str(cell).strip())
    if not any(headers):
        result.errors.append("The first row must have column headers.")
        return
    result.headers = headers

    for row in rows_iter:
        if row is None:
            continue
        values = list(row)
        # pad / trim to header length
        while len(values) < len(headers):
            values.append(None)
        values = values[: len(headers)]
        if not any(v is not None and str(v).strip() != "" for v in values):
            continue
        d = {}
        for h, v in zip(headers, values):
            if not h:
                continue
            d[h] = v
        result.rows.append(d)
    wb.close()


def _map_headers(result: ParseResult, upload_type: UploadType) -> None:
    alias_map = upload_type.all_titles_and_aliases()  # norm -> canonical
    seen_canonical = {}
    unknown = []

    for original in result.headers:
        if not original:
            continue
        key = _norm(original)
        if key == "id":
            result.errors.append(
                'Remove the id column. This page only creates new records.'
            )
            continue
        canonical = alias_map.get(key)
        if canonical:
            if canonical in seen_canonical and seen_canonical[canonical] != original:
                result.warnings.append(
                    f'Column "{original}" maps to the same field as "{seen_canonical[canonical]}". '
                    f'We will use "{seen_canonical[canonical]}".'
                )
            else:
                seen_canonical[canonical] = original
                result.header_map[canonical] = original
        else:
            unknown.append(original)
            result.warnings.append(
                f'Column "{original}" is not used and will be ignored.'
            )

    for col in upload_type.columns:
        if col.title not in result.header_map:
            result.header_map[col.title] = None
            if col.required:
                result.errors.append(
                    f'Required column "{col.title}" is missing. Add it and fill every row.'
                )
            elif col.field == "project":
                result.warnings.append(
                    'No Project / PTA column. If a row has no PTA, we will use that user\'s first active project.'
                )


def cell_value(row: Dict[str, Any], header_map: Dict[str, Optional[str]], canonical: str) -> Any:
    original = header_map.get(canonical)
    if original is None:
        return None
    return row.get(original)
