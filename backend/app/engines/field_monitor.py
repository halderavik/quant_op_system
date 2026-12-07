"""Field monitor: how fieldwork is going, worked out from the respondent rows Decipher returns.

Everything here is computed in code from the data pull, so the numbers are exact.
Inputs are the JSON rows of ``GET surveys/{survey}/data`` with ``cond=everything``
(completes, terminates, overquotas and partials), the survey's question order, the
quota definition from ``GET surveys/{survey}/quota``, and the targets the study was
costed on.

Decipher's ``status`` field: 1 terminated, 2 overquota, 3 qualified (complete),
4 partial. The ``markers`` field is a comma-separated list such as
``qualified,/Gender/Male``; it is used when the status is missing.
"""

from __future__ import annotations

import re
import statistics
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

QUESTION_TAGS = {"radio", "checkbox", "number", "float", "text", "textarea", "select"}
STATUS = {1: "terminated", 2: "overquota", 3: "complete", 4: "partial"}
# Checks need a few completes before a share or a median means anything.
MIN_FOR_CHECKS = 20
# Decipher's marker on a partial respondent: the question they were on when they left.
LAST_MARKER = "_v2_last_"


class QuotaCell(BaseModel):
    """A cell the person defined: completes whose answer at ``variable`` is one of ``codes``."""

    name: str
    variable: str
    codes: list[str] = Field(default_factory=list)
    target: int | None = Field(default=None, ge=0)


class Targets(BaseModel):
    """What the study was costed on. Missing values are not checked."""

    completes: int | None = Field(default=None, ge=1)
    incidence: float | None = Field(default=None, gt=0, le=1)
    loi_minutes: float | None = Field(default=None, gt=0)
    source: str = ""


def question_order(xml: str) -> list[str]:
    """Labels of the questions respondents see, in survey order.

    Computed variables (``where="execute"``) and switched-off questions are left
    out, because nobody can stop at them.

    Args:
        xml: Survey XML.

    Returns:
        Question labels in order. Empty when the XML cannot be read.
    """
    try:
        root = _parse(xml)
    except ET.ParseError:
        return []
    labels: list[str] = []
    for node in root.iter():
        # Reason: a looped question is labelled Q6_[loopvar: label]; its data fields are Q6_1, Q6_2...
        label = re.sub(r"_?\[loopvar:\s*\w+\]", "", node.get("label") or "")
        if node.tag not in QUESTION_TAGS or not label or label in labels:
            continue
        where = node.get("where") or ""
        if "execute" in where and "survey" not in where.replace("execute,survey,report", ""):
            continue
        if (node.get("cond") or "").strip() == "0":
            continue
        labels.append(label)
    return labels


def summarize(
    rows: list[dict[str, Any]],
    order: list[str],
    quota: dict[str, Any] | None = None,
    cells: list[QuotaCell] | None = None,
    targets: Targets | None = None,
    cell_targets: dict[str, int] | None = None,
    check_at: int = 50,
) -> dict[str, Any]:
    """Everything the field monitor shows, from one data pull.

    Args:
        rows: Respondent rows from the data API.
        order: Question labels in survey order (see ``question_order``).
        quota: Decipher's quota definition, when the survey has quotas.
        cells: Quota cells the person defined on answers.
        targets: Costed completes, incidence and interview length.
        cell_targets: Targets the person set for Decipher quota cells, by marker.
        check_at: Completes after which the first-completes check runs.

    Returns:
        Counts, incidence, length, drop-off, quota fill, completes by day, and checks.
    """
    targets = targets or Targets()
    groups: dict[str, list[dict[str, Any]]] = {name: [] for name in STATUS.values()}
    for row in rows:
        groups[respondent_status(row)].append(row)
    completes = groups["complete"]
    counts = {name: len(found) for name, found in groups.items()}
    counts["starts"] = len(rows)

    incidence = _incidence(counts)
    lengths = [minutes for minutes in (_minutes(row) for row in completes) if minutes is not None]
    loi = statistics.median(lengths) if lengths else None
    dropoff = _dropoff(groups["partial"], order)
    quotas = _quotas(completes, quota or {}, cells or [], cell_targets or {})
    by_day = _by_day(completes)
    fields = _fields_by_question([*completes, *groups["partial"]], order)
    summary = {
        "counts": counts,
        "incidence": incidence,
        "loi_minutes": round(loi, 1) if loi is not None else None,
        "loi_quartiles": _quartiles(lengths),
        "dropoff_rate": round(counts["partial"] / counts["starts"], 3) if counts["starts"] else None,
        "dropoff": dropoff,
        "quotas": quotas,
        "by_day": by_day,
        "targets": targets.model_dump(),
        "progress": round(counts["complete"] / targets.completes, 3) if targets.completes else None,
        "check_at": check_at,
    }
    summary["checks"] = checks(summary, completes, fields)
    return summary


