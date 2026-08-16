"""Excel / CSV template and errors-file writers."""

from __future__ import annotations

import csv
import io
from typing import List, Optional

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from NEMO_bulk_upload.registry import UploadType
from NEMO_bulk_upload.validate import CheckResult


YELLOW = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
RED = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
HEADER_FONT = Font(bold=True)
THIN = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)


def build_xlsx_template(upload_type: UploadType) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    for idx, col in enumerate(upload_type.columns, start=1):
        cell = ws.cell(row=1, column=idx, value=col.title)
        cell.font = HEADER_FONT
        cell.border = THIN
        if col.required:
            cell.fill = YELLOW
        ws.column_dimensions[get_column_letter(idx)].width = max(14, len(col.title) + 2)
    # Example row
    for idx, col in enumerate(upload_type.columns, start=1):
        ws.cell(row=2, column=idx, value=col.example or "")
    ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_csv_template(upload_type: UploadType) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([c.title for c in upload_type.columns])
    writer.writerow([c.example or "" for c in upload_type.columns])
    return buf.getvalue().encode("utf-8-sig")


def _issue_column_index(issue, check: CheckResult, header_index: dict) -> Optional[int]:
    col_idx = header_index.get(issue.column)
    if col_idx is not None:
        return col_idx
    for canon, orig in (check.parse.header_map or {}).items():
        if canon == issue.column and orig in header_index:
            return header_index[orig]
    return None


def build_errors_xlsx(check: CheckResult) -> bytes:
    """Original columns + Errors column; highlight error cells red and warning cells yellow."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Errors"
    headers = list(check.parse.headers) + ["Errors"]
    ignored = set(check.ignored_headers())
    for idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx, value=h)
        cell.font = HEADER_FONT
        cell.border = THIN
        if h in ignored:
            cell.fill = YELLOW

    # Map original header -> column index
    header_index = {h: i + 1 for i, h in enumerate(check.parse.headers)}

    for row_result in check.rows:
        r = row_result.row_number
        for h in check.parse.headers:
            val = row_result.raw.get(h, "")
            if hasattr(val, "isoformat"):
                val = val.isoformat(sep=" ", timespec="seconds")
            cell = ws.cell(row=r, column=header_index[h], value=val if val is not None else "")
            if h in ignored:
                cell.fill = YELLOW

        error_msgs = [f"{i.column}: {i.message}" for i in row_result.issues if i.level == "error"]
        warn_msgs = [f"{i.column}: {i.message}" for i in row_result.issues if i.level == "warning"]
        all_msgs = error_msgs + [f"(warning) {m}" for m in warn_msgs]
        ws.cell(row=r, column=len(headers), value=" | ".join(all_msgs))

        # Warnings first, then errors so red wins if a cell has both.
        for issue in row_result.issues:
            col_idx = _issue_column_index(issue, check, header_index)
            if not col_idx:
                continue
            if issue.level == "warning":
                ws.cell(row=r, column=col_idx).fill = YELLOW
            elif issue.level == "error":
                ws.cell(row=r, column=col_idx).fill = RED

    for idx in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 18
    ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
