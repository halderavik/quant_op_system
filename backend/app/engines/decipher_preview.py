"""Walk a Decipher survey XML file the way a respondent would."""

import copy
import html
import re
import xml.etree.ElementTree as ET
from typing import Any

from app.engines.choice_xml import Exercise, read_exercises
from app.engines.decipher_cond import ConditionError, condition_holds
from app.engines.decipher_virtual import is_virtual
from app.schemas.preview import (
    PreviewAnswer,
    PreviewColumn,
    PreviewMedia,
    PreviewRow,
    PreviewScreen,
)

_STEPS = {
    "radio",
    "checkbox",
    "number",
    "float",
    "textarea",
    "text",
    "select",
    "html",
    "loop",
    "term",
    "goto",
}
_LOOP_NOTE = "Nested questions are not in the questionnaire schema."
_DATE = "Please enter a date as YYYY-MM-DD"
_TOTAL = "Please make sure the numbers total 100"
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_LOOPVAR = re.compile(r"\[loopvar:\s*(\w+)\s*\]")
_EXERCISE = "exercise"  # marks a task screen built from a MaxDiff or conjoint design


def step_preview(
    xml: str, answers: dict[str, PreviewAnswer], current_label: str | None
) -> PreviewScreen:
    """Return the next screen after the question the respondent just answered.

    Args:
        xml: Decipher survey document.
        answers: Answers keyed by question label.
        current_label: Label just answered. None starts at the first screen.

    Returns:
        The next question, a terminate or thank-you screen, or an error screen.
    """
    if not xml.strip():
        return PreviewScreen(status="error", message="The survey XML is empty.")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        return PreviewScreen(status="error", message=f"The survey XML is not well-formed ({exc}).")
    from app.engines.decipher_res import resolve_resources

    resolve_resources(root)
    nodes = _flatten(_with_exercise_tasks(root))
    start = 0
    if current_label is not None:
        found = _index_of(nodes, current_label)
        if found is None:
            return PreviewScreen(
                status="error",
                message=f"This preview could not find question {current_label}.",
            )
        start = found + 1
    return _walk(nodes, _facts(answers), start, _exits(root), xml)


def _flatten(element: ET.Element) -> list[ET.Element]:
    """List question, term, and goto elements in document order.

    Args:
        element: Survey element or one of its descendants.

    Returns:
        Elements the respondent can land on. Sample sources are omitted.
    """
    if element.tag == "samplesources":
        return []
    if element.tag == "float" and "execute" in (element.get("where") or ""):
        return []  # a computed variable, not a question anyone sees
    if is_virtual(element):
        return []  # computed for reports only
    if element.tag in _STEPS:
        return [element]
    found: list[ET.Element] = []
    for child in list(element):
        found.extend(_flatten(child))
    return found


def _exits(root: ET.Element) -> dict[str, str]:
    """Read the qualified and terminated exit lines.

    Args:
        root: Survey root.

    Returns:
        Exit condition to respondent text.
    """
    found: dict[str, str] = {}
    for node in root.iter("exit"):
        kind = node.get("cond")
        if kind and node.text:
            found[kind] = node.text.strip()
    return found


def _walk(
    nodes: list[ET.Element],
    facts: dict[str, Any],
    start: int,
    exits: dict[str, str],
    xml: str,
) -> PreviewScreen:
    """Move forward until a visible screen or the end of the survey.

    Args:
        nodes: Flattened survey elements.
        facts: Answer values for conditions.
        start: Index to resume from.
        exits: Sample-source exit text.
        xml: Original XML, used to detect the empty-loop comment.

    Returns:
        The screen to show.
    """
    index = start
    jumps: set[int] = set()
    while index < len(nodes):
        element = nodes[index]
        if element.tag not in {"term", "goto"} and "execute" in (element.get("where") or ""):
            index += 1  # a hidden question Decipher fills in code, such as a design version
            continue
        visible, error = _visible(element.get("cond"), facts)
        if error is not None:
            return error
        if element.tag == "goto":
            if visible:
                if index in jumps:
                    return PreviewScreen(
                        status="error",
                        message="This preview stopped because the survey jumps in a loop.",
                    )
                jumps.add(index)
                target = element.get("target") or ""
                jump = _index_of(nodes, target)
                if jump is None:
                    return PreviewScreen(
                        status="error",
                        message=f"Goto target {target} does not exist.",
                    )
                index = jump
                continue
            index += 1
            continue
        if element.tag == "term" and visible:
            return _term(element, exits)
        if visible and element.tag != "term":
            return _question(element, xml)
        index += 1
    return PreviewScreen(
        status="complete",
        message=exits.get("qualified", "Thank you for taking our survey."),
    )


