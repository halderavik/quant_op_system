"""Multi-language Decipher surveys: languages, translation keys, language files, translator sheets.

How Decipher does it (checked live on selfserve/563/261233 and in Decipher's REST API):

* ``otherLanguages="spanish,french"`` on ``<survey>`` adds languages; a respondent's
  language comes from ``decLang`` in the survey link (``?decLang=spanish``), which the
  compiler already lists in ``setup`` and ``extraVariables``.
* Every translatable text has a resource id: ``Q1,title``, ``Q1,comment``,
  ``Q1,r2,cdata`` (rows), ``Q1,c3,cdata`` (columns), ``Q1,ch1,cdata`` (choices),
  ``INTRO,cdata`` (html), ``err_x,cdata`` (``<res>``), ``L_L1,2,item,cdata`` (loop
  variables), ``samplesources,0,exit:qualified,cdata`` and ``general,name``. A row whose
  text is only ``${res.X}`` has no id of its own: the resource is translated once.
* Translations live next to survey.xml in ``LANGUAGE.xml``::

      <translation>
       <t id="S1,title" o="Gender?">¿Género?</t>
      </translation>

  ``o`` is the original text the translation was made from. Decipher applies an uploaded
  file at once, with no new upload of survey.xml.
* Translator sheets use Decipher's own xlate layout: ``Resource``, ``Primary Language``,
  ``Translation``, so a file can go to the same translation company either way.

A translation is kept with the original it was made from. When the questionnaire's
wording changes, the translation is outdated: it is left out of the language file and
listed, so nobody sees an old translation of new text.
"""

from __future__ import annotations

import io
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

_QUESTION_TAGS = {"radio", "checkbox", "number", "float", "text", "textarea", "select"}
_PART_TAGS = {"row", "col", "choice", "noanswer"}
_ONLY_RES = re.compile(r"^\s*\$\{\s*res\.\w+\s*\}\s*$")
# Text a translator must keep exactly: Python pipes, Decipher pipes and loop variables.
_PLACEHOLDER = re.compile(r"\$\{[^}]*\}|\[(?:pipe|loopvar|res|rel|url):[^\]]*\]")
RTL_LANGUAGES = ("arabic", "hebrew", "urdu", "persian", "farsi", "pashto")
HEADER = ("Resource", "Primary Language", "Translation")
# Reason: Decipher's documented style for languages written right to left.
_RTL_CSS = """<style>
 body { direction: rtl; }
 .survey-buttons { text-align: left !important; }
 #surveyContent, .survey-body, .question-text, .instruction-text,
 .grid.grid-table-mode .row-legend, .grid-desktop-mode.grid-list-mode .cell-section,
 .grid-single-col .cell, .grid[data-settings*='single-col'] .cell,
 .noRows .grid.grid.grid-table-mode .colCount-1 .element,
 .noRows .grid.grid.grid-table-mode .colCount-1 .col-legend { text-align: right !important; }
 .survey-body .fir-hidden { left: auto !important; right: -9999px !important; }
</style>"""


@cache
def decipher_languages() -> dict[str, str]:
    """Decipher's language names and display names (from its Language Manager API)."""
    path = Path(__file__).with_name("decipher_languages.json")
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass
class Key:
    """One translatable text: Decipher's resource id, the text, and where it is."""

    key: str
    original: str
    question: str
    kind: str


def _text(element: ET.Element) -> str:
    return " ".join("".join(element.itertext()).split())


