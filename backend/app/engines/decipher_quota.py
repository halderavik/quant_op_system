"""Program a questionnaire's quotas for Decipher: quota.xls, and where the survey checks it.

Decipher keeps quotas in an Excel 97 workbook, ``quota.xls``, next to survey.xml:

* a ``defines`` sheet names every marker, with the condition a respondent needs
  in column B (a Decipher condition such as ``Q1.r1``, or ``plus`` for everyone)
  and the name shown in reports in column C;
* every other sheet holds quota tables. A table starts with ``# = TITLE`` (or
  ``# 1000 = TITLE`` when its limits are percentages of 1000), lists one cell per
  row with its limit (``inf`` for no limit), and ends at a blank row. A nested
  cell lists one marker per column under ``#`` headers, as in
  ``# = Gender x Age | #`` followed by ``Male | Age_1 | 150``.

The survey calls a sheet with ``<quota label=".." sheet=".."/>``. A respondent
who fits no cell of a called table is screened out, and one whose cell is full
leaves as over quota. So each table is called once all the answers it uses are
known, and not before the end of the screener when screen-outs wait until then.
"""

import io
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from math import prod

from app.engines.decipher_expr import safe_label, translate
from app.engines.decipher_markup import SurveyBuild
from app.schemas.decipher import QuotaCall, QuotaSheet
from app.schemas.expression import Comparison, Expr
from app.schemas.questionnaire import Questionnaire, QuotaCell, QuotaMarker, QuotaPlan, QuotaTable

DEFINES = "defines"
TOTAL_TABLE = "Total"
_MARKER_CHARS = re.compile(r"[^A-Za-z0-9_-]+")
_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]+")
_TITLE_CHARS = re.compile(r"[#=,]+")
_SHEET_LENGTH = 31


