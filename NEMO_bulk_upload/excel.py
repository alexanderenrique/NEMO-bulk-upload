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


def build_xlsx_template(upload_type: UploadType, timezone_name: str = "America/Los_Angeles") -> bytes:
    wb = Workbook()
    # Instructions
    ws_i = wb.active
    ws_i.title = "Instructions"
    lines = [
        f"Bulk upload: {upload_type.title}",
        upload_type.description,
        "",
        "Use names, not ID numbers. Example tool: EBPG Late Cancel. Example username: junenani.",
        f"Dates and times without a timezone are interpreted in {timezone_name}, then stored in UTC.",
        "Do not add an id column. This page only creates new records.",
        "Extra columns are ignored with a warning (notes columns are fine).",
        "Project / PTA may be left off; we will use each user's first active project and warn you.",
        "",
        "Columns:",
    ]
    for col in upload_type.columns:
        req = "required" if col.required else "optional"
        lines.append(f"  - {col.title} ({req}): {col.help_text or col.example}")
    for i, line in enumerate(lines, start=1):
        ws_i.cell(row=i, column=1, value=line)
    ws_i.column_dimensions["A"].width = 100

    # Data
    ws = wb.create_sheet("Data")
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


def build_errors_xlsx(check: CheckResult) -> bytes:
    """Original columns + Errors column; highlight error cells."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Errors"
    headers = list(check.parse.headers) + ["Errors"]
    for idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx, value=h)
        cell.font = HEADER_FONT
        cell.border = THIN

    # Map original header -> column index
    header_index = {h: i + 1 for i, h in enumerate(check.parse.headers)}

    for row_result in check.rows:
        r = row_result.row_number
        for h in check.parse.headers:
            val = row_result.raw.get(h, "")
            if hasattr(val, "isoformat"):
                val = val.isoformat(sep=" ", timespec="seconds")
            ws.cell(row=r, column=header_index[h], value=val if val is not None else "")

        error_msgs = [f"{i.column}: {i.message}" for i in row_result.issues if i.level == "error"]
        warn_msgs = [f"{i.column}: {i.message}" for i in row_result.issues if i.level == "warning"]
        all_msgs = error_msgs + [f"(warning) {m}" for m in warn_msgs]
        ws.cell(row=r, column=len(headers), value=" | ".join(all_msgs))

        for issue in row_result.issues:
            if issue.level != "error":
                continue
            # Highlight matching original column if present
            col_idx = header_index.get(issue.column)
            if col_idx is None:
                # try canonical via header_map reverse
                for canon, orig in check.parse.header_map.items():
                    if canon == issue.column and orig in header_index:
                        col_idx = header_index[orig]
                        break
            if col_idx:
                ws.cell(row=r, column=col_idx).fill = RED

    for idx in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 18
    ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
