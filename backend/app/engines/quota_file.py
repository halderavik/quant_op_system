"""Read a Decipher quota file (quota.xls) and match it to the questionnaire.

A quota file from a Decipher project has a ``defines`` sheet (marker, condition,
label) and quota sheets. A table starts with ``#=TITLE`` (``#cells:N=TITLE`` picks the
N least-filled cells a respondent qualifies for; ``# 1000 = TITLE`` gives shares of
1000), lists one row per cell with its limit (``inf`` for none), and ends at a blank
row. A cross table names its column markers in the header row; ``#=TITLE | # | ...``
has two row markers per row.

Matching never guesses. A marker's condition is read into the questionnaire's answers
when every row it names is the same answer in the plan (same code and wording, or the
same wording under another code, as ``S1.r98`` "Prefer to self-describe" is code 4 in
the plan). A marker that cannot be read goes on the confirm list, and its tables are
left out. Tables that choose for the respondent (least fill over hidden variables or
over everyone) are kept apart as selections, for the pattern library to program.
"""

from __future__ import annotations

import html
import io
import math
import re
from pathlib import Path

from app.errors import AppError
from app.schemas.decipher import QuotaSheet
from app.schemas.expression import BoolExpr, Comparison, Expr
from app.schemas.package import (
    MarkerMapping,
    QuotaDefine,
    QuotaFile,
    QuotaFileRow,
    QuotaFileTable,
    QuotaSelection,
    SelectionCell,
)
from app.schemas.questionnaire import QuotaCell, QuotaMarker, QuotaPlan, QuotaTable

_HEADER = re.compile(r"^#\s*(?:cells\s*:\s*(\d+))?\s*(\d+)?\s*=\s*(.*)$", re.IGNORECASE)
_TOKEN = re.compile(r"\s+|\(|\)|[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)?|\d+|\S")
_WORDS = re.compile(r"[a-z0-9]+")
_BOT_WORDS = ("honeypot", "honey_pot", "honey pot", "bot", "captcha", "speeder")
_MARKER_ID = re.compile(r"[^A-Za-z0-9_-]+")


def read_workbook(data: bytes, filename: str) -> list[QuotaSheet]:
    """Every sheet of an Excel or CSV file, cell by cell.

    Args:
        data: File bytes.
        filename: Upload name, for its extension.

    Returns:
        Sheets in order. Whole numbers stored as floats come back as ints.

    Raises:
        AppError: The file is not a spreadsheet this server can read.
    """
    suffix = Path(filename).suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:
            raise AppError(f"{filename} could not be read as Excel.", "bad_request", 400) from exc
        return [
            QuotaSheet(
                name=sheet.title,
                rows=[[_cell(value) for value in row] for row in sheet.iter_rows(values_only=True)],
            )
            for sheet in book.worksheets
        ]
    if suffix == ".xls":
        import xlrd

        try:
            book = xlrd.open_workbook(file_contents=data)
        except Exception as exc:
            raise AppError(f"{filename} could not be read as Excel.", "bad_request", 400) from exc
        return [
            QuotaSheet(
                name=sheet.name,
                rows=[[_cell(value) for value in sheet.row_values(i)] for i in range(sheet.nrows)],
            )
            for sheet in book.sheets()
        ]
    if suffix == ".csv":
        import csv

        text = data.decode("utf-8-sig", errors="replace")
        return [
            QuotaSheet(
                name=Path(filename).stem,
                rows=[[_cell(v) for v in row] for row in csv.reader(io.StringIO(text))],
            )
        ]
    raise AppError(f"{filename} is not an Excel or CSV file.", "unsupported_file", 400)


def is_quota_file(sheets: list[QuotaSheet]) -> bool:
    """A Decipher quota file has a defines sheet and at least one ``#=`` table."""
    has_defines = any(sheet.name.strip().lower() == "defines" for sheet in sheets)
    has_table = any(
        row and isinstance(row[0], str) and _HEADER.match(row[0].strip())
        for sheet in sheets
        for row in sheet.rows
    )
    return has_defines and has_table


def parse_quota_file(sheets: list[QuotaSheet], filename: str) -> QuotaFile:
    """Read the defines and every table, as the file lays them out.

    Args:
        sheets: The workbook's sheets.
        filename: Upload name.

    Returns:
        The quota file, not yet matched to a questionnaire.
    """
    defines: list[QuotaDefine] = []
    tables: list[QuotaFileTable] = []
    for sheet in sheets:
        if sheet.name.strip().lower() == "defines":
            for row in sheet.rows:
                cells = [_text(value) for value in row] + ["", "", ""]
                if cells[0] and not cells[0].startswith("#"):
                    defines.append(
                        QuotaDefine(
                            name=cells[0],
                            condition=cells[1],
                            label=html.unescape(cells[2]).strip(),
                        )
                    )
            continue
        tables.extend(_sheet_tables(sheet))
    return QuotaFile(filename=filename, defines=defines, tables=tables)