def _visible(condition: str | None, facts: dict[str, Any]) -> tuple[bool, PreviewScreen | None]:
    """Evaluate a condition attribute.

    Args:
        condition: Decipher condition, or None when the element is always shown.
        facts: Answer values.

    Returns:
        Whether the element is shown, and an error screen when the condition cannot be read.
    """
    if not condition:
        return True, None
    try:
        return condition_holds(condition, facts), None
    except ConditionError as exc:
        return False, PreviewScreen(
            status="error",
            message=f"This preview cannot read the condition: {exc.condition}",
        )


def _term(element: ET.Element, exits: dict[str, str]) -> PreviewScreen:
    """Build the screen for a terminate element.

    Args:
        element: Term element.
        exits: Sample-source exit text.

    Returns:
        Terminated screen.
    """
    return PreviewScreen(
        status="terminated",
        label=element.get("label"),
        element="term",
        title=_title(element),
        message=exits.get("terminated", ""),
    )


def _question(element: ET.Element, xml: str) -> PreviewScreen:
    """Build a respondent screen from one question element.

    Args:
        element: Question or loop element.
        xml: Original XML.

    Returns:
        Question screen. Programmer notes are not copied.
    """
    return PreviewScreen(
        status="question",
        label=element.get("label"),
        element="number" if element.tag == "float" else element.tag,
        title=_title(element),
        comment=_child_text(element, "comment"),
        required=_required(element),
        atleast=_atleast(element),
        rows=_rows(element),
        cols=_named(element, "col"),
        choices=_named(element, "choice"),
        media=_media(element),
        shuffle=element.get("shuffle") == "rows",
        verify=element.get("verify"),
        check=_check(element),
        warning=element.get(_EXERCISE)
        or (_LOOP_NOTE if element.tag == "loop" and _LOOP_NOTE in xml else None),
    )


def _with_exercise_tasks(root: ET.Element) -> ET.Element:
    """Replace each MaxDiff and conjoint loop with one screen per task of design version 1.

    Decipher draws a version per respondent in code the preview does not run, so the
    preview shows version 1: each task's items in the design's order, or its concepts
    written out, under the loop's condition.
    """
    exercises = read_exercises(root)
    if not exercises:
        return root
    parents = {child: parent for parent in root.iter() for child in parent}
    for loop in list(root.iter("loop")):
        exercise = exercises.get(loop.get("label") or "")
        parent = parents.get(loop)
        task = loop.find("block/radio")
        if exercise is None or parent is None or task is None or not exercise.design:
            continue
        screens = [
            _task_screen(task, exercise, number, loop.get("cond"))
            for number in range(1, exercise.tasks + 1)
        ]
        index = list(parent).index(loop)
        parent.remove(loop)
        for offset, screen in enumerate(screens):
            parent.insert(index + offset, screen)
    return root


def _task_screen(task: ET.Element, exercise: Exercise, number: int, cond: str | None) -> ET.Element:
    """One task of version 1, as Decipher would show it."""
    screen = copy.deepcopy(task)
    for node in screen.iter():
        node.text = (
            _LOOPVAR.sub(
                lambda m: str(number) if m.group(1) in {"task", "label"} else m.group(0),
                node.text or "",
            )
            or node.text
        )
    screen.set("label", (task.get("label") or "").replace("[loopvar: label]", str(number)))
    for key in ("cond", "shuffle"):
        screen.attrib.pop(key, None)
    if cond:
        screen.set("cond", cond)
    for statement in screen.findall("exec"):
        screen.remove(statement)
    rows = screen.findall("row")
    for row in rows:
        screen.remove(row)
    if exercise.kind == "maxdiff":
        by_item = {str(exercise.item_of_row[row.get("label") or ""]): row for row in rows}
        kept = [by_item[str(code)] for code in exercise.shown(0, number) if str(code) in by_item]
    else:
        kept = []
        for row in rows:
            if row.get("label") in exercise.concepts:
                concept = exercise.concepts.index(row.get("label")) + 1
                row.text = exercise.concept_text(0, number, concept).replace("<br/>", "; ")
            kept.append(row)
    for row in kept:
        row.attrib.pop("cond", None)
        screen.append(row)
    kind = "MaxDiff" if exercise.kind == "maxdiff" else "Conjoint"
    screen.set(
        _EXERCISE,
        f"{kind} task {number} of {exercise.tasks}, shown for design version 1 of "
        f"{len(exercise.design)}. Each respondent gets one version at random.",
    )
    return screen


