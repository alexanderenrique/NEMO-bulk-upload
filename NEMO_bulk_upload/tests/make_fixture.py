"""Create a sanitized EBPG-shaped workbook for tests (no real usernames)."""

from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook


def build_ebpg_shaped_fixture(path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "EBPG Cancellations"
    ws.append(["Tool", "User", "Name", "Start", "End", "Note", "Charge check"])

    # Valid-ish rows (ISO text dates) — names resolve only if tests create matching DB rows
    ws.append(
        [
            "EBPG Late Cancel",
            "alice",
            "Alice Example (alice)",
            "2026-08-10 15:30:00",
            "2026-08-10 15:55:00",
            "EBPG Late Cancelation, partial time charged.",
            0.017361,
        ]
    )
    ws.append(
        [
            "EBPG Late Cancel",
            "bob",
            "Bob Example (bob)",
            "2026-08-09 20:30:00",
            "2026-08-09 21:45:00",
            "EBPG Late Cancelation, partial time charged.",
            0.052083,
        ]
    )
    # Excel serial end datetime (2026-08-03 22:45)
    serial_end = (datetime(2026, 8, 3, 22, 45) - datetime(1899, 12, 30)).total_seconds() / 86400.0
    cell_row = [
        "EBPG Late Cancel",
        "alice",
        "Alice Example (alice)",
        "2026-08-03 21:30:00",
        serial_end,
        "EBPG Late Cancelation, partial time charged.",
        0.052083,
    ]
    ws.append(cell_row)
    # Junk rows
    ws.append(["August", None, "Felix Example (felix)", "2026-08-02 19:30:00", "2026-08-03 00:30:00"])
    ws.append(["August", None, "Darrell Example (darrell)", "2026-08-02 21:30:00", "2026-08-03 07:00:00"])

    wb.create_sheet("Comments")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "fixtures" / "ebpg_cancellations_shaped.xlsx"
    build_ebpg_shaped_fixture(out)
    print("Wrote", out)
