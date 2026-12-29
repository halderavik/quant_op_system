"""House standards a scripting reviewer checks in a Decipher survey, read from the XML.

These are the problems reviewers raised on generated surveys (P#16126 and the SP study)
that the logic test does not see, because they are about how Decipher runs and shows the
survey rather than about who is asked what:

* a hidden question on the same page as a visible one: QA testers see it unfilled and
  submit it blank, and code on that page cannot read it yet;
* code that reads a question on the page that defines it, or fills a hidden question
  before the survey reaches it; Decipher refuses both ("Data reference to X which does
  not have data yet");
* some answers of a list in a ``<group>`` and others in none; Decipher refuses it;
* formatting written as text (``&lt;b&gt;``) instead of markup, and respondent
  instructions that are not in italics;
* placeholders left in respondent text ([INSERT ...], [BRAND]);
* images the survey shows but whose files were never supplied;
* attributes that only restate Decipher's defaults (``optional="0"``, ``atleast="1"``)
  and resources for short labels.

Quota wiring is checked by ``decipher_quota.quota_wiring_issues``.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

QUESTION_TAGS = {"radio", "checkbox", "select", "number", "float", "text", "textarea", "html"}
_ITEM_TAGS = {"row", "col", "choice"}
_PLACEHOLDER = re.compile(
    r"\[(?:INSERT|PIPE(?!:)|BRAND|PRODUCT|CATEGORY|RETAILER)\b[^\]]*\]|\bPIPE IN\b", re.IGNORECASE
)
_ESCAPED_TAG = re.compile(r"</?(?:b|i|u|em|strong|br)\s*/?>", re.IGNORECASE)
_ROW_COND = re.compile(
    r"^(?:row\.label in \[(?P<always>[^\]]*)\] or )?\(?(?P<source>\w+)\[row\](?:\.\w+)?\)?"
)
# A dict or set inside ${...}: Decipher ends the expression at its first "}".
_BRACE_IN_PIPE = re.compile(r"\$\{[^{}]*\{")
_REL = re.compile(r"\[rel\s+([^\]\[]+?)\]")


@dataclass
class Finding:
    """One standards problem.

    ``blocker`` is True when Decipher refuses the survey or a respondent would see it
    broken; otherwise it is a house-style point a reviewer would raise.
    """

    check: str
    label: str
    message: str
    blocker: bool = False


def _hidden(element: ET.Element) -> bool:
    return element.tag in QUESTION_TAGS and "execute" in (element.get("where") or "")


def _flow(container: ET.Element) -> list[ET.Element]:
    """Elements in survey order, with blocks and loop bodies opened up."""
    out: list[ET.Element] = []
    for child in container:
        if not isinstance(child.tag, str):
            continue
        if child.tag in {"block", "loop"}:
            out.extend(_flow(child))
        elif child.tag not in {"looprow"}:
            out.append(child)
    return out


def _reads(code: str, name: str) -> bool:
    """True when the code reads the question's answers rather than only setting them."""
    code = re.sub(rf"\b{re.escape(name)}(?:\.\w+|\.attr\([^)]*\)|\[[^\]]*\])*\.val\s*=(?!=)", " ", code)
    code = re.sub(
        rf"\b{re.escape(name)}(?:\.\w+|\.attr\([^)]*\)|\.rows\[[^\]]*\])*\.index\b", " ", code
    )
    # Reason: Decipher refuses the data references it can see (S3a.any, HV.r2, X.val);
    # a read through .attr('r%d' % k), .rows or the bare object is only resolved when the
    # code runs, after the values are set, and is accepted (checked live on P#16126).
    pattern = rf"(?<![\w.]){re.escape(name)}\.(?:any|count|selected|ival|val|r\d+|c\d+|ch\d+)\b"
    return re.search(pattern, code) is not None


def _writes(code: str, name: str) -> bool:
    return re.search(rf"(?<![\w.]){re.escape(name)}(?:\.\w+|\.attr\([^)]*\)|\[[^\]]*\])*\.val\s*=(?!=)", code) is not None


