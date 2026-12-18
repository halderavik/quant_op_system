"""Layouts proven on Decipher test surveys while P#16126 was programmed by hand.

* **Write-in per item**: a text question whose listed answers are items ("SHOW FOR EACH
  IMAGE", "3 OPEN-END BOXES PER CATEGORY") is a loop, one screen per item, as the SP
  reviewers asked on P#16126. With ``boxes`` each screen has a box per row (Brand 1,
  Brand 2, ...) filled in order. Items follow the earlier answer through each looprow's
  ``cond``. A no-answer code is Decipher's ``<noanswer>``, which covers one item.
* **Bipolar slider**: each grid row is a pair of opposite statements. A
  ``<select uses="sliderpoints.3">`` (the newest version allowed at compat 153), each
  row a two-cell table with the statements at either end. ``${}`` in row text breaks the
  page, so swapped sides are done by a script that reads a hidden checkbox
  (``<label>_SIDE``: row ticked means Statement B on the left), and a hidden number
  (``<label>_A``) stores each answer so the top of the scale means Statement A.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from app.engines.decipher_expr import safe_label
from app.engines.decipher_markup import (
    SurveyBuild,
    _item,
    _question_element,
    _terms_and_gotos,
    _warn,
    add_element,
    spec_of,
)
from app.engines.decipher_styles import STYLE_VERSIONS
from app.schemas.decipher import CoverageItem, Punch
from app.schemas.questionnaire import Option, Question

HIDDEN_WHERE = "execute,survey,report"


def text_items(question: Question) -> list[Option]:
    """The items a write-in question asks about, one row each; [] for a single box.

    A text question has no answers to choose, so its listed answers (other than
    no-answer codes) are the items. A question that starts a loop asks about one item
    per pass instead, so it has none.
    """
    spec = spec_of(question)
    if question.type != "text" or spec.loop is not None:
        return []
    noanswer = {str(code) for code in spec.noanswer_codes}
    return [option for option in question.options if str(option.code) not in noanswer]


def emit_item_text(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """A write-in per item as a loop: one screen per item, each with its boxes.

    Reason: the SP scripting reviewers (P#16126) want a loop here, not a text grid with
    a validate. A loop also lets "I don't know" be Decipher's own ``<noanswer>``, which
    covers the whole question and so, in a loop, one item.
    """
    from app.engines.decipher_questions import LOOP_ITEM, _loop_label

    spec = spec_of(question)
    items = text_items(question)
    boxes = spec.boxes if spec.boxes and spec.boxes > 1 else 0
    name = build.labels[question.id]
    loop = add_element(parent, "loop", label=safe_label(f"L_{name}", build.used), vars="item")
    block = add_element(loop, "block", label=safe_label(f"BLK_L_{name}", build.used))
    looped = f"{name}_{LOOP_ITEM}"
    build.labels[question.id] = looped
    try:
        node = _question_element(block, "text", question, build, size="30" if boxes else "40")
    finally:
        build.labels[question.id] = name
    title = node.find("title")
    if title is not None:
        ET.SubElement(title, "br")
        ET.SubElement(title, "b").text = "[loopvar: item]"
    if "rows" in (node.get("shuffle") or "").split(","):
        loop.set("randomizeChildren", "1")
        rest = [part for part in node.get("shuffle", "").split(",") if part != "rows"]
        if rest:
            node.set("shuffle", ",".join(rest))
        else:
            del node.attrib["shuffle"]
    row_cond = node.attrib.pop("rowCond", None)
    piped = build.row_conds.pop(question.id, {})
    if boxes:
        heading = spec.box_label.strip() or "Box"
        for index in range(1, boxes + 1):
            add_element(node, "row", f"{heading} {index}", label=f"r{index}")
        # Reason: only the first box is required; the rest are filled in order.
        node.set("optional", "1")
        add_element(node, "validate", _in_order(looped, question.required))
    noanswer = [
        option
        for option in question.options
        if str(option.code) in {str(code) for code in spec.noanswer_codes}
    ]
    warnings: list[str] = []
    if noanswer and boxes:
        warnings.append(
            f"{question.id}: 'I don't know' with {boxes} boxes per item needs the first-box "
            "check to allow it; it was left out"
        )
        _warn(build, warnings[-1])
    elif noanswer:
        option = noanswer[0]
        add_element(node, "noanswer", option.label.strip() or "I don't know", label=f"r{option.code}")
    add_element(block, "suspend")
    rows = build.rows.get(question.id, {})
    punches: list[Punch] = []
    for option in items:
        label = _loop_label(option.code)
        source_row = rows.get(str(option.code), f"r{option.code}")
        cond = piped.get(str(option.code))
        if cond is None and row_cond:
            cond = row_cond.replace("[row]", f".{source_row}").replace("row.label", repr(source_row))
        looprow = add_element(loop, "looprow", label=label, cond=cond)
        add_element(looprow, "loopvar", option.label, name="item")
        punches.append(Punch(code=str(option.code), label=option.label, row_label=label))
    _terms_and_gotos(parent, question, build, punches)
    # Reason: coverage names the looped label, as for questions in other loops.
    build.labels[question.id] = looped
    try:
        return _item(question, build, "text", "programmed", warnings, punches)
    finally:
        build.labels[question.id] = name


def _in_order(name: str, required: bool) -> str:
    """Validate code for one item's boxes: the first box when required, then in order."""
    order = [
        "for i in range(1, len(v)):",
        "    if v[i] and not v[i - 1]:",
        f'        error("Please fill in the boxes in order.", row={name}.rows[i])',
        "        break",
    ]
    lines = [f"v = [(r.val or '').strip() for r in {name}.rows]"]
    if required:
        # Reason: one message at a time; an empty first box would also fail the order check.
        lines += ["if not v[0]:", f'    error("Please fill in the first box.", row={name}.r1)', "else:"]
        order = ["    " + line for line in order]
    return "\n".join(lines + order) + "\n"


def statement_pair(text: str) -> tuple[str, str] | None:
    """Statement A and Statement B of a bipolar row: one per line, or split by " vs "."""
    parts = [part.strip() for part in re.split(r"\n+|\s+vs\.?\s+|\s+\|\s+", text) if part.strip()]
    return (parts[0], parts[1]) if len(parts) == 2 else None


def bipolar_problem(question: Question) -> str | None:
    """Why a bipolar slider does not fit the question, or None."""
    if question.type not in {"grid", "matrix"}:
        return f"{question.id}: a bipolar slider needs a grid of statement pairs."
    if len(question.options) < 3:
        return f"{question.id}: a bipolar slider needs at least three scale points."
    bad = [item for item in question.matrix_items if statement_pair(item) is None]
    if bad or not question.matrix_items:
        return (
            f"{question.id}: each row needs two statements (one per line, or 'A vs B'); "
            f"{len(bad)} row(s) do not."
        )
    return None


def emit_bipolar(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """One slider per statement pair, with optional random sides scored toward Statement A."""
    spec = spec_of(question)
    name = build.labels[question.id]
    rows = build.rows.get(question.id, {})
    pairs = [statement_pair(item) for item in question.matrix_items]
    row_labels = [rows.get(str(index), f"r{index}") for index in range(1, len(pairs) + 1)]
    side = None
    if spec.random_sides:
        side = safe_label(f"{name}_SIDE", build.used)
        hidden = add_element(
            parent, "checkbox", label=side, optional="1", where=HIDDEN_WHERE
        )
        add_element(hidden, "title", f"{question.id}: Statement B shown on the left")
        add_element(hidden, "exec", f"for r in {side}.rows:\n    r.val = random.choice([0, 1])")
        for label, pair in zip(row_labels, pairs, strict=True):
            add_element(hidden, "row", f"{pair[0]} / {pair[1]}", label=label)
        add_element(parent, "suspend")
    node = _question_element(parent, "select", question, build)
    node.set("uses", STYLE_VERSIONS["sliderpoints"])
    punches: list[Punch] = []
    values: list[str] = []
    for index, option in enumerate(question.options):
        add_element(node, "choice", option.label, label=f"ch{index}", value=str(option.code))
        values.append(str(option.code))
    for label, pair, index in zip(row_labels, pairs, range(1, len(pairs) + 1), strict=True):
        row = add_element(node, "row", label=label)
        row.append(_pair_table(label, pair))
        punches.append(Punch(code=str(index), label=" / ".join(pair), row_label=label))
    warnings: list[str] = []
    if side:
        flips = ", ".join(f"{label}: ${{1 if {side}.{label} else 0}}" for label in row_labels)
        style = ET.SubElement(node, "style", {"name": "question.after"})
        style.text = _FLIP_SCRIPT.replace("__FLIPS__", flips)
        add_element(parent, "suspend")
        scored = safe_label(f"{name}_A", build.used)
        number = add_element(
            parent, "number", label=scored, optional="1", size="3", where=HIDDEN_WHERE
        )
        add_element(number, "title", f"{question.id} scored toward Statement A")
        for label, pair in zip(row_labels, pairs, strict=True):
            add_element(number, "row", f"{pair[0]} (A) / {pair[1]} (B)", label=label)
        numbers = "[" + ", ".join(values) + "]"
        add_element(
            parent,
            "exec",
            f"values = {numbers}\n"
            f"for r in {name}.rows:\n"
            "    if r.val is None:\n"
            "        continue\n"
            f"    a_left = not {side}.attr(r.label)\n"
            f"    {scored}.attr(r.label).val = values[len(values) - 1 - r.val] if a_left else values[r.val]",
        )
    _terms_and_gotos(parent, question, build, punches)
    return _item(question, build, "select", "programmed", warnings, punches)


def _pair_table(label: str, pair: tuple[str, str]) -> ET.Element:
    table = ET.Element(
        "table",
        {"class": "bipolar", "data-row": label, "style": "width:100%;border-collapse:collapse"},
    )
    tr = ET.SubElement(table, "tr")
    cell = "width:50%;vertical-align:bottom;"
    left = ET.SubElement(
        tr, "td", {"class": "bipolarL", "style": f"text-align:left;{cell}padding-right:16px"}
    )
    left.text = pair[0]
    right = ET.SubElement(
        tr, "td", {"class": "bipolarR", "style": f"text-align:right;{cell}padding-left:16px"}
    )
    right.text = pair[1]
    return table


_FLIP_SCRIPT = """<script>
(function () {
  // Rows marked 1 show Statement B on the left.
  var flip = {__FLIPS__};
  Object.keys(flip).forEach(function (k) {
    if (!flip[k]) return;
    document.querySelectorAll('.bipolar[data-row="' + k + '"]').forEach(function (t) {
      var l = t.querySelector('.bipolarL'), r = t.querySelector('.bipolarR'), tmp = l.innerHTML;
      l.innerHTML = r.innerHTML; r.innerHTML = tmp;
    });
  });
})();
</script>"""


__all__ = [
    "bipolar_problem",
    "emit_bipolar",
    "emit_item_text",
    "statement_pair",
    "text_items",
]
