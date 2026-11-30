"""Reading and validating CSV exports.

Every problem is reported with file, row and column, because a report built on silently
coerced data is worse than no report. Up to MAX_ERRORS problems are collected before stopping,
so a user can fix a file in one pass instead of one error at a time.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

MAX_ERRORS = 25


class DataError(Exception):
    """The input cannot be used. The message lists every problem found, with row numbers."""


def parse_date(text: str) -> date:
    return date.fromisoformat(text.strip())


def parse_money(text: str) -> float:
    """Accepts '1299', '1299.50' and '1,299.50'. Rejects negatives and non-numbers."""
    value = float(text.strip().replace(",", ""))
    if value < 0:
        raise ValueError("negative amount")
    return value


def parse_month(text: str) -> str:
    t = text.strip()
    if len(t) != 7 or t[4] != "-" or not (t[:4].isdigit() and t[5:].isdigit()) or not 1 <= int(t[5:]) <= 12:
        raise ValueError("expected YYYY-MM")
    return t


def read_table(path: str | Path, required: dict, optional: dict | None = None) -> list[dict]:
    """Read a CSV into dicts. `required` and `optional` map column name -> parser function."""
    path = Path(path)
    optional = optional or {}
    try:
        fh = path.open(newline="", encoding="utf-8-sig")
    except OSError as exc:
        raise DataError(f"{path}: cannot open ({exc.strerror})") from exc
    with fh:
        reader = csv.DictReader(fh)
        header = [h.strip() for h in (reader.fieldnames or [])]
        reader.fieldnames = header
        missing = [c for c in required if c not in header]
        if missing:
            raise DataError(f"{path}: missing required column(s) {missing}; found {header}")
        rows, errors = [], []
        for n, raw in enumerate(reader, start=2):          # row 1 is the header
            row = {}
            for col, parser in {**required, **optional}.items():
                text = raw.get(col)
                if text is None or text.strip() == "":
                    if col in required:
                        errors.append(f"{path.name} row {n}: column '{col}' is empty")
                    continue
                try:
                    row[col] = parser(text)
                except (ValueError, TypeError) as exc:
                    errors.append(f"{path.name} row {n}: column '{col}' has bad value {text!r} ({exc})")
            if len(errors) >= MAX_ERRORS:
                errors.append(f"... stopped after {MAX_ERRORS} problems")
                break
            if not any(f"row {n}:" in e for e in errors):
                rows.append(row)
        if errors:
            raise DataError("\n".join(errors))
    if not rows:
        raise DataError(f"{path}: no data rows")
    return rows


def require_unique(rows: list[dict], key: str, name: str) -> None:
    seen, dupes = set(), set()
    for r in rows:
        k = r[key]
        (dupes if k in seen else seen).add(k)
    if dupes:
        sample = sorted(map(str, dupes))[:5]
        raise DataError(f"{name}: {len(dupes)} duplicate {key} value(s), for example {sample}")
