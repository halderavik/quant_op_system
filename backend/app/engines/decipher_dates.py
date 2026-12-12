"""Date questions: a text box with a real-date check, ranges, and date conditions.

Checked live on selfserve/563/261207 (compat 153): Decipher has no ``date`` verifier and no
date-picker style, so a date is typed. Survey code has ``datetime`` without an import, so a
range can be relative to the day the respondent answers ("in the last 12 months").

A date is compared as the number YYYYMMDD (a month-and-year answer is the first of the month).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_FORMAT = "YYYY-MM-DD"


@dataclass(frozen=True)
class DateFormat:
    """How a typed date is laid out: its separator, its parts in order and their lengths."""

    separator: str
    parts: tuple[str, ...]  # "y", "m", "d" in the order typed

    @property
    def lengths(self) -> list[int]:
        return [4 if part == "y" else 2 for part in self.parts]

    def slice_of(self, part: str) -> tuple[int, int] | None:
        """Where ``part`` sits in a well-formed answer."""
        if part not in self.parts:
            return None
        start = 0
        for name, size in zip(self.parts, self.lengths, strict=True):
            if name == part:
                return start, start + size
            start += size + len(self.separator)
        return None


FORMATS = {
    "YYYY-MM-DD": DateFormat("-", ("y", "m", "d")),
    "MM/DD/YYYY": DateFormat("/", ("m", "d", "y")),
    "DD/MM/YYYY": DateFormat("/", ("d", "m", "y")),
    "MM/YYYY": DateFormat("/", ("m", "y")),
}

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_RELATIVE = re.compile(r"^(?:today|([+-]\d+)\s*([my]))$", re.IGNORECASE)


def date_format(name: str | None) -> DateFormat:
    """The layout for a plan's ``date_format`` (YYYY-MM-DD when unset)."""
    return FORMATS[name or DEFAULT_FORMAT]


def parse_bound(text: str | None) -> tuple[str, int] | None:
    """A range end: ("fixed", YYYYMMDD) for 2025-01-31, ("months", N) for today, -12m or -2y.

    Returns:
        None when ``text`` is empty or not a date this module reads.
    """
    if not text:
        return None
    value = text.strip()
    fixed = _ISO.match(value)
    if fixed:
        year, month, day = (int(part) for part in fixed.groups())
        return ("fixed", year * 10000 + month * 100 + day) if real_date(year, month, day) else None
    relative = _RELATIVE.match(value)
    if relative is None:
        return None
    if relative.group(1) is None:
        return "months", 0
    amount = int(relative.group(1))
    return "months", amount * (12 if relative.group(2).lower() == "y" else 1)


def real_date(year: int, month: int, day: int) -> bool:
    """Whether the day exists (leap years included)."""
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return 1 <= month <= 12 and 1 <= day <= days[month - 1]


def stamp_expr(name: str, fmt: DateFormat) -> str:
    """Decipher code for the answer as YYYYMMDD (0 when blank)."""

    typed = f'{name}.val.replace("&#47;", "/")'

    def piece(part: str) -> str:
        where = fmt.slice_of(part)
        return f"{typed}[{where[0]}:{where[1]}]" if where else '"01"'

    return f"(int({piece('y')} + {piece('m')} + {piece('d')}) if {name}.val else 0)"


def bound_expr(bound: tuple[str, int]) -> str:
    """Decipher code for a range end as YYYYMMDD; a relative end reads today's date."""
    kind, value = bound
    if kind == "fixed":
        return str(value)
    today = "datetime.date.today()"
    months = f"({today}.year * 12 + {today}.month - 1 + ({value}))"
    return f"(({months} // 12) * 10000 + ({months} % 12 + 1) * 100 + {today}.day)"


def show_bound(bound: tuple[str, int], fmt: DateFormat) -> str:
    """A range end in words for an error message."""
    kind, value = bound
    if kind == "fixed":
        year, month, day = value // 10000, value // 100 % 100, value % 100
        parts = {"y": f"{year:04d}", "m": f"{month:02d}", "d": f"{day:02d}"}
        return fmt.separator.join(parts[part] for part in fmt.parts)
    if value == 0:
        return "today"
    size = abs(value)
    span = (
        f"{size // 12} year{'s' if size // 12 != 1 else ''}"
        if size % 12 == 0
        else (f"{size} month{'s' if size != 1 else ''}")
    )
    return f"{span} ago" if value < 0 else f"{span} from today"