@dataclass
class QuotaBuild:
    """The quota workbook and the places the survey calls its sheets."""

    sheets: list[QuotaSheet] = field(default_factory=list)
    calls: list[QuotaCall] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def build_quotas(
    document: Questionnaire, build: SurveyBuild, loop_owner: dict[str, str]
) -> QuotaBuild:
    """Lay out quota.xls and decide where each quota sheet is called.

    A table that cannot be programmed (an unknown marker, a condition naming an
    unknown answer, percentages with no total) is left out with a warning, so the
    rest of the survey still programs.

    Args:
        document: Questionnaire with a quota plan.
        build: Survey build state: labels, rows, and question order.
        loop_owner: Question id inside a loop to the question that starts the loop.

    Returns:
        Sheets (``defines`` first), quota calls, and warnings.
    """
    plan = document.quotas
    if plan is None or not (plan.tables or plan.total):
        return QuotaBuild()
    result = QuotaBuild()
    markers = {marker.id: marker for marker in plan.markers}
    used_names: set[str] = set()
    total_name = _marker_name("qual", used_names) if plan.total else ""
    names = {marker.id: _marker_name(marker.id, used_names) for marker in plan.markers}
    conditions, broken = _conditions(plan.markers, build)
    placed: dict[str | None, list[QuotaTable]] = {}
    counted: dict[str | None, dict[str, list[QuotaTable]]] = {}
    for table in plan.tables:
        problem = _table_problem(table, markers, broken, plan)
        if problem:
            result.warnings.append(f"Quota {table.title or table.id} is not programmed: {problem}")
            continue
        uncovered = [] if _only_counts(table) else _uncovered(table, markers, build)
        for message in [*_table_warnings(table, plan), *uncovered]:
            result.warnings.append(f"Quota {table.title or table.id}: {message}")
        anchor = _anchor(table, markers, document, build, loop_owner)
        fits = _fits(table, conditions, markers, build) if _only_counts(table) else None
        if fits:
            counted.setdefault(anchor, {}).setdefault(fits, []).append(table)
            continue
        placed.setdefault(anchor, []).append(table)
    if plan.total and not placed and not counted:
        placed[_screener_end(document, build)] = []
    if not placed and not counted:
        return result
    if plan.total and not placed:
        placed[max(counted, key=lambda anchor: build.order.get(anchor or "", -1))] = []
    # Reason: the overall count goes with the last check, so everyone counted has
    # already been through every other quota.
    last_anchor = max([*placed, *counted], key=lambda anchor: build.order.get(anchor or "", -1))
    if plan.total:
        placed.setdefault(last_anchor, [])
    used_markers = {
        name
        for tables in [*placed.values(), *(t for by in counted.values() for t in by.values())]
        for t in tables
        for c in t.cells
        for name in c.markers
    }
    defines: list[list[str | int | None]] = []
    if plan.total:
        defines.append([total_name, "plus", "Qualified"])
    for marker in plan.markers:
        if marker.id in used_markers:
            label = marker.label.strip()
            defines.append(
                [
                    names[marker.id],
                    conditions[marker.id],
                    label if label and label != names[marker.id] else None,
                ]
            )
    result.sheets.append(QuotaSheet(name=DEFINES, rows=defines))
    sheet_names: set[str] = {DEFINES}
    sheets = [(anchor, None, tables) for anchor, tables in placed.items()]
    sheets += [(anchor, fits, t) for anchor, by in counted.items() for fits, t in by.items()]
    # Reason: the overall count goes after the sheets that only count, on the same page.
    sheets.sort(key=lambda item: (build.order.get(item[0] or "", -1), item[1] is None))
    for anchor, fits, tables in sheets:
        rows: list[list[str | int | None]] = []
        titles: list[str] = []
        for table in tables:
            if rows:
                rows.append([])
            rows.extend(_table_rows(table, names, plan))
            titles.append(table.id)
        if plan.total and anchor == last_anchor and fits is None:
            if rows:
                rows.append([])
            rows.extend([[f"# = {TOTAL_TABLE}"], [total_name, plan.total]])
            titles.append(TOTAL_TABLE)
        title = tables[0].id if fits else _sheet_title(tables, anchor, document)
        sheet = _sheet_name(title, sheet_names)
        result.sheets.append(QuotaSheet(name=sheet, rows=rows))
        result.calls.append(
            QuotaCall(
                sheet=sheet,
                label=safe_label(f"quota_{sheet}", build.used),
                after=anchor,
                tables=titles,
                cond=fits,
            )
        )
    return result


def quota_workbook(sheets: list[QuotaSheet]) -> bytes:
    """Write the sheets as an Excel 97 workbook, the format Decipher reads quota.xls in.

    Args:
        sheets: Sheets in order, cell by cell.

    Returns:
        Workbook bytes.
    """
    import xlwt

    book = xlwt.Workbook(encoding="utf-8")
    for sheet in sheets:
        page = book.add_sheet(sheet.name)
        for row_index, row in enumerate(sheet.rows):
            for col_index, value in enumerate(row):
                if value is None or value == "":
                    continue
                page.write(row_index, col_index, value)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def expr_refs(expr: Expr | None) -> set[str]:
    """Question and variable ids an expression reads."""
    if expr is None:
        return set()
    if isinstance(expr, Comparison):
        return {expr.ref} | ({expr.value_ref} if expr.value_ref else set())
    return set().union(*(expr_refs(arg) for arg in expr.args)) if expr.args else set()


def table_problem(table: QuotaTable, plan: QuotaPlan, known: set[str]) -> str | None:
    """Why a planned table cannot be programmed, before any XML exists.

    Args:
        table: Quota table.
        plan: The whole plan, for its markers and total.
        known: Question and derived variable ids a condition may use.

    Returns:
        The problem in one sentence, or None.
    """
    markers = {marker.id: marker for marker in plan.markers}
    broken = {
        marker.id: f"marker {marker.id} uses {', '.join(sorted(expr_refs(marker.when) - known))}, which is not a question or variable"
        for marker in plan.markers
        if expr_refs(marker.when) - known
    }
    return _table_problem(table, markers, broken, plan)


