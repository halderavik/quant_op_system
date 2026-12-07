"""Respondent-facing question styles: Decipher dynamic questions set with ``uses``.

A style changes how a question looks, never what it stores: rows, columns, values and
the data layout stay those of the plain question (checked live: the stored values of every
style below matched what was answered). Slider and star ratings sit on Decipher's
``<select>``, so a single choice with one of them is built like a drop-down.

Versions are the newest that work at the compiler's ``compat="153"``. Decipher's current
versions (atmtable.7, cardsort.11, sliderpoints.4, slidernumber.7, starrating.6) are refused
with "Style requires compat level 154/155" (checked live on selfserve/563/261233), so raise
these together with the survey's compat.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from app.schemas.questionnaire import Question, QuestionStyle

STYLE_VERSIONS = {
    "atm1d": "atm1d.11",
    "atmtable": "atmtable.6",
    "cardsort": "cardsort.8",
    "sliderpoints": "sliderpoints.3",
    "slidernumber": "slidernumber.6",
    "starrating": "starrating.5",
    "ranksort": "ranksort.7",
}
# Reason: Decipher reads style settings by their literal prefix (``atm1d:numCols``); a
# registered namespace keeps the prefix when ElementTree writes the XML.
STYLE_NAMESPACES = {name: f"http://decipherinc.com/{name}" for name in STYLE_VERSIONS}
for _prefix, _uri in STYLE_NAMESPACES.items():
    ET.register_namespace(_prefix, _uri)

_SINGLE = {"single_select", "screener", "rating"}
_GRID = {"grid", "matrix"}
KIND_LABELS = {
    "buttons": "buttons",
    "slider": "a slider",
    "stars": "stars",
    "card_sort": "a card sort",
}


def _style(question: Question) -> QuestionStyle | None:
    return question.programming.style if question.programming else None


def style_problem(question: Question) -> str | None:
    """Why a question's style does not fit it, or None when it fits (or has no style)."""
    style = _style(question)
    if style is None:
        return None
    spec = question.programming
    kind = style.kind
    name = KIND_LABELS[kind]
    single = question.type in _SINGLE and not question.matrix_items
    if kind == "buttons":
        if question.type in _SINGLE | {"multi_select"} | _GRID:
            if spec is not None and spec.dropdown:
                return f"{question.id} is a drop-down, so it cannot also be {name}."
            if style.columns is not None and question.type in _GRID:
                return f"{question.id}: button columns apply to a list of answers, not a grid."
            return None
        return f"{question.id} is a {question.type} question; buttons fit choices and grids."
    if kind in {"slider", "stars"}:
        if question.type == "numeric" and kind == "slider":
            if spec is None or spec.min_value is None or spec.max_value is None:
                return f"{question.id} needs a lowest and highest value for a slider."
            if spec.noanswer_codes or spec.boxes or spec.total is not None:
                return f"{question.id}: a number slider has no 'prefer not to answer' box or total."
            return None
        if not single:
            return f"{question.id}: {name} fits a single choice or rating question."
        if any(option.open_text for option in question.options):
            return f"{question.id} has an Other (specify) box, which {name} cannot show."
        if kind == "stars" and len(question.options) > 10:
            return f"{question.id} has more than 10 answers, too many for stars."
        if spec is not None and spec.noanswer_codes:
            return f"{question.id}: {name} has no 'prefer not to answer' box."
        return None
    if kind == "card_sort":
        if question.type not in _GRID:
            return f"{question.id}: a card sort fits a grid (cards are rows, buckets columns)."
        if len(question.matrix_items) < 2 or len(question.options) < 2:
            return f"{question.id}: a card sort needs at least two rows and two columns."
        return None
    return f"{question.id}: unknown style {kind}."


def uses_select(question: Question) -> bool:
    """Whether a single choice is built as Decipher's ``<select>`` (drop-down, slider, stars)."""
    spec = question.programming
    if spec is None or question.type not in _SINGLE or question.matrix_items:
        return False
    if spec.dropdown:
        return True
    style = spec.style
    return (
        style is not None and style.kind in {"slider", "stars"} and style_problem(question) is None
    )


def apply_style(node: ET.Element, question: Question) -> str | None:
    """Set ``uses`` and the style's settings on a built question element.

    Returns:
        A warning when the style does not fit and was left out, else None.
    """
    style = _style(question)
    if style is None:
        return None
    problem = style_problem(question)
    if problem:
        return f"{problem} The plain layout is used."
    kind = style.kind
    if kind == "buttons":
        name = "atmtable" if question.type in _GRID else "atm1d"
    elif kind == "card_sort":
        name = "cardsort"
    elif kind == "stars":
        name = "starrating"
    else:
        name = "slidernumber" if question.type == "numeric" else "sliderpoints"
    node.set("uses", STYLE_VERSIONS[name])
    if name == "atm1d" and style.columns:
        uri = STYLE_NAMESPACES["atm1d"]
        node.set(f"{{{uri}}}viewMode", "Tiled")
        node.set(f"{{{uri}}}numCols", str(style.columns))
    return None


def wide_grid(question: Question) -> bool:
    """A grid too wide or long for a phone screen as a table."""
    return question.type in _GRID and (len(question.options) > 7 or len(question.matrix_items) > 10)


CARD_SORT_TODO = (
    "Wide grid for phones: consider showing it as a card sort (one row at a time). "
    "Ask for it as a request or set the style to card sort; nothing changes until then."
)

__all__ = [
    "CARD_SORT_TODO",
    "KIND_LABELS",
    "STYLE_NAMESPACES",
    "STYLE_VERSIONS",
    "apply_style",
    "style_problem",
    "uses_select",
    "wide_grid",
]