def date_validate(
    label: str, format_name: str | None, low: str | None, high: str | None
) -> tuple[str, list[str]]:
    """Decipher validate code: a real date in the format, inside the range.

    Returns:
        The code, and warnings for range ends that could not be read.
    """
    fmt = date_format(format_name)
    shown = format_name or DEFAULT_FORMAT
    warnings: list[str] = []
    bounds: list[tuple[str, tuple[str, int]]] = []
    for side, text in (("min", low), ("max", high)):
        bound = parse_bound(text)
        if text and bound is None:
            warnings.append(
                f"{label}: the date range {side} {text!r} is not a date (YYYY-MM-DD) or a "
                "span such as today, -12m or -2y, so it is not checked"
            )
        elif bound is not None:
            bounds.append((side, bound))
    index = {part: position for position, part in enumerate(fmt.parts)}
    lines = [
        # Reason: Decipher stores a typed "/" as "&#47;" before survey code reads it
        # (checked live on selfserve/563/261207).
        f'value = ({label}.val or "").strip().replace("&#47;", "/")',
        f'parts = value.split("{fmt.separator}")',
        f"ok = len(parts) == {len(fmt.parts)} and all([part.isdigit() for part in parts]) "
        f"and [len(part) for part in parts] == {fmt.lengths}",
        "if ok:",
        f"    year = int(parts[{index['y']}])",
        f"    month = int(parts[{index['m']}])",
        f"    day = int(parts[{index['d']}])" if "d" in index else "    day = 1",
        "    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)",
        "    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]",
        "    ok = 1 <= month <= 12 and 1 <= day <= days[month - 1]",
        "if value and not ok:",
        f'    error("Please enter a real date as {shown}")',
    ]
    month_only = "d" not in index
    for side, bound in bounds:
        limit = bound_expr(bound)
        if month_only:
            # Reason: a month-and-year answer is compared by month.
            limit = f"({limit} // 100)"
            stamp = "(year * 100 + month)"
        else:
            stamp = "(year * 10000 + month * 100 + day)"
        words = show_bound(bound, fmt)
        if side == "min":
            lines += [
                f"elif value and {stamp} < {limit}:",
                f'    error("Please enter a date no earlier than {words}")',
            ]
        else:
            lines += [
                f"elif value and {stamp} > {limit}:",
                f'    error("Please enter a date no later than {words}")',
            ]
    return "\n".join(lines) + "\n", warnings


def answer_stamp(text: object, format_name: str | None) -> int | None:
    """A typed answer as YYYYMMDD, or None when it is not a real date in the format."""
    fmt = date_format(format_name)
    parts = str(text or "").strip().split(fmt.separator)
    if len(parts) != len(fmt.parts) or not all(part.isdigit() for part in parts):
        return None
    if [len(part) for part in parts] != fmt.lengths:
        return None
    named = {name: int(part) for name, part in zip(fmt.parts, parts, strict=True)}
    year, month, day = named["y"], named["m"], named.get("d", 1)
    return year * 10000 + month * 100 + day if real_date(year, month, day) else None


def bound_stamp(bound: tuple[str, int], today: object) -> int:
    """A range end as YYYYMMDD on ``today`` (a date), as ``bound_expr`` computes it in the survey."""
    kind, value = bound
    if kind == "fixed":
        return value
    months = today.year * 12 + today.month - 1 + value  # type: ignore[attr-defined]
    return (months // 12) * 10000 + (months % 12 + 1) * 100 + today.day  # type: ignore[attr-defined]


def date_comparison(name: str, format_name: str | None, op: str, value: object) -> str | None:
    """A condition on a date answer ("bought after 2025-06-01", "in the last 3 months").

    Returns:
        Decipher code, or None when ``value`` is not a date this module reads.
    """
    bound = parse_bound(str(value))
    if bound is None:
        return None
    symbol = {"eq": "==", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}.get(op)
    if symbol is None:
        return None
    fmt = date_format(format_name)
    stamp = stamp_expr(name, fmt)
    limit = bound_expr(bound)
    if "d" not in fmt.parts:
        stamp, limit = f"({stamp} // 100)", f"({limit} // 100)"
    return f"({name}.val and {stamp} {symbol} {limit})"


__all__ = [
    "DEFAULT_FORMAT",
    "answer_stamp",
    "bound_stamp",
    "FORMATS",
    "DateFormat",
    "bound_expr",
    "date_comparison",
    "date_format",
    "date_validate",
    "parse_bound",
    "real_date",
    "show_bound",
    "stamp_expr",
]