def _conditions(
    markers: list[QuotaMarker], build: SurveyBuild
) -> tuple[dict[str, str], dict[str, str]]:
    """Decipher condition of every marker, and the markers whose condition cannot be written."""
    conditions: dict[str, str] = {}
    broken: dict[str, str] = {}
    for marker in markers:
        if marker.when is None:
            conditions[marker.id] = "plus"
            continue
        issues: list[str] = []
        condition = translate(
            marker.when, build.questions, build.labels, build.rows, build.cols, issues
        )
        if issues:
            broken[marker.id] = f"marker {marker.id}: {issues[0]}"
        conditions[marker.id] = condition
    return conditions, broken


def _table_problem(
    table: QuotaTable,
    markers: dict[str, QuotaMarker],
    broken: dict[str, str],
    plan: QuotaPlan,
) -> str | None:
    """The first reason a table cannot be programmed, or None."""
    if not table.cells:
        return "it has no cells."
    depth = len(table.cells[0].markers)
    if depth == 0:
        return "a cell names no marker."
    for cell in table.cells:
        if len(cell.markers) != depth:
            return "its cells do not all nest the same number of markers."
        if len(set(cell.markers)) != len(cell.markers):
            return "a cell names the same marker twice."
        for name in cell.markers:
            if name not in markers:
                return f"marker {name} is not defined."
            if name in broken:
                return broken[name] + "."
        if cell.limit is not None and cell.limit < 0:
            return "a limit is below zero."
    combos = [tuple(cell.markers) for cell in table.cells]
    if len(set(combos)) != len(combos):
        return "two cells name the same markers."
    percents = [cell.percent is not None for cell in table.cells]
    if any(percents) and not all(percents):
        return "some cells are percentages and some are counts."
    if all(percents) and not (table.total or plan.total):
        return "its limits are percentages, but there is no total to take them of."
    return None


def _table_warnings(table: QuotaTable, plan: QuotaPlan) -> list[str]:
    """Limits that do not add up to the total (allowed, but usually a typo)."""
    found: list[str] = []
    if all(cell.percent is not None for cell in table.cells):
        share = sum(cell.percent or 0 for cell in table.cells)
        if abs(share - 100) > 0.5:
            found.append(f"the cells add to {share:g}%, not 100%.")
        return found
    if plan.total and all(cell.limit is not None for cell in table.cells):
        counted = sum(cell.limit or 0 for cell in table.cells)
        if counted < plan.total:
            found.append(
                f"the cells allow {counted} completes, fewer than the {plan.total} wanted overall."
            )
    return found


def _only_counts(table: QuotaTable) -> bool:
    """A table with no limit on any cell counts completes; it must not turn anyone away."""
    return all(cell.limit is None and cell.percent is None for cell in table.cells)


def _fits(
    table: QuotaTable,
    conditions: dict[str, str],
    markers: dict[str, QuotaMarker],
    build: SurveyBuild,
) -> str | None:
    """Who fits some cell of a table, as a condition for its ``<quota>``; None for everyone.

    Decipher screens out a respondent who fits no cell of a table it checks. A client's
    quota file has tables that only count some respondents ("If You Care parchment
    buyers", one cell, no limit); checked for all, they would end the interview of
    everyone else (P#16126, where 9 in 10 completes were not such buyers).
    """
    if len(table.cells[0].markers) == 1 and _covers_all(table, markers, build):
        return None
    levels = [list(dict.fromkeys(names)) for names in zip(*(c.markers for c in table.cells), strict=True)]
    crossed = len({tuple(cell.markers) for cell in table.cells}) == prod(map(len, levels))
    if any(conditions[name] == "plus" for cell in table.cells for name in cell.markers):
        if len(levels) == 1:
            return None
    if crossed:
        parts = [
            " or ".join(f"({conditions[name]})" for name in names)
            for names in levels
            if not any(conditions[name] == "plus" for name in names)
        ]
        return " and ".join(f"({part})" for part in parts) or None
    return " or ".join(
        "(" + " and ".join(f"({conditions[n]})" for n in cell.markers if conditions[n] != "plus") + ")"
        for cell in table.cells
    )