def translation_keys(root: ET.Element) -> list[Key]:
    """Every translatable text in a built survey, with Decipher's resource ids.

    Args:
        root: Parsed survey XML (as built, with resources not resolved).

    Returns:
        Keys in survey order, without duplicates.
    """
    keys: list[Key] = []
    seen: set[str] = set()

    def add(key: str, text: str, question: str, kind: str) -> None:
        if text and key not in seen and not _ONLY_RES.match(text):
            seen.add(key)
            keys.append(Key(key, text, question, kind))

    name = root.get("name") or ""
    add("general,name", name, "", "survey")
    for number, source in enumerate(root.iter("samplesource")):
        for child in source:
            if child.tag == "exit" and child.get("cond"):
                add(
                    f"samplesources,{number},exit:{child.get('cond')},cdata",
                    _text(child),
                    "",
                    "end page",
                )
            elif child.tag in {"invalid", "completed", "inuse"}:
                add(f"samplesources,{number},{child.tag}", _text(child), "", "system")
    for element in root.iter():
        label = element.get("label") or ""
        if not label:
            continue
        if element.tag == "res":
            add(f"{label},cdata", _text(element), "", "shared text")
        elif element.tag == "html":
            add(f"{label},cdata", _text(element), label, "text")
        elif element.tag in _QUESTION_TAGS:
            for child in element:
                if child.tag in {"title", "comment"}:
                    add(f"{label},{child.tag}", _text(child), label, child.tag)
                elif child.tag in _PART_TAGS and child.get("label"):
                    add(f"{label},{child.get('label')},cdata", _text(child), label, child.tag)
        elif element.tag == "loop":
            for looprow in element.iter("looprow"):
                for var in looprow.iter("loopvar"):
                    add(
                        f"{label},{looprow.get('label')},{var.get('name')},cdata",
                        _text(var),
                        label,
                        "loop item",
                    )
    return keys


def keys_of_xml(xml: str) -> list[Key]:
    """Translation keys of survey XML text."""
    body = xml.split("?>", 1)[1] if xml.lstrip().startswith("<?xml") else xml
    return translation_keys(ET.fromstring(body))


def placeholders(text: str) -> list[str]:
    """Pipes and loop variables in a text, in order."""
    return sorted(_PLACEHOLDER.findall(text))


def apply_languages(survey: ET.Element, languages: list[str]) -> None:
    """Add the survey's other languages, and the right-to-left style when one needs it."""
    if not languages:
        return
    survey.set("otherLanguages", ",".join(languages))
    rtl = [name for name in languages if name.split("_")[0] in RTL_LANGUAGES]
    if rtl:
        style = ET.SubElement(
            survey,
            "style",
            {
                "name": "respview.client.css",
                "mode": "after",
                "cond": "decLang in [" + ", ".join(repr(name) for name in rtl) + "]",
            },
        )
        style.text = _RTL_CSS
        survey.remove(style)
        place = 0
        for index, child in enumerate(list(survey)):
            if child.tag in {"samplesources", "res"}:
                place = index + 1
        survey.insert(place, style)


@dataclass
class LanguageReport:
    """How complete one language is against the current survey text."""

    translated: int
    missing: list[str]
    outdated: list[str]
    machine: int
    total: int

    def plain(self) -> dict[str, Any]:
        return {
            "translated": self.translated,
            "missing": len(self.missing),
            "outdated": len(self.outdated),
            "machine": self.machine,
            "total": self.total,
            "missing_keys": self.missing[:50],
            "outdated_keys": self.outdated[:50],
        }


def report(keys: list[Key], translations: dict[str, Any]) -> LanguageReport:
    """Translated, missing and outdated texts for one language.

    Args:
        keys: The survey's translation keys.
        translations: Key to a translation (``text``, ``original``, ``source``).
    """
    missing: list[str] = []
    outdated: list[str] = []
    translated = machine = 0
    for key in keys:
        found = translations.get(key.key)
        if found is None or not _field(found, "text"):
            missing.append(key.key)
        elif _field(found, "original") != key.original:
            outdated.append(key.key)
        else:
            translated += 1
            machine += _field(found, "source") == "machine"
    return LanguageReport(translated, missing, outdated, machine, len(keys))


def _field(item: Any, name: str) -> Any:
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def language_file(keys: list[Key], translations: dict[str, Any]) -> str:
    """Decipher's ``LANGUAGE.xml`` for the translations that match the current text."""
    root = ET.Element("translation")
    for key in keys:
        found = translations.get(key.key)
        if found is None or not _field(found, "text") or _field(found, "original") != key.original:
            continue
        item = ET.SubElement(root, "t", {"id": key.key, "o": key.original})
        item.text = _field(found, "text")
    ET.indent(root, space=" ")
    return ET.tostring(root, encoding="unicode") + "\n"


