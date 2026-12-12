"""The two documents that go with a programmed survey, built from the plan and the tests.

* **Client summary (PDF)**: the test link, the files, what was programmed question by
  question, the quotas, how it was tested, what is not done yet and points to confirm.
  It says what the survey does, not how the work was done, and carries no internal notes.
* **Accuracy report (Markdown)**: for the research team. Generated checks and their
  results, the coverage run, compiler warnings, how the quota file was matched, and the
  Decipher rules the survey relies on.

Nothing here is written by a model: every line comes from the questionnaire, the
compiled survey, the quota mapping or a test result.
"""

from __future__ import annotations

from typing import Any

from fpdf import FPDF

from app.engines.decipher_markup import spec_of
from app.engines.qexport import _expr_text
from app.engines.qpdf import _body, _document, _heading, _line
from app.schemas.decipher import DecipherProgram
from app.schemas.questionnaire import Question, Questionnaire

PLACEHOLDERS = ("_placeholder.svg",)

# Rules the compiled survey relies on, proven on Decipher test surveys; listed in the
# accuracy report so a reviewer knows what the XML assumes.
DECIPHER_RULES = [
    "Least-fill markers are read as '/Sheet/marker' in p.markers; hasMarker() does not see them.",
    "A <suspend/> follows each quota call so the markers can be read on the next page.",
    "Every least-fill quota call has a cond, because a table with no eligible cell screens "
    "the respondent out.",
    "Section order is set with goto elements to block labels; setting .order is ignored.",
    "Device comes from device.smartphone and device.tablet; everything else is desktop.",
    "A ranking drop-down's .val is the choice index (-1 when unranked, so a ranked row is "
    "one with .any); unranked items coded 0 go into a hidden LABEL_RANK number list.",
]


def client_summary_pdf(
    document: Questionnaire, program: DecipherProgram, tests: dict[str, Any] | None
) -> bytes:
    """The client-facing summary of the programmed survey.

    Args:
        document: Questionnaire with its plan, quotas, media and clarifications.
        program: The compiled or stored survey.
        tests: ``plan_tests.run_plan_tests`` output, or None when not run.

    Returns:
        PDF bytes.
    """
    pdf = _document()
    pdf.add_page()
    _heading(pdf, document.title, 18)
    _body(pdf, "Programming summary")
    _section(pdf, "Test link", [program.survey_url or "Not uploaded to a test survey yet."])
    _section(pdf, "Files", _files(program))
    _section(pdf, "What was programmed", _programmed(document, program))
    _section(pdf, "Randomisation and assignment", _assignments(document))
    _section(pdf, "Quotas", _quotas(document))
    _section(pdf, "Testing", _testing(tests))
    _section(pdf, "Not done yet", _not_done(document, program))
    _section(pdf, "Points to confirm", _to_confirm(document))
    return bytes(pdf.output())


def _section(pdf: FPDF, title: str, lines: list[str]) -> None:
    _heading(pdf, title, 14)
    for line in lines or ["None."]:
        _line(pdf, line, size=10, style="")


def _files(program: DecipherProgram) -> list[str]:
    lines = ["survey.xml: the survey."]
    if program.quota_sheets:
        lines.append("quota.xls: quota and least-fill tables.")
    media = [item for item in program.media_files if not item.filename.endswith(PLACEHOLDERS)]
    if media:
        lines.append(f"{len(media)} image or video file(s) in the survey's static folder.")
    if program.data_files:
        lines.append(
            f"{len(program.data_files)} data file(s): {', '.join(sorted(program.data_files))}."
        )
    if program.language_files:
        lines.append(f"Translations: {', '.join(sorted(program.language_files))}.")
    return lines