def _title(element: ET.Element) -> str:
    """Return the respondent-facing title.

    Args:
        element: Survey element.

    Returns:
        Title text, or the element's own text for html and term.
    """
    title = _child_text(element, "title")
    if title:
        return title
    return (element.text or "").strip()


def _child_text(element: ET.Element, tag: str) -> str | None:
    """Return stripped text for a direct child.

    Args:
        element: Parent element.
        tag: Child tag.

    Returns:
        Text, or None when the child is missing or blank.
    """
    child = element.find(tag)
    if child is None:
        return None
    text = _text(child)
    return text or None


def _rows(element: ET.Element) -> list[PreviewRow]:
    """Collect rows and loop rows.

    Args:
        element: Question or loop.

    Returns:
        Rows in XML order.
    """
    rows: list[PreviewRow] = []
    for child in list(element):
        if child.tag == "row":
            rows.append(
                PreviewRow(
                    label=child.get("label") or "",
                    text=_text(child),
                    exclusive=child.get("exclusive") == "1",
                    open=child.get("open") == "1",
                    randomize=child.get("randomize") != "0",
                )
            )
        elif child.tag == "looprow":
            variable = child.find("loopvar")
            text = ""
            if variable is not None and variable.text:
                text = variable.text.strip()
            rows.append(PreviewRow(label=child.get("label") or "", text=text, randomize=False))
    return rows


def _named(element: ET.Element, tag: str) -> list[PreviewColumn]:
    """Collect columns or rank choices.

    Args:
        element: Question element.
        tag: ``col`` or ``choice``.

    Returns:
        Children of that tag.
    """
    return [
        PreviewColumn(label=child.get("label") or "", text=_text(child))
        for child in list(element)
        if child.tag == tag
    ]


_REL = re.compile(r"^\[rel\s+([^\]\s]+)\]$")
# Players sit in CDATA (Decipher refuses them as tags), so they arrive as text.
_PLAYER = re.compile(r"<(video|audio|iframe)\b(.*?)</\1>", re.S | re.I)
_SRC = re.compile(r'\bsrc="([^"]+)"')
_LABEL = re.compile(r'\b(?:aria-label|title)="([^"]*)"')


_INLINE_TAGS = {"b", "i", "u", "em", "strong", "sup", "sub", "span", "font"}


def _text(element: ET.Element) -> str:
    """The element's own words, skipping images, players and their markup."""
    parts = [element.text or ""]
    for child in element:
        if child.tag == "br":
            parts.append(" ")
        elif child.tag in _INLINE_TAGS:
            # Reason: bold and italic words (<b>seen</b>) are part of the wording.
            parts.append(_text(child))
        parts.append(child.tail or "")
    return " ".join(_PLAYER.sub(" ", "".join(parts)).split())


def _media(element: ET.Element) -> list[PreviewMedia]:
    """Images, videos and audio in the title, instruction, rows and columns."""
    found: list[PreviewMedia] = []
    for part in list(element):
        if part.tag not in {"title", "comment", "row", "col", "choice"}:
            continue
        for child in part:
            if child.tag == "img":
                item = _media_item("image", child.get("src") or "", child.get("alt") or "", part)
                if item:
                    found.append(item)
        text = "".join([part.text or "", *(child.tail or "" for child in part)])
        for match in _PLAYER.finditer(text):
            tag, body = match.group(1).lower(), match.group(2)
            source = _SRC.search(body)
            label = _LABEL.search(body)
            kind = "audio" if tag == "audio" else "video"
            item = _media_item(
                kind, source.group(1) if source else "", label.group(1) if label else "", part
            )
            if item:
                found.append(item)
    return found