def page_findings(root: ET.Element) -> list[Finding]:
    """Hidden questions sharing a page, and code reading data it cannot have yet."""
    findings: list[Finding] = []
    defined: set[str] = set()
    page: list[ET.Element] = []
    hidden_names = {
        element.get("label") or ""
        for element in root.iter()
        if isinstance(element.tag, str) and _hidden(element)
    }
    all_questions = {
        element.get("label") or ""
        for element in root.iter()
        if isinstance(element.tag, str) and element.tag in QUESTION_TAGS
    }

    def close_page() -> None:
        hidden = [q.get("label") for q in page if _hidden(q)]
        shown = [q.get("label") for q in page if not _hidden(q) and q.tag != "html"]
        if hidden and shown:
            findings.append(
                Finding(
                    "hidden_on_visible_page",
                    str(hidden[0]),
                    f"Hidden {', '.join(map(str, hidden))} shares a page with {', '.join(map(str, shown))}; "
                    "put a <suspend/> between them so the hidden value is set on its own page.",
                    blocker=True,
                )
            )

    for element in _flow(root):
        if element.tag == "suspend":
            close_page()
            page = []
            continue
        if element.tag in QUESTION_TAGS:
            page.append(element)
            defined.add(element.get("label") or "")
            continue
        if element.tag != "exec" or element.get("when") == "init":
            continue
        code = element.text or ""
        on_page = {q.get("label") or "" for q in page}
        for name in sorted(all_questions):
            if not name or "[" in name:
                continue
            if name in on_page and _reads(code, name):
                findings.append(
                    Finding(
                        "reads_same_page",
                        name,
                        f"Code reads {name} on the page that defines it; Decipher refuses this "
                        f'("Data reference to {name} which does not have data yet"). Add a '
                        "<suspend/> before the code or compute the value without reading it.",
                        blocker=True,
                    )
                )
            elif name in hidden_names and name not in defined and _writes(code, name):
                # Reason: checked live for hidden questions; a visible question may be
                # pre-filled (autopunched) by code just before it.
                findings.append(
                    Finding(
                        "filled_before_defined",
                        name,
                        f"Code sets {name} before the survey reaches it; Decipher refuses this. "
                        "Move the code after the question.",
                        blocker=True,
                    )
                )
    close_page()
    return findings


_PIPE = re.compile(r"\[(?:pipe|loopvar):[^\]]*\]")
_LAST_ROW = re.compile(r"^\s*(other\b|none\b|none of|don.?t know|not sure|prefer not)", re.I)


def _short_items(values: list[str]) -> bool:
    """Loop values that read as item names (bolded when piped), not sentences or asides."""
    shown = [value for value in values if value.strip()]
    return bool(shown) and all(
        len(value) <= 40 and not value.lstrip().startswith(("(", ",")) for value in shown
    )


def _reviewer_style(
    question: ET.Element, label: str, loop_values: dict[str, list[str]]
) -> list[Finding]:
    """House style the scripting reviewers asked for on P#16126 (IYC and SP sheets).

    The generator writes all of these; this catches a hand-edited XML that lost one.
    """
    if question.tag == "html" or question.find("title") is None:
        return []
    found: list[Finding] = []
    comment = question.find("comment")
    words = " ".join("".join(comment.itertext()).split()) if comment is not None else ""
    if not words:
        found.append(
            Finding("instruction_missing", label, f"{label}: no respondent instruction.")
        )
    elif "Please" not in words or not words.endswith((".", "?", ".)")):
        found.append(
            Finding(
                "instruction_wording",
                label,
                f'{label}: the instruction should say "Please" and end with a full stop '
                f'("{words[:60]}").',
            )
        )
    title = question.find("title")
    bold = "".join("".join(b.itertext()) for b in title.iter() if b.tag in ("b", "strong"))
    # Reason: pipes inside ${...} are code, not shown text.
    shown = re.sub(r"\$\{[^}]*\}", " ", "".join(title.itertext()))
    for pipe in _PIPE.findall(shown):
        name = re.sub(r"^\[loopvar:\s*|\]$", "", pipe) if pipe.startswith("[loopvar") else ""
        if name and not _short_items(loop_values.get(name, [])):
            # Reason: a sentence or an "(e.g., ...)" aside piped from a loop is not bolded.
            continue
        if pipe not in bold:
            found.append(
                Finding("pipe_not_bold", label, f"{label}: piped text {pipe} is not bold.")
            )
    if "rows" in (question.get("shuffle") or "") and question.find("group") is None:
        tail: list[ET.Element] = []
        for row in reversed(question.findall("row")):
            if not _LAST_ROW.search("".join(row.itertext())):
                break
            tail.append(row)
        for row in reversed(tail):
            if row.get("randomize") != "0":
                found.append(
                    Finding(
                        "other_not_last",
                        label,
                        f'{label}: "{"".join(row.itertext()).strip()[:40]}" shuffles with the '
                        'list; give it randomize="0" so it stays last.',
                    )
                )
    return found