def export_workbook(
    keys: list[Key], language: str, translations: dict[str, Any], only_needed: bool = False
) -> bytes:
    """A translator sheet in Decipher's xlate layout, with a sheet of notes.

    Args:
        keys: The survey's translation keys.
        language: Decipher language name.
        translations: Existing translations for the language.
        only_needed: Only texts that are missing or outdated (a second round).

    Returns:
        XLSX bytes.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    sheet = book.active
    sheet.title = "Translations"
    sheet.append(list(HEADER))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for key in keys:
        found = translations.get(key.key)
        current = bool(found) and _field(found, "original") == key.original
        if only_needed and current and _field(found, "text"):
            continue
        sheet.append([key.key, key.original, _field(found, "text") if current else ""])
    sheet.column_dimensions["A"].width = 32
    sheet.column_dimensions["B"].width = 60
    sheet.column_dimensions["C"].width = 60
    notes = book.create_sheet("Notes")
    label = decipher_languages().get(language, language)
    for line in (
        [f"Translate column C into {label}. Leave columns A and B as they are."],
        ["Keep anything in ${...} or [pipe: ...] / [loopvar: ...] exactly as written."],
        ["Rows ending in ,title are questions; ,comment instructions; ,cdata answers or text."],
    ):
        notes.append(line)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@dataclass
class ImportResult:
    """What a returned translator sheet held."""

    accepted: dict[str, dict[str, str]]
    unknown: list[str]
    broken: list[str]
    same_as_original: list[str]
    changed_original: list[str]
    blank: int

    def plain(self) -> dict[str, Any]:
        return {
            "accepted": len(self.accepted),
            "unknown": self.unknown[:50],
            "broken": self.broken[:50],
            "same_as_original": self.same_as_original[:50],
            "changed_original": self.changed_original[:50],
            "blank": self.blank,
        }


def read_workbook(data: bytes, keys: list[Key]) -> ImportResult:
    """Read a returned translator sheet against the current survey text.

    Rows whose pipes or loop variables differ from the original are refused (as Decipher's
    own import does). A row whose ``Primary Language`` no longer matches the survey is
    accepted against the text it was made from, so it reads as outdated until it is
    translated again.

    Args:
        data: XLSX bytes.
        keys: The survey's translation keys.

    Returns:
        Accepted translations by key, and what was refused or looks wrong.
    """
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any unreadable file is one clear error
        raise ValueError("The file is not an Excel workbook (.xlsx).") from exc
    sheet = book.worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    header = [str(cell or "").strip().lower() for cell in next(rows, ())]
    try:
        key_at = header.index("resource")
        original_at = next(
            i for i, name in enumerate(header) if name.startswith("primary language")
        )
        text_at = header.index("translation")
    except (ValueError, StopIteration) as exc:
        raise ValueError(
            "The first row must have the columns Resource, Primary Language and Translation."
        ) from exc
    by_key = {key.key: key for key in keys}
    result = ImportResult({}, [], [], [], [], 0)
    for row in rows:
        if not row or row[key_at] in (None, ""):
            continue
        key = str(row[key_at]).strip()
        original = " ".join(str(row[original_at] or "").split())
        text = str(row[text_at] or "").strip() if len(row) > text_at else ""
        if not text:
            result.blank += 1
            continue
        found = by_key.get(key)
        if found is None:
            result.unknown.append(key)
            continue
        if placeholders(text) != placeholders(original or found.original):
            result.broken.append(key)
            continue
        if original and original != found.original:
            result.changed_original.append(key)
        if text == found.original and len(text) > 3:
            result.same_as_original.append(key)
        result.accepted[key] = {"text": text, "original": original or found.original}
    return result


__all__ = [
    "HEADER",
    "ImportResult",
    "Key",
    "LanguageReport",
    "RTL_LANGUAGES",
    "apply_languages",
    "decipher_languages",
    "export_workbook",
    "keys_of_xml",
    "language_file",
    "placeholders",
    "read_workbook",
    "report",
    "translation_keys",
]