def _covers_all(
    table: QuotaTable, markers: dict[str, QuotaMarker], build: SurveyBuild
) -> bool:
    """Whether the cells are every answer to one single-choice question everyone gets."""
    whens = [markers[cell.markers[0]].when for cell in table.cells]
    if not all(isinstance(w, Comparison) and w.op in {"eq", "in"} and w.row is None for w in whens):
        return False
    refs = {w.ref for w in whens}
    question = build.questions.get(next(iter(refs))) if len(refs) == 1 else None
    return bool(
        question is not None
        and question.type in {"single_select", "screener"}
        and question.id in build.order
        and question.display_if is None
        and not _uncovered(table, markers, build)
    )


def _uncovered(table: QuotaTable, markers: dict[str, QuotaMarker], build: SurveyBuild) -> list[str]:
    """Answers of a one-question quota that fit no cell, so Decipher would screen them out.

    Only a simple table is checked: one marker per cell, each an answer (or answers)
    to the same single-choice question. Answers that screen out already are fine.
    """
    if any(len(cell.markers) != 1 for cell in table.cells):
        return []
    source: str | None = None
    covered: set[str] = set()
    for cell in table.cells:
        when = markers[cell.markers[0]].when
        if when is None:
            return []
        if not (isinstance(when, Comparison) and when.op in {"eq", "in"} and when.row is None):
            return []
        if source not in (None, when.ref):
            return []
        source = when.ref
        values = when.value if isinstance(when.value, list) else [when.value]
        covered |= {str(value) for value in values}
    question = build.questions.get(source or "")
    if question is None or question.type not in {"single_select", "screener"}:
        return []
    left = [
        option
        for option in question.options
        if str(option.code) not in covered and not option.terminate
    ]
    if not left:
        return []
    answers = ", ".join(f"{option.label} ({option.code})" for option in left[:5])
    return [f"respondents who answer {answers} at {source} fit no cell and would be screened out."]


def _table_rows(
    table: QuotaTable, names: dict[str, str], plan: QuotaPlan
) -> list[list[str | int | None]]:
    """Rows of one quota table in Decipher's sheet layout."""
    depth = len(table.cells[0].markers)
    title = _TITLE_CHARS.sub(" ", table.title or table.id).strip() or table.id
    percent = table.cells[0].percent is not None
    head = f"# {table.total or plan.total} = {title}" if percent else f"# = {title}"
    rows: list[list[str | int | None]] = [[head, *(["#"] * (depth - 1))]]
    previous: list[str] = []
    for cell in _grouped(table.cells):
        row: list[str | int | None] = []
        for index, name in enumerate(cell.markers):
            # Reason: Decipher's nested layout writes a parent marker once, on the
            # first row of its group, and leaves it blank below.
            repeated = index < depth - 1 and previous[: index + 1] == cell.markers[: index + 1]
            row.append(None if repeated else names[name])
        row.append(_limit(cell))
        rows.append(row)
        previous = cell.markers
    return rows


def _grouped(cells: list[QuotaCell]) -> list[QuotaCell]:
    """Cells ordered so each parent marker's cells are together, in the order first given."""
    first_seen: list[dict[str, int]] = []
    for cell in cells:
        for index, name in enumerate(cell.markers):
            while len(first_seen) <= index:
                first_seen.append({})
            first_seen[index].setdefault(name, len(first_seen[index]))
    return sorted(
        cells,
        key=lambda cell: tuple(first_seen[i][name] for i, name in enumerate(cell.markers)),
    )


def _limit(cell: QuotaCell) -> str | int:
    """A cell's limit as Decipher writes it: a count, a percentage, or inf."""
    if cell.percent is not None:
        return f"{cell.percent:g}%"
    if cell.limit is None:
        return "inf"
    return int(cell.limit)