def _media_item(kind: str, source: str, alt: str, part: ET.Element) -> PreviewMedia | None:
    """One preview item from a ``[rel file]`` or an https link; None for anything else."""
    source = html.unescape(source.strip())
    match = _REL.match(source)
    if match:
        return PreviewMedia(
            kind=kind, filename=match.group(1), place=part.tag, label=part.get("label"), alt=alt
        )
    if source.startswith("https://"):
        return PreviewMedia(
            kind=kind,
            filename="",
            url=source,
            embed="/embed/" in source or "player.vimeo.com" in source,
            place=part.tag,
            label=part.get("label"),
            alt=alt,
        )
    return None


def _required(element: ET.Element) -> bool:
    """Return whether the respondent must answer.

    Args:
        element: Survey element.

    Returns:
        False for display, loop, and optional questions.
    """
    if element.tag in {"html", "loop", "term", "goto"}:
        return False
    return element.get("optional") != "1"


def _atleast(element: ET.Element) -> int | None:
    """Return the checkbox minimum, when the XML sets one.

    Args:
        element: Survey element.

    Returns:
        Minimum selections, or None.
    """
    raw = element.get("atleast")
    if raw and raw.isdigit():
        return int(raw)
    return None


def _check(element: ET.Element) -> str:
    """Recognize the date and allocation checks this compiler writes.

    Args:
        element: Question element.

    Returns:
        ``date``, ``total100``, or ``none``. Other validate scripts are ignored.
    """
    node = element.find("validate")
    script = node.text if node is not None and node.text else ""
    if _DATE in script:
        return "date"
    if _TOTAL in script:
        return "total100"
    return "none"


def _index_of(nodes: list[ET.Element], label: str) -> int | None:
    """Find the first element with a label.

    Args:
        nodes: Flattened elements.
        label: Decipher label.

    Returns:
        Index, or None.
    """
    for index, element in enumerate(nodes):
        if element.get("label") == label:
            return index
    return None


def _facts(answers: dict[str, PreviewAnswer]) -> dict[str, Any]:
    """Turn answers into the dotted names conditions use.

    Args:
        answers: Answers keyed by question label.

    Returns:
        Facts such as ``S1.r1`` and ``Q3.ival``.
    """
    facts: dict[str, Any] = {}
    for label, answer in answers.items():
        _apply(facts, label, answer)
    return facts


def _apply(facts: dict[str, Any], label: str, answer: PreviewAnswer) -> None:
    """Record one answer.

    Args:
        facts: Fact map to update.
        label: Question label.
        answer: Respondent answer.
    """
    chosen = [row for row in answer.rows if row]
    for row in chosen:
        facts[f"{label}.{row}"] = True
    if chosen:
        facts[f"{label}.any"] = True
        facts[f"{label}.count"] = len(chosen)
    if len(chosen) == 1 and not answer.value:
        facts[f"{label}.val"] = chosen[0]
    for row, column in answer.cells.items():
        if not row or not column:
            continue
        facts[f"{label}.{row}.{column}"] = True
        facts[f"{label}.{row}"] = True
        facts[f"{label}.{row}.val"] = column
        facts[f"{label}.any"] = True
    for row, raw in answer.row_values.items():
        if not raw:
            continue
        facts[f"{label}.{row}"] = True
        facts[f"{label}.{row}.val"] = raw
        number = _number(raw)
        if number is not None:
            facts[f"{label}.{row}.ival"] = number
        facts[f"{label}.any"] = True
    if answer.value:
        facts[f"{label}.val"] = answer.value
        number = _number(answer.value)
        if number is not None:
            facts[f"{label}.ival"] = number
        facts[f"{label}.any"] = True


def _number(raw: str) -> int | float | None:
    """Parse a numeric answer.

    Args:
        raw: Entered text.

    Returns:
        Int or float, or None when the text is not a number.
    """
    if not _NUMBER.fullmatch(raw):
        return None
    if "." in raw:
        return float(raw)
    return int(raw)