def _sheet_tables(sheet: QuotaSheet) -> list[QuotaFileTable]:
    """The tables on one quota sheet."""
    tables: list[QuotaFileTable] = []
    current: QuotaFileTable | None = None
    depth = 1
    previous: list[str] = []
    for row in sheet.rows:
        cells = [_text(value) for value in row]
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            current = None
            continue
        match = _HEADER.match(cells[0]) if cells[0].startswith("#") else None
        if match:
            rest = cells[1:]
            depth = 1 + sum(1 for cell in rest if cell == "#")
            current = QuotaFileTable(
                sheet=sheet.name,
                title=match.group(3).strip() or sheet.name,
                pick=int(match.group(1)) if match.group(1) else None,
                scale=int(match.group(2)) if match.group(2) else None,
                columns=[cell for cell in rest if cell and cell != "#"],
            )
            tables.append(current)
            previous = []
            continue
        if current is None:
            continue
        names = [
            cells[place]
            if place < len(cells) and cells[place]
            else (previous[place] if place < len(previous) else "")
            for place in range(depth)
        ]
        previous = names
        width = max(1, len(current.columns))
        limits = [
            cells[depth + place] if depth + place < len(cells) else "" for place in range(width)
        ]
        current.rows.append(QuotaFileRow(markers=names, limits=limits))
    return tables


# Matching to the questionnaire.


class _Answers:
    """The questionnaire's questions and hidden variables, with their codes and wording."""

    def __init__(self, document: object) -> None:
        self.ids: dict[str, str] = {}
        self.options: dict[str, list[tuple[str, str]]] = {}
        for question in getattr(document, "questions", []):
            self.ids[question.id.lower()] = question.id
            self.options[question.id] = [
                (str(option.code), option.label) for option in question.options
            ]
        for variable in getattr(document, "derived_variables", []):
            self.ids[variable.id.lower()] = variable.id
            self.options[variable.id] = [
                (str(value.code), value.label) for value in variable.values
            ]
        for lookup in getattr(document, "lookups", []):
            self.ids[lookup.id.lower()] = lookup.id
            self.options[lookup.id] = [(str(value.code), value.label) for value in lookup.values]

    def find(self, name: str) -> str | None:
        return self.ids.get(name.lower())


def map_quota_file(quota_file: QuotaFile, document: object) -> QuotaFile:
    """Match the file's markers and tables to the questionnaire.

    Args:
        quota_file: The parsed file.
        document: Questionnaire (questions, derived variables, lookups).

    Returns:
        The file with mappings, confirm list, left-out tables and selections filled in.
    """
    answers = _Answers(document)
    defines = {define.name: define for define in quota_file.defines}
    mappings: list[MarkerMapping] = []
    expressions: dict[str, Expr | None] = {}
    problems: dict[str, str] = {}
    missing: dict[str, set[str]] = {}
    everyone: set[str] = set()
    for define in quota_file.defines:
        condition = define.condition.strip()
        if condition.lower() in {"plus", "1", "true", ""}:
            everyone.add(define.name)
            expressions[define.name] = None
            continue
        try:
            expr, notes, unknown = _read_condition(condition, define.label, answers)
        except _Unreadable as exc:
            problems[define.name] = str(exc)
            continue
        if unknown:
            missing[define.name] = unknown
            continue
        expressions[define.name] = expr
        mappings.append(
            MarkerMapping(
                marker=define.name,
                condition=condition,
                mapped_to=_describe(expr, answers),
                note="; ".join(notes),
            )
        )
    confirm = [
        f"Marker {name} ({defines[name].label or defines[name].condition}): {reason}"
        for name, reason in problems.items()
    ]
    left_out: list[str] = []
    selections: list[QuotaSelection] = []
    total: int | None = None
    for table in quota_file.tables:
        names = {name for row in table.rows for name in row.markers} | set(table.columns)
        undefined = sorted(name for name in names if name not in defines)
        if undefined:
            confirm.append(
                f"Table {table.title}: {', '.join(undefined[:5])} not in the defines sheet."
            )
            continue
        if _bot_table(table, defines):
            left_out.append(
                f"{table.title}: bot-check cells; the questionnaire has no question for them."
            )
            continue
        if total is None and _total_table(table, everyone):
            total = _whole(table.rows[0].limits[0])
            continue
        choose = names <= everyone or table.pick is not None
        if choose or names & set(missing):
            reads = sorted(
                {ref for name in names if name in expressions for ref in _refs(expressions[name])}
            )
            hidden = sorted({ref for name in names for ref in missing.get(name, set())})
            selections.append(
                QuotaSelection(
                    table=table.title,
                    sheet=table.sheet,
                    purpose="choose" if choose else "count",
                    pick=table.pick or 1,
                    cells=[
                        SelectionCell(
                            marker=row.markers[0],
                            label=defines[row.markers[0]].label,
                            condition=defines[row.markers[0]].condition,
                            limit=(row.limits or ["inf"])[0] or "inf",
                        )
                        for row in table.rows
                    ],
                    reads=reads,
                )
            )
            if hidden:
                what = "chooses for the respondent through" if choose else "counts by"
                left_out.append(
                    f"{table.title}: {what} {', '.join(hidden)}, which the questionnaire "
                    "does not have yet; kept for the survey to set up."
                )
            continue
        broken = sorted(name for name in names if name in problems)
        if broken:
            left_out.append(f"{table.title}: left out until {', '.join(broken)} is confirmed.")
    return quota_file.model_copy(
        update={
            "mappings": mappings,
            "confirm": confirm,
            "left_out": left_out,
            "selections": selections,
            "total": total,
        }
    )