def _rows_not_in_source(question: ET.Element, row_labels: dict[str, set[str]]) -> list[str]:
    """The question ``rowCond`` reads as ``Q7[row]`` and the rows it lacks; [] when all are there."""
    match = _ROW_COND.match(question.get("rowCond") or "")
    if match is None or match.group("source") not in row_labels:
        return []
    always = set(re.findall(r"'([^']*)'", match.group("always") or ""))
    own = [row.get("label") or "" for row in question.findall("row")]
    missing = [row for row in own if row not in always | row_labels[match.group("source")]]
    return [match.group("source"), *missing] if missing else []


def element_findings(root: ET.Element, static_files: set[str] | None = None) -> list[Finding]:
    """Groups, formatting, placeholders, images and redundant attributes."""
    findings: list[Finding] = []
    loop_values: dict[str, list[str]] = {}
    for var in root.iter("loopvar"):
        loop_values.setdefault(var.get("name") or "", []).append("".join(var.itertext()))
    row_labels = {
        node.get("label") or "": {row.get("label") or "" for row in node.findall("row")}
        for node in root.iter()
        if isinstance(node.tag, str) and node.tag in QUESTION_TAGS and node.find("row") is not None
    }
    for question in root.iter():
        if not isinstance(question.tag, str) or question.tag not in QUESTION_TAGS:
            continue
        label = question.get("label") or ""
        if question.find("group") is not None:
            for tag in _ITEM_TAGS:
                items = question.findall(tag)
                loose = [item.get("label") for item in items if not item.get("groups")]
                if loose and len(loose) != len(items):
                    findings.append(
                        Finding(
                            "partial_groups",
                            label,
                            f"{label}: {', '.join(map(str, loose))} belong to no <group> while other "
                            f"{tag}s do; Decipher refuses this. Give them a group of their own.",
                            blocker=True,
                        )
                    )
        if question.get("optional") == "0":
            findings.append(
                Finding("redundant_attribute", label, f'{label}: optional="0" is Decipher\'s default.')
            )
        if question.tag == "checkbox" and question.get("atleast") == "1":
            findings.append(
                Finding("redundant_attribute", label, f'{label}: atleast="1" is the checkbox default.')
            )
        missing = _rows_not_in_source(question, row_labels)
        if missing:
            findings.append(
                Finding(
                    "row_not_in_source",
                    label,
                    f"{label}: its row condition reads {missing[0]}[row], but {missing[0]} has no "
                    f"{', '.join(missing[1:])}; the survey stops with a fatal error there. Test "
                    "row.label first for rows that are always shown.",
                    blocker=True,
                )
            )
        if any(_BRACE_IN_PIPE.search(text) for text in question.itertext()):
            findings.append(
                Finding(
                    "brace_in_expression",
                    label,
                    f"{label}: a ${{...}} expression has {{ }} inside it; Decipher cuts it at the "
                    "first } and the survey stops with a fatal error. Work it out in an <exec> first.",
                    blocker=True,
                )
            )
        letters = [
            item.get("value") or ""
            for item in question
            if item.tag in _ITEM_TAGS and not re.fullmatch(r"-?\d+(?:\.\d+)?|", item.get("value") or "")
        ]
        if letters:
            findings.append(
                Finding(
                    "value_not_a_number",
                    label,
                    f"{label}: value {letters[0]!r} is not a number; Decipher refuses the survey.",
                    blocker=True,
                )
            )
        if _hidden(question):
            continue
        parts = (
            [question]
            if question.tag == "html"
            else [c for c in question if isinstance(c.tag, str) and c.tag in {"title", "comment", *_ITEM_TAGS}]
        )
        for part in parts:
            text = "".join(part.itertext())
            if _ESCAPED_TAG.search(text):
                findings.append(
                    Finding(
                        "formatting_as_text",
                        label,
                        f"{label}: {part.tag} shows formatting as text ({_ESCAPED_TAG.search(text).group(0)}); "
                        "write it as markup.",
                        blocker=True,
                    )
                )
            if _PLACEHOLDER.search(text):
                findings.append(
                    Finding(
                        "placeholder_text",
                        label,
                        f"{label}: {part.tag} still holds {_PLACEHOLDER.search(text).group(0)}.",
                        blocker=True,
                    )
                )
        findings.extend(_reviewer_style(question, label, loop_values))
        comment = question.find("comment")
        if comment is not None and "".join(comment.itertext()).strip():
            if comment.find("i") is None and comment.find("em") is None:
                findings.append(
                    Finding(
                        "instruction_not_italic",
                        label,
                        f"{label}: the respondent instruction is not in italics.",
                    )
                )
    for element in root.iter():
        if not isinstance(element.tag, str) or element.tag in {"survey", "quota", "exec"}:
            continue
        for attr in ("alt", "title"):
            value = element.get(attr) or ""
            if "[" in value and not re.search(r"\[(?:rel|loopvar|pipe|res)\b", value):
                # Reason: Decipher reads [ ... ] as its own markup; "[Pack image to come]"
                # in an alt text stopped the survey with a fatal error (P#16126).
                findings.append(
                    Finding(
                        "brackets_in_attribute",
                        element.get("label") or element.tag,
                        f"{element.tag} {attr}=\"{value[:60]}\" holds square brackets, which "
                        "Decipher reads as markup; the page fails with a fatal error.",
                        blocker=True,
                    )
                )
        cond = element.get("cond") or ""
        if re.search(r"\[loopvar:\s*\w+\]'\s+in\s+'", cond):
            # Reason: "'[loopvar: label]' in '12'" matches text, so item 1 also matches
            # '12' once a loop passes 9 items (SP review, P#16126). A list is exact.
            findings.append(
                Finding(
                    "loop_condition_as_text",
                    element.get("label") or element.tag,
                    f"cond=\"{cond[:60]}\" tests a loop item against a string; use a list "
                    "such as ('1', '2',).",
                )
            )
    if static_files is not None:
        text = ET.tostring(root, encoding="unicode")
        for name in sorted(set(_REL.findall(text))):
            if "loopvar" in name or "${" in name:
                continue
            if name.strip() not in static_files:
                findings.append(
                    Finding(
                        "missing_image",
                        name.strip(),
                        f"The survey shows {name.strip()}, but no such file is in the survey's "
                        "static files; respondents see a broken image.",
                        blocker=True,
                    )
                )
    return findings


def standards_findings(xml: str, static_files: set[str] | None = None) -> list[Finding]:
    """Every standards problem in a survey XML.

    Args:
        xml: Survey XML.
        static_files: Names of the files uploaded for ``[rel ...]``; None skips the image check.

    Returns:
        Findings, page problems first.
    """
    try:
        root = ET.fromstring(xml.split("?>", 1)[1] if xml.lstrip().startswith("<?xml") else xml)
    except ET.ParseError:
        return []
    return page_findings(root) + element_findings(root, static_files)


__all__ = ["Finding", "element_findings", "page_findings", "standards_findings"]
