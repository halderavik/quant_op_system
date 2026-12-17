"""Shared text: repeated wording written once as a Decipher ``<res>`` resource.

Survey programmers keep repeated text in resources: error messages used by several
questions, and answer labels such as "Prefer not to answer" or a scale used across many
questions. The text lives in one ``<res label="...">`` element and every use refers to
it, ``${res.LABEL}`` in wording and ``res.LABEL`` in Python. A change or a translation is
then made once.

``apply_resources`` runs at the end of the build. ``resolve_resources`` puts the text back
in place on a parsed survey, for everything in Quant OS that reads wording (the preview,
the logic test, request checks, XML comparison), so they see what respondents see.

Labels come from the text itself (``err_please_enter_a_number``), so a rebuild gives the
same labels as long as the text is the same.
"""

from __future__ import annotations

import ast
import re
import xml.etree.ElementTree as ET

# Decipher's own tag; its label is not a question.
RES_TAG = "res"
MIN_ERROR_USES = 2
MIN_TEXT_USES = 3
# Reason: B3 scripters keep short static labels ("Glad", "Neutral", "1") as direct text;
# a <res> for them only makes later edits harder. Long repeated wording still gets one.
MIN_TEXT_LENGTH = 60
_ERROR_CALL = re.compile(r"""error\(\s*((['"])(?:\\.|(?!\2).)*\2)\s*\)""")
_RES_PIPE = re.compile(r"\$\{\s*res\.(\w+)\s*\}")
_RES_NAME = re.compile(r"\bres\.(\w+)\b")
_TEXT_TAGS = {"row", "col", "choice", "noanswer"}
_CODE_TAGS = {"validate", "exec"}


def _slug(text: str, prefix: str, taken: set[str]) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    base = f"{prefix}_" + "_".join(words)[:24].rstrip("_") if words else f"{prefix}_text"
    label = base
    number = 2
    while label in taken:
        label = f"{base}_{number}"
        number += 1
    taken.add(label)
    return label


def _plain_text(element: ET.Element) -> str | None:
    """The element's text when it has no child elements and no pipes."""
    if len(element) or not element.text or not element.text.strip():
        return None
    text = element.text.strip()
    if "${" in text or "[" in text:
        return None
    return text


def apply_resources(
    survey: ET.Element,
    min_errors: int = MIN_ERROR_USES,
    min_texts: int = MIN_TEXT_USES,
    min_length: int = MIN_TEXT_LENGTH,
) -> dict[str, str]:
    """Move repeated error messages and long repeated answer wording into ``<res>`` elements.

    Args:
        survey: The built survey element (changed in place).
        min_errors: Uses of the same error message before it becomes a resource.
        min_texts: Uses of the same answer label before it becomes a resource.
        min_length: Shortest answer label that may become a resource.

    Returns:
        The resources added, label to text.
    """
    taken = {element.get("label") or "" for element in survey.iter() if element.get("label")}
    errors: dict[str, int] = {}
    order: list[tuple[str, str]] = []
    for element in survey.iter():
        if element.tag in _CODE_TAGS and element.text:
            for match in _ERROR_CALL.finditer(element.text):
                try:
                    message = ast.literal_eval(match.group(1))
                except (ValueError, SyntaxError):
                    continue
                if isinstance(message, str) and message.strip():
                    if message not in errors:
                        order.append(("err", message))
                    errors[message] = errors.get(message, 0) + 1
    texts: dict[str, int] = {}
    for element in survey.iter():
        if element.tag in _TEXT_TAGS:
            text = _plain_text(element)
            if text and len(text) >= min_length:
                if text not in texts:
                    order.append(("txt", text))
                texts[text] = texts.get(text, 0) + 1
    resources: dict[str, str] = {}
    labels: dict[tuple[str, str], str] = {}
    for kind, text in order:
        uses = errors.get(text, 0) if kind == "err" else texts.get(text, 0)
        if uses >= (min_errors if kind == "err" else min_texts):
            label = _slug(text, kind, taken)
            labels[(kind, text)] = label
            resources[label] = text
    if not resources:
        return {}
    for element in survey.iter():
        if element.tag in _CODE_TAGS and element.text:

            def swap(match: re.Match[str]) -> str:
                try:
                    message = ast.literal_eval(match.group(1))
                except (ValueError, SyntaxError):
                    return match.group(0)
                label = labels.get(("err", message))
                return f"error(res.{label})" if label else match.group(0)

            element.text = _ERROR_CALL.sub(swap, element.text)
        elif element.tag in _TEXT_TAGS:
            text = _plain_text(element)
            label = labels.get(("txt", text)) if text else None
            if label:
                element.text = f"${{res.{label}}}"
    place = 0
    for index, child in enumerate(list(survey)):
        if child.tag == "samplesources":
            place = index + 1
    for offset, (label, text) in enumerate(resources.items()):
        res = ET.Element(RES_TAG, {"label": label})
        res.text = text
        survey.insert(place + offset, res)
    return resources


def resources_of(root: ET.Element) -> dict[str, str]:
    """The survey's resources, label to text."""
    return {
        element.get("label") or "": "".join(element.itertext())
        for element in root.iter(RES_TAG)
        if element.get("label")
    }


def resolve_text(text: str, resources: dict[str, str]) -> str:
    """Wording with ``${res.X}`` replaced by the resource text."""
    return _RES_PIPE.sub(lambda match: resources.get(match.group(1), match.group(0)), text)


def resolve_resources(root: ET.Element) -> ET.Element:
    """Put resource text back where it is used, in wording and in code (in place).

    Args:
        root: Parsed survey.

    Returns:
        The same element.
    """
    resources = resources_of(root)
    if not resources:
        return root
    for element in root.iter():
        if element.tag == RES_TAG:
            continue
        if element.tag in _CODE_TAGS:
            if element.text:
                element.text = _RES_NAME.sub(
                    lambda match: (
                        repr(resources[match.group(1)])
                        if match.group(1) in resources
                        else match.group(0)
                    ),
                    element.text,
                )
            continue
        if element.text and "res." in element.text:
            element.text = resolve_text(element.text, resources)
        if element.tail and "res." in element.tail:
            element.tail = resolve_text(element.tail, resources)
        for name, value in list(element.attrib.items()):
            if "res." in value:
                element.set(name, resolve_text(value, resources))
    return root


__all__ = [
    "MIN_ERROR_USES",
    "MIN_TEXT_USES",
    "RES_TAG",
    "apply_resources",
    "resolve_resources",
    "resolve_text",
    "resources_of",
]