def respondent_status(row: dict[str, Any]) -> str:
    """complete, terminated, overquota or partial.

    Args:
        row: Respondent row.

    Returns:
        The respondent's status. A row with no readable status or marker is partial.
    """
    try:
        code = int(float(row.get("status")))
    except (TypeError, ValueError):
        code = 0
    if code in STATUS:
        return STATUS[code]
    markers = _markers(row)
    if "qualified" in markers:
        return "complete"
    if any(m.lower().startswith(("oq", "overquota")) for m in markers):
        return "overquota"
    if any(m.lower().startswith("term") for m in markers):
        return "terminated"
    return "partial"


def checks(
    summary: dict[str, Any],
    completes: list[dict[str, Any]],
    fields: dict[str, list[str]],
) -> list[dict[str, str]]:
    """Checks a researcher should see early in field, most serious first.

    Each check is ``{"id", "level", "title", "detail"}`` with level ``warning``,
    ``info`` or ``ok``.

    Args:
        summary: The summary built so far.
        completes: Completed respondents' rows.
        fields: Data fields of each question, by label.

    Returns:
        Checks, warnings first.
    """
    found: list[dict[str, str]] = []
    targets = summary["targets"]
    counts = summary["counts"]
    n = counts["complete"]
    enough = n >= MIN_FOR_CHECKS

    loi, costed = summary["loi_minutes"], targets.get("loi_minutes")
    if loi is not None and costed and enough:
        ratio = loi / costed
        if ratio > 1.2:
            found.append(_check("loi_long", "warning", f"Interviews take {loi:g} minutes, {ratio - 1:.0%} over the {costed:g} costed",
                                "Longer interviews cost more per complete and raise drop-off. Look for long grids or sections that could be cut."))
        elif ratio < 0.6:
            found.append(_check("loi_short", "warning", f"Interviews take {loi:g} minutes, well under the {costed:g} costed",
                                "Check that no section is being skipped by mistake, and look at speeders under Live quality."))
        else:
            found.append(_check("loi_ok", "ok", f"Interview length {loi:g} minutes against {costed:g} costed", ""))

    incidence, costed_ir = summary["incidence"], targets.get("incidence")
    screened = counts["complete"] + counts["overquota"] + counts["terminated"]
    if incidence is not None and costed_ir and screened >= MIN_FOR_CHECKS:
        if incidence < costed_ir * 0.8:
            found.append(_check("ir_low", "warning", f"Incidence is {incidence:.0%}, against {costed_ir:.0%} costed",
                                "Each complete needs more starts than planned, so sample cost and time in field will rise. "
                                "Check the screener terminates, then talk to the sample provider."))
        elif incidence > min(1.0, costed_ir * 1.3) and incidence > costed_ir:
            found.append(_check("ir_high", "info", f"Incidence is {incidence:.0%}, above the {costed_ir:.0%} costed",
                                "Good for cost, but check that every screener terminate is firing."))
        else:
            found.append(_check("ir_ok", "ok", f"Incidence {incidence:.0%} against {costed_ir:.0%} costed", ""))

    rate = summary["dropoff_rate"]
    if rate is not None and counts["starts"] >= MIN_FOR_CHECKS and rate > 0.2:
        found.append(_check("dropoff_high", "warning", f"{rate:.0%} of starts stop before the end",
                            "See where they stop below."))
    partials = counts["partial"]
    for point in summary["dropoff"][:3]:
        if point["count"] >= 5 and partials and point["count"] / partials >= 0.25 and point["question"]:
            found.append(_check(f"dropoff_{point['question']}", "warning",
                                f"{point['count']} respondents stopped at {point['question']}",
                                "That's a large share of everyone who left. Check the question in Decipher's test mode: "
                                "a long grid, a broken check, or a page that won't submit are the usual causes."))

    if enough:
        for label, names in fields.items():
            answered = [row for row in completes if any(_answered(row.get(f)) for f in names)]
            if not answered:
                found.append(_check(f"empty_{label}", "warning", f"No completed respondent answered {label}",
                                    "If everyone should see some of this question, its condition may be wrong."))
            elif len(names) == 1 and len(answered) >= MIN_FOR_CHECKS:
                values = {_code(row.get(names[0])) for row in answered}
                if len(values) == 1 and next(iter(values)).lstrip("-").isdigit():
                    found.append(_check(f"same_{label}", "info", f"Every respondent gave the same answer at {label}",
                                        "Check for an autopunch, a default value, or a list that shows only one answer."))

    for cell in summary["quotas"]:
        target = cell.get("target")
        if target and cell["filled"] > target:
            found.append(_check(f"quota_over_{cell['name']}", "warning", f"Quota cell {cell['name']} is over target",
                                f"{cell['filled']} completes against a target of {target}. Close the cell in Decipher if it isn't closing itself."))
        elif target and enough and cell["filled"] == 0:
            found.append(_check(f"quota_empty_{cell['name']}", "info", f"No completes yet in {cell['name']}",
                                "Hard-to-reach cells may need targeted sample."))

    if n < summary["check_at"]:
        found.append(_check("early", "info", f"{n} of {summary['check_at']} completes for the first-completes check",
                            "The full check runs automatically when the survey reaches that many completes."))
    order = {"warning": 0, "info": 1, "ok": 2}
    return sorted(found, key=lambda item: order[item["level"]])