def _anchor(
    table: QuotaTable,
    markers: dict[str, QuotaMarker],
    document: Questionnaire,
    build: SurveyBuild,
    loop_owner: dict[str, str],
) -> str | None:
    """The question after which the table's answers are all known."""
    after_of = {variable.id: variable.after for variable in document.derived_variables}
    last: str | None = None
    for cell in table.cells:
        for name in cell.markers:
            for ref in expr_refs(markers[name].when):
                question = _question_of(ref, build.order, after_of)
                if question is None:
                    continue
                question = loop_owner.get(question, question)
                if last is None or build.order[question] > build.order[last]:
                    last = question
    screener = _screener_end(document, build)
    if screener is not None and (last is None or build.order[last] <= build.order[screener]):
        return screener
    return last


def _question_of(ref: str, order: dict[str, int], after_of: dict[str, str | None]) -> str | None:
    """The question a reference is known after; a derived variable is known after its ``after``."""
    seen: set[str] = set()
    current: str | None = ref
    while current is not None and current not in order and current not in seen:
        seen.add(current)
        current = after_of.get(current)
    return current if current in order else None


def _screener_end(document: Questionnaire, build: SurveyBuild) -> str | None:
    """The question whose end closes the screener, when screen-outs wait until then."""
    after = document.terminate_after
    return after if after in build.order else None


def _marker_name(raw: str, used: set[str]) -> str:
    """A unique marker name Decipher accepts: letters, digits, _ and -."""
    cleaned = _MARKER_CHARS.sub("_", raw).strip("_") or "cell"
    candidate = cleaned
    number = 2
    while candidate.lower() in {name.lower() for name in used} or candidate.lower() == "plus":
        candidate = f"{cleaned}_{number}"
        number += 1
    used.add(candidate)
    return candidate


def _sheet_title(tables: list[QuotaTable], anchor: str | None, document: Questionnaire) -> str:
    """A readable sheet name: the table's id, or where the sheet is checked."""
    if len(tables) == 1:
        return tables[0].id
    if not tables:
        return TOTAL_TABLE
    if anchor is None:
        return "Start"
    if anchor == document.terminate_after:
        return "Screener"
    return f"After_{anchor}"


def _sheet_name(raw: str, used: set[str]) -> str:
    """A unique Excel sheet name of at most 31 characters."""
    cleaned = _SHEET_CHARS.sub("_", raw).strip().strip("'") or "Quota"
    cleaned = cleaned[:_SHEET_LENGTH]
    candidate = cleaned
    number = 2
    while candidate.lower() in {name.lower() for name in used}:
        suffix = f"_{number}"
        candidate = cleaned[: _SHEET_LENGTH - len(suffix)] + suffix
        number += 1
    used.add(candidate)
    return candidate


def sheet_limits(sheets: list[QuotaSheet]) -> dict[str, str]:
    """Every limit as Decipher's quota editor takes it, read from quota.xls.

    Cells are keyed by marker path ("/Screener/Male/Young") with a whole number,
    ``inf``, or a percentage. A percentage table also gets its total, keyed by sheet
    and table index ("Screener/0"), since Decipher checks its percentages add to 100.

    Args:
        sheets: The quota workbook's sheets, ``defines`` included.

    Returns:
        Limits by key, as strings.
    """
    limits: dict[str, str] = {}
    for sheet in sheets:
        if sheet.name == DEFINES:
            continue
        depth = 0
        index = -1
        previous: list[str] = []
        for row in sheet.rows:
            if not row:
                depth = 0
                continue
            first = str(row[0] or "")
            if first.startswith("#"):
                index += 1
                head = first[1:].split("=", 1)[0].strip()
                if head.isdigit():
                    limits[f"{sheet.name}/{index}"] = head
                depth = 1 + sum(1 for cell in row[1:] if cell == "#")
                previous = []
                continue
            if depth == 0 or len(row) <= depth:
                continue
            names = [
                str(row[place]) if row[place] not in (None, "") else previous[place]
                for place in range(depth)
            ]
            previous = names
            limits["/" + "/".join([sheet.name, *names])] = str(row[depth]).strip()
    return limits


