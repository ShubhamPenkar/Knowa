"""Read an Excel workbook as if it had been saved as CSV.

Going through CSV means a file behaves the same whichever way the owner saved it:
numbers, dates and blanks end up with the same types in both.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime, time
from typing import Any, Optional

import pandas as pd

EXTENSIONS = (".xlsx", ".xlsm")
MAX_UNPACKED = 400 * 1024 * 1024  # a small workbook can unpack into gigabytes
HEADER_SEARCH = 20

_ZIP = b"PK\x03\x04"
_OLD = b"\xd0\xcf\x11\xe0"  # an .xls file, or a workbook locked with a password


class ExcelError(ValueError):
    """A sentence the owner can act on."""


def is_excel(content: bytes) -> bool:
    return content.startswith((_ZIP, _OLD))


def excel_to_csv(content: bytes) -> tuple[bytes, Optional[str]]:
    """The fullest visible sheet as CSV, and its name if there was a choice of sheets."""
    if content.startswith(_OLD):
        raise ExcelError(
            "Knowa can't open this workbook. If it has a password, remove it. If it's an older "
            ".xls file, open it in Excel and save it as .xlsx."
        )
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise ExcelError("That workbook is too large. Save just the customer sheet as its own file.")
        with pd.ExcelFile(io.BytesIO(content), engine="openpyxl") as book:
            sheets = {
                name: _tidy(book.parse(name, header=None, dtype=object))
                for name in book.sheet_names
                if getattr(book.book[name], "sheet_state", "visible") == "visible"
            }
    except ExcelError:
        raise
    except Exception:
        raise ExcelError("Knowa couldn't read that file. Open it in Excel, save it as .xlsx and try again.") from None
    tables = {name: t for name, t in sheets.items() if t is not None}
    if not tables:
        raise ExcelError("That workbook looks empty. It needs a row of column names and at least one customer.")
    best = max(tables, key=lambda name: len(tables[name]))
    return tables[best].to_csv(index=False).encode("utf-8"), best if len(tables) > 1 else None


def _tidy(raw: pd.DataFrame) -> Optional[pd.DataFrame]:
    """Find the row of column names, below any title, and drop empty rows and columns."""
    raw = raw.dropna(how="all").dropna(how="all", axis=1)
    if len(raw) < 2 or raw.shape[1] < 2:
        return None
    filled = raw.notna().sum(axis=1)
    enough = max(2, 0.6 * filled.head(50).max())
    header = next((i for i, n in enumerate(filled.head(HEADER_SEARCH)) if n >= enough), 0)
    body = raw.iloc[header + 1 :]
    if body.empty:
        return None
    body = body.apply(lambda column: column.map(_plain))
    body.columns = [
        " ".join(str(_plain(c)).split()) if pd.notna(c) else f"Unnamed: {i}"
        for i, c in enumerate(raw.iloc[header])
    ]
    return body


def _plain(value: Any) -> Any:
    """Dates as 2026-01-31, the way they'd look in a careful CSV."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time(0) else value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, (date, time)):
        return value.isoformat()
    return value
