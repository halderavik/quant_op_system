"""Check a new build against the survey that is already collecting data, and repair what breaks.

Once a survey has respondents, some edits corrupt the data already collected: a question or
answer label removed or renamed, a code reused for a different answer, a type changed. Others
change what new respondents see and belong in a change log for the client. The rest are safe.

``check_live_edit`` sorts the changes; ``repair`` applies the safe fixes a survey programmer
would: a removed question or answer is kept, switched off with ``cond="0"``, so its data stays;
a renamed question keeps its old label (references follow); a changed value goes back to the
stored one. A code that now means a different answer cannot be repaired here: it needs a new
code in the questionnaire.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from typing import Any, Literal

import app.engines.decipher_markup  # noqa: F401 - registers Decipher's XML prefixes
from app.engines.decipher_virtual import is_virtual

QUESTION_TAGS = {"radio", "checkbox", "number", "float", "text", "textarea", "select"}
_PARTS = ("row", "col", "choice")
_SAME_MEANING = 0.6
_RENAMED = 0.8

Level = Literal["block", "warn", "safe"]


@dataclass
class Change:
    """One difference between the live survey and the new build."""

    level: Level
    kind: str
    label: str
    message: str
    repair: str = ""


@dataclass
class EditReport:
    """The changes, by how much they matter to data already collected."""

    changes: list[Change] = field(default_factory=list)

    @property
    def blocked(self) -> list[Change]:
        return [change for change in self.changes if change.level == "block"]

    @property
    def unrepairable(self) -> list[Change]:
        return [change for change in self.blocked if not change.repair]

    def plain(self) -> dict[str, Any]:
        return {
            "block": [asdict(c) for c in self.changes if c.level == "block"],
            "warn": [asdict(c) for c in self.changes if c.level == "warn"],
            "safe": [asdict(c) for c in self.changes if c.level == "safe"],
            "change_log": change_log(self),
        }


def _root(xml: str) -> ET.Element:
    body = xml.split("?>", 1)[1] if xml.lstrip().startswith("<?xml") else xml
    return ET.fromstring(body)


def _text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _questions(root: ET.Element) -> dict[str, ET.Element]:
    return {
        node.get("label") or "": node
        for node in root.iter()
        if node.tag in QUESTION_TAGS and node.get("label")
    }


def _hidden(node: ET.Element) -> bool:
    return is_virtual(node) or "execute" in (node.get("where") or "")


def _title(node: ET.Element) -> str:
    return _text(node.find("title")) or node.get("title") or ""


def _similar(one: str, two: str) -> float:
    return SequenceMatcher(None, one.lower(), two.lower()).ratio()


def _parts(node: ET.Element, tag: str) -> dict[str, ET.Element]:
    return {part.get("label") or "": part for part in node.findall(tag) if part.get("label")}


def check_live_edit(live_xml: str, new_xml: str) -> EditReport:
    """Sort the differences between the live survey and the new build.

    Args:
        live_xml: The survey.xml Decipher is running.
        new_xml: The build about to be uploaded.

    Returns:
        Changes that break data (block), change the experience (warn), or are safe.
    """
    live_root, new_root = _root(live_xml), _root(new_xml)
    live, new = _questions(live_root), _questions(new_root)
    report = EditReport()
    add = report.changes.append
    renamed = renames(live, new)
    order = list(new)
    last_live = max((order.index(label) for label in live if label in new), default=-1)
    for label, node in live.items():
        if label in new:
            continue
        if label in renamed:
            add(
                Change(
                    "block",
                    "renamed",
                    label,
                    f"{label} is now called {renamed[label]}; its data would start again "
                    "under the new name.",
                    f"keep the label {label} with the new wording",
                )
            )
            continue
        if is_virtual(node):
            add(
                Change(
                    "warn",
                    "virtual_removed",
                    label,
                    f"{label} (virtual) was removed; it no longer appears in data downloads.",
                )
            )
            continue
        add(
            Change(
                "block",
                "question_removed",
                label,
                f"{label} was removed; the answers already collected for it would be lost.",
                f'keep {label}, switched off (cond="0")',
            )
        )
    for label, node in new.items():
        if label in live or label in renamed.values():
            continue
        if is_virtual(node):
            add(Change("safe", "virtual_added", label, f"{label} is a new virtual question."))
        elif _hidden(node) and order.index(label) > last_live:
            add(
                Change(
                    "safe", "hidden_added", label, f"{label} is a new hidden variable at the end."
                )
            )
        else:
            add(
                Change(
                    "warn",
                    "question_added",
                    label,
                    f"{label} is new: respondents from now on answer it; earlier ones have no answer.",
                )
            )
    for label, before in live.items():
        after = new[label] if label in new else new.get(renamed.get(label, ""))
        if after is None:
            continue
        _compare(label, before, after, add)
    _compare_loops(live_root, new_root, add)
    _compare_quotas(live_root, new_root, add)
    if _styles(live_root) != _styles(new_root):
        add(Change("safe", "style", "survey", "The survey's styles or CSS changed."))
    return report


def _compare(label: str, before: ET.Element, after: ET.Element, add: Any) -> None:
    if before.tag != after.tag:
        add(
            Change(
                "block",
                "type_changed",
                label,
                f"{label} changed from {before.tag} to {after.tag}; its stored data no longer fits.",
            )
        )
        return
    if _title(before) != _title(after):
        add(Change("warn", "wording", label, f"{label}'s wording changed."))
    if (before.get("cond") or "") != (after.get("cond") or ""):
        add(Change("warn", "condition", label, f"{label} is now shown to a different group."))
    for tag in _PARTS:
        old, current = _parts(before, tag), _parts(after, tag)
        if not old and not current:
            continue
        name = {"row": "answer", "col": "column", "choice": "choice"}[tag]
        for part_label, part in old.items():
            moved = current.get(part_label)
            if moved is None:
                add(
                    Change(
                        "block",
                        f"{tag}_removed",
                        f"{label}.{part_label}",
                        f"{label} lost {name} {part_label} ({_text(part)[:60]}); its data would be lost.",
                        f'keep {label}.{part_label}, hidden (cond="0")',
                    )
                )
                continue
            if (part.get("value") or "") != (moved.get("value") or "") and part.get("value"):
                add(
                    Change(
                        "block",
                        f"{tag}_value",
                        f"{label}.{part_label}",
                        f"{label}.{part_label} is stored as {moved.get('value') or 'its position'} "
                        f"instead of {part.get('value')}; earlier and later data would not match.",
                        f"store {label}.{part_label} as {part.get('value')} again",
                    )
                )
            old_text, new_text = _text(part), _text(moved)
            if old_text != new_text:
                if _similar(old_text, new_text) < _SAME_MEANING and "${" not in old_text + new_text:
                    add(
                        Change(
                            "block",
                            f"{tag}_meaning",
                            f"{label}.{part_label}",
                            f"{label}.{part_label} now means '{new_text[:60]}' instead of "
                            f"'{old_text[:60]}'; give the new answer a new code in the questionnaire.",
                        )
                    )
                else:
                    add(
                        Change(
                            "warn",
                            "wording",
                            f"{label}.{part_label}",
                            f"{label}.{part_label}'s wording changed.",
                        )
                    )
            if (part.get("cond") or "") != (moved.get("cond") or ""):
                add(
                    Change(
                        "warn",
                        "condition",
                        f"{label}.{part_label}",
                        f"{label}.{part_label} is shown to a different group.",
                    )
                )
        added = [key for key in current if key not in old]
        for position, part_label in enumerate(current):
            if part_label not in added:
                continue
            at_end = all(key in added for key in list(current)[position:])
            add(
                Change(
                    "safe" if at_end else "warn",
                    f"{tag}_added",
                    f"{label}.{part_label}",
                    f"{label} has a new {name} {part_label} ({_text(current[part_label])[:60]})"
                    + ("." if at_end else ", placed among the earlier ones."),
                )
            )


def _compare_loops(live_root: ET.Element, new_root: ET.Element, add: Any) -> None:
    def loops(root: ET.Element) -> dict[str, list[str]]:
        return {
            loop.get("label") or "": [row.get("label") or "" for row in loop.iter("looprow")]
            for loop in root.iter("loop")
            if loop.get("label")
        }

    old, current = loops(live_root), loops(new_root)
    for label, rows in old.items():
        missing = [row for row in rows if row not in current.get(label, [])]
        if label not in current or missing:
            add(
                Change(
                    "block",
                    "loop_changed",
                    label,
                    f"Loop {label} lost iterations {', '.join(missing) or 'all'}; their data would be lost.",
                )
            )


def _compare_quotas(live_root: ET.Element, new_root: ET.Element, add: Any) -> None:
    def sheets(root: ET.Element) -> set[str]:
        return {quota.get("sheet") or "" for quota in root.iter("quota")}

    for sheet in sorted(sheets(live_root) - sheets(new_root)):
        add(
            Change(
                "block",
                "quota_removed",
                sheet,
                f"Quota sheet {sheet} is no longer checked; its counts stop.",
            )
        )


def _styles(root: ET.Element) -> list[str]:
    return [_text(style) + (style.get("name") or "") for style in root.iter("style")]


def renames(live: dict[str, ET.Element], new: dict[str, ET.Element]) -> dict[str, str]:
    """Old label to new label, when one question clearly took another name."""
    gone = [label for label in live if label not in new]
    fresh = [label for label in new if label not in live]
    found: dict[str, str] = {}
    for old in gone:
        matches = [
            label
            for label in fresh
            if new[label].tag == live[old].tag
            and _title(live[old])
            and _similar(_title(live[old]), _title(new[label])) >= _RENAMED
        ]
        if len(matches) == 1 and matches[0] not in found.values():
            found[old] = matches[0]
    return found


def repair(live_xml: str, new_xml: str) -> tuple[str, list[str]]:
    """Apply the repairs for changes that would break data already collected.

    Args:
        live_xml: The survey.xml Decipher is running.
        new_xml: The build about to be uploaded.

    Returns:
        The repaired XML and what was done.

    Raises:
        ValueError: The build plays media from CDATA, which re-writing the XML would break.
    """
    if "<![CDATA[" in new_xml:
        raise ValueError(
            "This build plays media from CDATA, which the repair cannot keep; fix the "
            "questionnaire instead, or upload with the changes overridden."
        )
    head = new_xml.split("?>", 1)[0] + "?>\n" if new_xml.lstrip().startswith("<?xml") else ""
    live_root, new_root = _root(live_xml), _root(new_xml)
    live, new = _questions(live_root), _questions(new_root)
    done: list[str] = []
    renamed = renames(live, new)
    for old, label in renamed.items():
        _rename(new_root, label, old)
        done.append(f"Kept the label {old} (the build called it {label}).")
    new = _questions(new_root)
    parents = {child: parent for parent in new_root.iter() for child in parent}
    for label, node in live.items():
        if label in new:
            _repair_parts(label, node, new[label], done)
            continue
        if is_virtual(node):
            continue
        kept = _copy(node)
        kept.set("cond", "0")
        _place(new_root, parents, live_root, label, kept)
        done.append(f"Kept {label} in the survey, switched off, so its data stays.")
    ET.indent(new_root, space="  ")
    return head + ET.tostring(new_root, encoding="unicode"), done


def _repair_parts(label: str, before: ET.Element, after: ET.Element, done: list[str]) -> None:
    if before.tag != after.tag:
        return
    for tag in _PARTS:
        old, current = _parts(before, tag), _parts(after, tag)
        for part_label, part in old.items():
            moved = current.get(part_label)
            if moved is None:
                kept = _copy(part)
                kept.set("cond", "0")
                siblings = list(after)
                last = max(
                    (index for index, child in enumerate(siblings) if child.tag == tag),
                    default=len(siblings) - 1,
                )
                after.insert(last + 1, kept)
                done.append(f"Kept {label}.{part_label}, hidden, so its data stays.")
            elif part.get("value") and (moved.get("value") or "") != part.get("value"):
                moved.set("value", part.get("value") or "")
                done.append(f"{label}.{part_label} is stored as {part.get('value')} again.")


def _copy(element: ET.Element) -> ET.Element:
    return ET.fromstring(ET.tostring(element))


def _place(
    new_root: ET.Element,
    parents: dict[ET.Element, ET.Element],
    live_root: ET.Element,
    label: str,
    kept: ET.Element,
) -> None:
    """Put a kept question after the nearest question that precedes it in the live survey."""
    new = _questions(new_root)
    order = list(_questions(live_root))
    for earlier in reversed(order[: order.index(label)]):
        anchor = new.get(earlier)
        parent = parents.get(anchor) if anchor is not None else None
        if parent is not None:
            parent.insert(list(parent).index(anchor) + 1, kept)
            return
    new_root.append(kept)


def _rename(root: ET.Element, current: str, wanted: str) -> None:
    pattern = re.compile(rf"(?<![\w.]){re.escape(current)}(?![\w])")
    for element in root.iter():
        if element.tag is ET.Comment:
            continue
        for key, value in list(element.attrib.items()):
            if key == "label" and value == current:
                element.set(key, wanted)
            elif key != "label" and pattern.search(value):
                element.set(key, pattern.sub(wanted, value))
        if element.text and pattern.search(element.text):
            element.text = pattern.sub(wanted, element.text)


def change_log(report: EditReport) -> str:
    """What changes for respondents, written for the client."""
    lines = [f"- {change.message}" for change in report.changes if change.level == "warn"]
    if not lines:
        return "Nothing changes for respondents."
    return "Changes for respondents from this update:\n" + "\n".join(lines)


def live_state(live_xml: str) -> str:
    """The deployed survey's state (testing, live, closed); empty when the XML cannot be read."""
    try:
        return (_root(live_xml).get("state") or "").strip()
    except ET.ParseError:
        return ""


def keep_state(new_xml: str, state: str) -> str:
    """The build with the live survey's state, so an update never puts a live survey back in testing."""
    if not state:
        return new_xml
    return re.sub(r'(<survey\b[^>]*?\bstate=")[^"]*(")', rf"\g<1>{state}\g<2>", new_xml, count=1)


__all__ = [
    "Change",
    "EditReport",
    "change_log",
    "check_live_edit",
    "keep_state",
    "live_state",
    "renames",
    "repair",
]