def quota_plan_from_file(quota_file: QuotaFile, document: object) -> QuotaPlan:
    """The counting tables of a matched quota file, as the survey's quota plan.

    Selections, tables with unconfirmed markers and bot-check tables are not in it.

    Args:
        quota_file: A file already matched with ``map_quota_file``.
        document: The questionnaire it was matched to.

    Returns:
        The quota plan; its unresolved list carries the confirm list.
    """
    answers = _Answers(document)
    defines = {define.name: define for define in quota_file.defines}
    usable: dict[str, Expr | None] = {}
    for define in quota_file.defines:
        condition = define.condition.strip()
        if condition.lower() in {"plus", "1", "true", ""}:
            usable[define.name] = None
            continue
        try:
            expr, _, unknown = _read_condition(condition, define.label, answers)
        except _Unreadable:
            continue
        if not unknown:
            usable[define.name] = expr
    chosen = {selection.table for selection in quota_file.selections}
    left = {line.split(":", 1)[0] for line in quota_file.left_out}
    tables: list[QuotaTable] = []
    used: set[str] = set()
    ids: set[str] = set()
    total_skipped = False
    everyone = {name for name, expr in usable.items() if expr is None}
    for table in quota_file.tables:
        if table.title in chosen or table.title in left:
            continue
        names = {name for row in table.rows for name in row.markers} | set(table.columns)
        if not names <= set(usable) or not names <= set(defines):
            continue
        if not total_skipped and quota_file.total is not None and _total_table(table, everyone):
            total_skipped = True
            continue
        cells: list[QuotaCell] = []
        for row in table.rows:
            columns = table.columns or [None]
            for place, column in enumerate(columns):
                limit_text = row.limits[place] if place < len(row.limits) else ""
                markers = [*row.markers, *([column] if column else [])]
                cell = QuotaCell(markers=markers, limit=None)
                if table.scale and _number(limit_text) is not None:
                    cell.percent = round(_number(limit_text) * 100 / table.scale, 4)
                else:
                    cell.limit = _whole(limit_text)
                cells.append(cell)
                used.update(markers)
        table_id = _unique_id(table.title, ids)
        tables.append(
            QuotaTable(
                id=table_id, title=table.title, cells=cells, note=f"From {quota_file.filename}"
            )
        )
    markers = [
        QuotaMarker(id=name, label=defines[name].label or name, when=usable[name])
        for name in [define.name for define in quota_file.defines]
        if name in used
    ]
    return QuotaPlan(
        total=quota_file.total,
        markers=markers,
        tables=tables,
        unresolved=[*quota_file.confirm],
    )


class _Unreadable(Exception):
    """A condition this reader cannot turn into the questionnaire's answers."""