def _programmed(document: Questionnaire, program: DecipherProgram) -> list[str]:
    items = {item.question_id: item for item in program.items}
    media = {item.question_id for item in document.media}
    lines: list[str] = []
    for question in document.questions:
        item = items.get(question.id)
        status = "programmed" if item and item.status == "programmed" else "programmed in part"
        if item is None:
            status = "not in the survey"
        parts = [f"{question.id}: {_short(question.text)} ({_kind(question)}, {status})."]
        if question.display_if is not None:
            parts.append(f"Asked when {_expr_text(question.display_if)}.")
        if spec_of(question).loop is not None:
            parts.append("Repeated for each item of its loop.")
        if question.id in media:
            parts.append("Shows media.")
        lines.append(" ".join(parts))
    return lines


def _kind(question: Question) -> str:
    return {
        "single_select": "one answer",
        "screener": "one answer, screens",
        "multi_select": "several answers",
        "rating": "scale",
        "numeric": "number",
        "text": "open text",
        "matrix": "grid",
        "grid": "grid",
        "rank": "ranking",
        "allocation": "allocation",
        "display": "information screen",
        "terminate": "end screen",
    }.get(question.type, question.type)


def _short(text: str, limit: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _assignments(document: Questionnaire) -> list[str]:
    lines: list[str] = []
    for variable in document.derived_variables:
        method = variable.assign or ("device" if variable.device else None)
        if method is None:
            continue
        values = ", ".join(value.label for value in variable.values)
        how = {
            "least_fill": "least fill (the group with the fewest completes)",
            "random": "at random",
            "device": "from the respondent's device",
        }.get(method, method)
        pick = f", {variable.pick} per respondent" if variable.pick and variable.pick > 1 else ""
        lines.append(
            f"{variable.id}: {variable.label or variable.definition} — {how}{pick}: {values}."
        )
    for rotation in document.rotations:
        sections = " / ".join("+".join(group) for group in rotation.groups)
        how = f"in the order set by {rotation.order_by}" if rotation.order_by else "in random order"
        lines.append(f"Sections {sections} are shown {how}.")
    return lines


def _quotas(document: Questionnaire) -> list[str]:
    plan = document.quotas
    if plan is None or not plan.tables:
        return []
    lines = [f"{plan.total:,} completes overall." if plan.total else "No overall limit."]
    for table in plan.tables:
        cells = [
            f"{'/'.join(cell.markers)} {cell.limit if cell.limit is not None else 'counted'}"
            for cell in table.cells[:12]
        ]
        more = f" and {len(table.cells) - 12} more" if len(table.cells) > 12 else ""
        lines.append(f"{table.title or table.id}: {', '.join(cells)}{more}.")
    return lines


def _testing(tests: dict[str, Any] | None) -> list[str]:
    if not tests:
        return ["Not tested yet."]
    lines = [tests.get("summary", "")]
    coverage = tests.get("coverage") or {}
    for variable, tally in (coverage.get("assigned") or {}).items():
        seen = ", ".join(f"{label} {count}" for label, count in tally.items())
        lines.append(f"{variable} across test respondents: {seen}.")
    lines.append(tests.get("reminder", ""))
    return [line for line in lines if line]


def _not_done(document: Questionnaire, program: DecipherProgram) -> list[str]:
    lines = list(document.missing_inputs)
    asked = {question.id for question in document.questions}
    partial = dict.fromkeys(
        item.question_id
        for item in program.items
        if item.status == "partial" and item.question_id in asked
    )
    lines.extend(f"{question_id}: programmed in part." for question_id in partial)
    return lines


def _to_confirm(document: Questionnaire) -> list[str]:
    lines: list[str] = []
    quota_file = document.quota_file
    if quota_file is not None:
        lines.extend(quota_file.confirm)
        lines.extend(f"{item.marker}: {item.note}" for item in quota_file.mappings if item.note)
        lines.extend(f"Quota table not programmed: {item}" for item in quota_file.left_out)
    lines.extend(
        f"{item.topic}: {_short(item.item, 160)}"
        for item in document.clarifications
        if item.status in {"proposed", "failed"}
    )
    return lines


def accuracy_report(
    document: Questionnaire, program: DecipherProgram, tests: dict[str, Any] | None
) -> str:
    """The research team's report: checks, fixes, Decipher rules and test results.

    Args:
        document: Questionnaire.
        program: The compiled or stored survey.
        tests: ``plan_tests.run_plan_tests`` output, or None when not run.

    Returns:
        Markdown text.
    """
    out = [f"# Accuracy report: {document.title}", ""]
    out += ["## Summary", ""]
    out.append(f"- Survey status: {program.validation_status.replace('_', ' ')}.")
    asked = {question.id for question in document.questions}
    status: dict[str, str] = {}
    for item in program.items:
        if item.question_id in asked and status.get(item.question_id) != "partial":
            status[item.question_id] = item.status
    done = sum(1 for value in status.values() if value == "programmed")
    out.append(
        f"- Questions fully programmed: {done} of {len(asked)}"
        f" ({sum(1 for value in status.values() if value == 'partial')} in part)."
    )
    if tests:
        out.append(f"- Tests: {tests.get('summary', '')}")
    out.append("")
    out += ["## Generated checks", "", "| Check | Result | Detail |", "|---|---|---|"]
    for check in (tests or {}).get("checks") or []:
        out.append(
            f"| {_cell(check['name'])} | {check['status']} | {_cell(check.get('detail', ''))} |"
        )
    out.append("")
    coverage = (tests or {}).get("coverage") or {}
    out += ["## Coverage run", ""]
    if coverage:
        out.append(
            f"- {coverage.get('completed', 0)} of {coverage.get('respondents', 0)} random respondents completed."
        )
        for label, count in sorted(
            (coverage.get("terminated") or {}).items(), key=lambda pair: -pair[1]
        ):
            out.append(f"- Screened out at {label}: {count}.")
        for label, count in (coverage.get("stopped") or {}).items():
            out.append(f"- **Stuck** at {label}: {count}.")
        for variable, tally in (coverage.get("assigned") or {}).items():
            out.append(
                f"- {variable}: "
                + ", ".join(f"{label} {count}" for label, count in tally.items())
                + "."
            )
        for variable, values in (coverage.get("never") or {}).items():
            out.append(f"- **Never given** {variable}: {', '.join(values)}.")
        for line in coverage.get("failures") or []:
            out.append(f"- **Code failure**: {line}")
        for line in coverage.get("unsimulated") or []:
            out.append(f"- Not simulated: {line}")
    else:
        out.append("- Not run.")
    out.append("")
    out += ["## Compiler warnings and fixes", ""]
    out += [f"- {line}" for line in program.warnings] or ["- None."]
    out += [f"- Issue: {line}" for line in program.issues]
    out.append("")
    out += ["## Programming requests", ""]
    out += [
        f"- {item.id} ({item.status}): {_short(item.text, 160)}" for item in document.requests
    ] or ["- None."]
    out.append("")
    out += _quota_mapping(document)
    out += ["## Decipher rules this survey relies on", ""]
    out += [f"- {rule}" for rule in DECIPHER_RULES]
    out.append("")
    if tests:
        out += ["## Before launch", "", f"- {tests.get('reminder', '')}", ""]
    return "\n".join(out)


def _quota_mapping(document: Questionnaire) -> list[str]:
    quota_file = document.quota_file
    if quota_file is None:
        return []
    out = ["## Quota file mapping", "", f"File: {quota_file.filename}.", ""]
    out += ["| Marker | Condition | Mapped to | Note |", "|---|---|---|---|"]
    for item in quota_file.mappings:
        out.append(
            f"| {_cell(item.marker)} | {_cell(item.condition)} | {_cell(item.mapped_to or '')} | {_cell(item.note or '')} |"
        )
    out.append("")
    if quota_file.left_out:
        out += ["Left out:", ""] + [f"- {line}" for line in quota_file.left_out] + [""]
    if quota_file.confirm:
        out += ["To confirm:", ""] + [f"- {line}" for line in quota_file.confirm] + [""]
    return out


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


__all__ = ["DECIPHER_RULES", "accuracy_report", "client_summary_pdf"]