def _check(check_id: str, level: str, title: str, detail: str) -> dict[str, str]:
    return {"id": check_id, "level": level, "title": title, "detail": detail}


def _incidence(counts: dict[str, int]) -> float | None:
    """Qualified share of screened respondents. Overquotas qualified, so they count as incidence."""
    qualified = counts["complete"] + counts["overquota"]
    screened = qualified + counts["terminated"]
    return round(qualified / screened, 3) if screened else None


def _minutes(row: dict[str, Any]) -> float | None:
    """Interview length in minutes, from ``qtime`` in seconds."""
    try:
        seconds = float(row.get("qtime"))
    except (TypeError, ValueError):
        return None
    return seconds / 60 if seconds > 0 else None


def _quartiles(values: list[float]) -> list[float] | None:
    if len(values) < 4:
        return None
    q1, q2, q3 = statistics.quantiles(values, n=4)
    return [round(q1, 1), round(q2, 1), round(q3, 1)]


def _markers(row: dict[str, Any]) -> list[str]:
    raw = row.get("markers") or ""
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    return [item.strip() for item in str(raw).split(",") if item.strip()]


def _answered(value: Any) -> bool:
    """A field holds an answer. Empty strings and nulls are unanswered; 0 is an answer."""
    if value is None:
        return False
    return str(value).strip() != ""


def _fields_by_question(rows: list[dict[str, Any]], order: list[str]) -> dict[str, list[str]]:
    """Each question's data fields: Q1, Q1r1, Q1r1c2, Q1r9oe and looped copies such as Q4_1.

    Args:
        rows: Rows whose keys are data fields.
        order: Question labels.

    Returns:
        Fields by question label, in survey order. Questions with no field are left out.
    """
    names: list[str] = []
    for row in rows[:50]:
        for key in row:
            if key not in names:
                names.append(key)
    by_length = sorted(order, key=len, reverse=True)
    found: dict[str, list[str]] = {label: [] for label in order}
    for name in names:
        for label in by_length:
            if name == label or (name.startswith(label) and name[len(label)] in "rc_"):
                rest = name[len(label):]
                if name == label or re.fullmatch(r"(_\w+?)?(r\w+?)?(c\w+?)?(oe)?", rest):
                    found[label].append(name)
                    break
    return {label: found[label] for label in order if found[label]}


def _dropoff(partials: list[dict[str, Any]], order: list[str]) -> list[dict[str, Any]]:
    """Where partial respondents stopped.

    Decipher marks each partial with ``_v2_last_<label>``, the question they were on
    when they left; that is used when present. Otherwise it is the question after the
    last one they answered.

    Args:
        partials: Partial respondents' rows.
        order: Question labels in survey order.

    Returns:
        Stopping points, most common first: question (None before the first one),
        how many stopped there, and their share of all partials.
    """
    if not partials:
        return []
    fields = _fields_by_question(partials, order)
    labels = [label for label in order if label in fields]
    stops: Counter[str | None] = Counter()
    for row in partials:
        marked = next((m[len(LAST_MARKER):] for m in _markers(row) if m.startswith(LAST_MARKER)), None)
        if marked:
            stops[marked] += 1
            continue
        last = -1
        for index, label in enumerate(labels):
            if any(_answered(row.get(name)) for name in fields[label]):
                last = index
        stops[labels[last + 1] if last + 1 < len(labels) else None] += 1
    total = len(partials)
    return [
        {"question": question, "count": count, "share": round(count / total, 3)}
        for question, count in stops.most_common()
    ]