def _read_condition(
    condition: str, label: str, answers: _Answers
) -> tuple[Expr, list[str], set[str]]:
    """Read ``Q.rN``, ``not``, ``and``, ``or`` and brackets into an expression.

    Returns:
        The expression, notes on rows matched under another code, and names the
        questionnaire does not have.

    Raises:
        _Unreadable: Anything else, or a row that cannot be matched without guessing.
    """
    tokens = [token for token in _TOKEN.findall(condition) if token.strip()]
    notes: list[str] = []
    unknown: set[str] = set()
    single = len([token for token in tokens if "." in token]) == 1
    position = 0

    def peek() -> str:
        return tokens[position] if position < len(tokens) else ""

    def take() -> str:
        nonlocal position
        token = peek()
        position += 1
        return token

    def primary() -> Expr:
        token = take()
        if token.lower() == "not":
            return BoolExpr(op="not", args=[primary()])
        if token == "(":
            inner = either()
            if take() != ")":
                raise _Unreadable("unbalanced brackets")
            return inner
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\.r(\d+)", token)
        if not match:
            raise _Unreadable(f"cannot read '{token}' in {condition}")
        ref = answers.find(match.group(1))
        if ref is None:
            unknown.add(match.group(1))
            return Comparison(op="eq", ref="_unknown", value=1)
        code, note = _row_code(ref, match.group(2), label if single else "", answers)
        if note:
            notes.append(note)
        return Comparison(op="eq", ref=ref, value=_as_code(code))

    def both() -> Expr:
        parts = [primary()]
        while peek().lower() == "and":
            take()
            parts.append(primary())
        return parts[0] if len(parts) == 1 else BoolExpr(op="and", args=parts)

    def either() -> Expr:
        parts = [both()]
        while peek().lower() == "or":
            take()
            parts.append(both())
        return parts[0] if len(parts) == 1 else BoolExpr(op="or", args=parts)

    expr = either()
    if position != len(tokens):
        raise _Unreadable(f"cannot read the end of {condition}")
    return expr, notes, unknown


def _row_code(ref: str, number: str, label: str, answers: _Answers) -> tuple[str, str]:
    """The plan's code for row ``rN`` of a question, checked against the define's label."""
    options = answers.options.get(ref, [])
    if not options:
        raise _Unreadable(f"{ref} has no answer list in the questionnaire")
    by_code = dict(options)
    if not label:
        if number in by_code:
            return number, ""
        raise _Unreadable(f"{ref} has no code {number}")
    if number in by_code and _same_words(by_code[number], label):
        return number, ""
    matches = [code for code, text in options if _same_words(text, label)]
    if len(matches) == 1:
        return matches[0], f"{ref}.r{number} '{label}' is code {matches[0]} in the questionnaire"
    if number in by_code:
        raise _Unreadable(
            f"{ref} code {number} is '{by_code[number]}' in the questionnaire, "
            f"but the quota file calls it '{label}'"
        )
    raise _Unreadable(f"{ref} has no answer like '{label}'")


def _same_words(one: str, other: str) -> bool:
    """Whether two answer texts say the same thing (case, punctuation and extras aside)."""
    left = _WORDS.findall(html.unescape(one).lower())
    right = _WORDS.findall(html.unescape(other).lower())
    if not left or not right:
        return False
    if left == right:
        return True
    small, large = sorted((set(left), set(right)), key=len)
    return len(small) >= 2 and len(small & large) / len(small) >= 0.75


def _describe(expr: Expr | None, answers: _Answers) -> str:
    """An expression in words ("S1 = 4 Prefer to self-describe")."""
    if expr is None:
        return "everyone"
    if isinstance(expr, Comparison):
        text = dict(answers.options.get(expr.ref, [])).get(str(expr.value), "")
        return f"{expr.ref} = {expr.value}" + (f" {text}" if text else "")
    inner = [_describe(arg, answers) for arg in expr.args]
    if expr.op == "not":
        return f"not ({inner[0]})"
    return f" {expr.op} ".join(inner)


def _refs(expr: Expr | None) -> set[str]:
    if expr is None:
        return set()
    if isinstance(expr, Comparison):
        return {expr.ref}
    return {ref for arg in expr.args for ref in _refs(arg)}


def _bot_table(table: QuotaFileTable, defines: dict[str, QuotaDefine]) -> bool:
    text = " ".join([table.title, table.sheet]).lower()
    return any(word in text for word in _BOT_WORDS)


def _total_table(table: QuotaFileTable, everyone: set[str]) -> bool:
    return (
        len(table.rows) == 1
        and not table.columns
        and set(table.rows[0].markers) <= everyone
        and _whole(table.rows[0].limits[0] if table.rows[0].limits else "") is not None
    )


def _unique_id(title: str, used: set[str]) -> str:
    base = _MARKER_ID.sub("_", title).strip("_") or "Quota"
    candidate = base
    number = 2
    while candidate in used:
        candidate = f"{base}_{number}"
        number += 1
    used.add(candidate)
    return candidate


def _as_code(code: str) -> int | str:
    return int(code) if code.isdigit() else code


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _whole(text: str) -> int | None:
    value = _number(text)
    return int(value) if value is not None and value == int(value) else None


def _cell(value: object) -> str | int | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, (int, str)):
        return value
    return str(value)


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()