_CELL_LIMIT = re.compile(r"(?:inf|\d+(?:\.\d+)?%?)(?::\d+)?", re.I)
_MARKER_REF = re.compile(r"\b([A-Za-z_]\w*)((?:\.(?:r|c|ch)\w+)+)")
_ITEM_TAGS = {"row", "col", "choice", "noanswer"}
_PLAIN_TAGS = _ITEM_TAGS | {"looprow", "loopvar", "res", "group", "title", "comment", "exec"}


def quota_wiring_issues(xml: str, sheets: list[QuotaSheet]) -> list[str]:
    """Check that quota.xls and the survey's ``<quota>`` calls fit together.

    Decipher stops the survey with a fatal error when a ``<quota>`` names a sheet the
    workbook lacks or a marker condition names a row the question lacks ("Label r18 not
    found in question hSample"). A sheet no ``<quota>`` calls is never counted, and a
    call placed before a question its markers read counts nobody in that cell.

    Args:
        xml: Survey XML.
        sheets: quota.xls sheets, ``defines`` first.

    Returns:
        One message per problem; empty when the quotas are wired.
    """
    if not sheets or not xml:
        return []
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    order: dict[str, int] = {}
    items: dict[str, set[str]] = {}
    calls: dict[str, int] = {}
    for position, element in enumerate(root.iter()):
        label = element.get("label")
        if element.tag == "quota" and element.get("sheet"):
            calls.setdefault(element.get("sheet") or "", position)
        if label and element.tag not in _PLAIN_TAGS and element.tag != "quota":
            order.setdefault(label, position)
            items.setdefault(label, set()).update(
                child.get("label") or "" for child in element if child.tag in _ITEM_TAGS
            )
    defines: dict[str, str] = {}
    by_name = {sheet.name: sheet for sheet in sheets}
    for row in by_name["defines"].rows if "defines" in by_name else []:
        if row and row[0]:
            defines[str(row[0]).strip()] = str(row[1] if len(row) > 1 and row[1] is not None else "")
    problems: list[str] = []
    for name, condition in defines.items():
        for question, path in _MARKER_REF.findall(condition):
            if question not in items:
                looped = any(label.startswith(f"{question}_[loopvar") for label in items)
                if "markers" not in condition and not looped:
                    problems.append(f"Quota marker {name} reads {question}, which is not in the survey.")
                continue
            for part in path.split(".")[1:]:
                if part not in items[question]:
                    problems.append(f"Quota marker {name} reads {question}.{part}, but {question} has no {part}.")
    for sheet in sheets:
        if sheet.name == "defines":
            continue
        if sheet.name not in calls:
            problems.append(f"Quota sheet {sheet.name} is never checked: no <quota sheet=\"{sheet.name}\"> in the survey.")
        read: set[str] = set()
        for row in sheet.rows:
            for cell in row:
                text = "" if cell is None else str(cell).strip()
                if not text or text.startswith("#") or _CELL_LIMIT.fullmatch(text):
                    continue
                if text not in defines:
                    problems.append(f"Quota sheet {sheet.name} uses marker {text}, which defines does not define.")
                else:
                    read.update(question for question, _ in _MARKER_REF.findall(defines[text]))
        at = calls.get(sheet.name)
        for question in sorted(read):
            if at is not None and question in order and order[question] > at:
                problems.append(
                    f"<quota sheet=\"{sheet.name}\"> is checked before {question}, which its markers read."
                )
    for sheet_name in calls:
        if sheet_name not in by_name:
            problems.append(f"<quota sheet=\"{sheet_name}\"> has no sheet in quota.xls.")
    return problems