def _quotas(
    completes: list[dict[str, Any]],
    quota: dict[str, Any],
    cells: list[QuotaCell],
    cell_targets: dict[str, int],
) -> list[dict[str, Any]]:
    """Fill of every quota cell, from Decipher's quotas and from the person's own cells.

    Decipher cells are counted from each complete's markers (``/Sheet/Cell``). The
    limit is read from the quota definition when it carries one; a target the
    person set wins.

    Args:
        completes: Completed respondents' rows.
        quota: Decipher's quota definition.
        cells: Cells defined on answers.
        cell_targets: Targets for Decipher cells, by marker.

    Returns:
        One row per cell: name, source, filled, target and share of target.
    """
    found: list[dict[str, Any]] = []
    markers = quota.get("markers") if isinstance(quota.get("markers"), dict) else {}
    limits = _limits(quota)
    seen = Counter(m for row in completes for m in set(_markers(row)))
    stopped = quota.get("stopped") if isinstance(quota.get("stopped"), dict) else {}
    for marker in markers:
        if not str(marker).startswith("/"):
            continue
        target = cell_targets.get(marker, limits.get(marker))
        found.append(_cell_row(marker, "decipher", seen.get(marker, 0), target, marker in stopped))
    for cell in cells:
        codes = {_code(code) for code in cell.codes}
        filled = sum(1 for row in completes if _code(row.get(cell.variable)) in codes)
        found.append(_cell_row(cell.name, "answers", filled, cell.target, False, cell.variable))
    return found


def _cell_row(
    name: str, source: str, filled: int, target: int | None, closed: bool, variable: str = ""
) -> dict[str, Any]:
    return {
        "name": name,
        "source": source,
        "variable": variable,
        "filled": filled,
        "target": target,
        "share": round(filled / target, 3) if target else None,
        "closed": closed,
    }


def _limits(quota: dict[str, Any]) -> dict[str, int]:
    """Cell limits wherever the quota definition carries them.

    The documented response lists markers without limits, so this looks for a
    numeric ``limit`` next to a marker name anywhere in it, and never guesses one.
    """
    limits: dict[str, int] = {}

    def visit(node: Any, key: str | None = None) -> None:
        if isinstance(node, dict):
            name = node.get("marker") or node.get("cell") or key
            for field in ("limit", "quota", "target"):
                value = node.get(field)
                if isinstance(name, str) and name.startswith("/") and _int(value) is not None:
                    limits[name] = _int(value)
                    break
            for child_key, child in node.items():
                visit(child, child_key if isinstance(child_key, str) else None)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(quota)
    return limits


def _int(value: Any) -> int | None:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _code(value: Any) -> str:
    """Compare codes as text: 1, 1.0 and "1" are the same answer."""
    if value is None:
        return ""
    text = str(value).strip()
    return text[:-2] if text.endswith(".0") else text


def _by_day(completes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Completes per day, from Decipher's ``date`` field (MM/DD/YYYY HH:MM)."""
    days: Counter[str] = Counter()
    for row in completes:
        day = _day(row.get("date"))
        if day:
            days[day] += 1
    return [{"day": day, "completes": days[day]} for day in sorted(days)]


def _day(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    match = re.match(r"(\d{4}-\d{2}-\d{2})", text)  # ISO dates, from meta=date or other exports
    return match.group(1) if match else None


def _parse(xml: str) -> ET.Element:
    """Parse survey XML, removing undeclared prefixes and builder-only markup."""
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", xml.strip())
    text = re.sub(r"\s+xmlns(:\w+)?=\"[^\"]*\"", "", text)
    text = re.sub(r"(\s)[a-zA-Z]+:([A-Za-z][\w.-]*\s*=)", r"\1\2", text)
    text = re.sub(r"<(/?)(?:ss|html|builder):", r"<\1", text)
    from app.engines.decipher_res import resolve_resources

    return resolve_resources(ET.fromstring(text))
