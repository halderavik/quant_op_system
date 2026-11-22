"""Find and remove personal details in a respondent dataset before it leaves the team.

Two kinds of column are removed:

* **Direct identifiers** are always removed: email, names, phone, postal address,
  IP address, coordinates, date of birth, government ids.
* **Linkage identifiers** are removed unless the person delivering keeps them on
  purpose: panel and respondent ids, user agents, device fingerprints, tracking
  sessions. They don't name anyone, but they can link a row back to a person.

Open-text answers are kept, with any email address, phone number, IP address or
web address inside them replaced by a marker such as ``[email removed]``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

DIRECT = "direct"
LINKAGE = "linkage"

# (reason, pattern on the variable's name or label, kind)
_COLUMN_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("email address", re.compile(r"e-?mail", re.I), DIRECT),
    (
        "name",
        re.compile(
            r"(?:first|last|full|given|family|sur)[ _-]?name|\bname\b|\bfname\b|\blname\b|respondent name",
            re.I,
        ),
        DIRECT,
    ),
    ("phone number", re.compile(r"phone|mobile|\bcell\b|\btel(?:ephone)?\b", re.I), DIRECT),
    # Reason: checked before postal address, which "ipAddress" would also match.
    ("IP address", re.compile(r"\bip\b|ip[ _-]?addr|ipaddress", re.I), DIRECT),
    (
        "postal address",
        re.compile(r"address|street|\bcity\b|post ?code|postal|zip ?code|\bzip\b", re.I),
        DIRECT,
    ),
    (
        "location coordinates",
        re.compile(r"latitude|longitude|\blat\b|\blon\b|\blng\b|geo ?(?:loc|code)", re.I),
        DIRECT,
    ),
    ("date of birth", re.compile(r"birth ?date|date of birth|\bdob\b", re.I), DIRECT),
    (
        "government id",
        re.compile(
            r"\bssn\b|social security|national insurance|passport|driv(?:er|ing) licen", re.I
        ),
        DIRECT,
    ),
    (
        "panel or respondent id",
        re.compile(
            r"\b(?:uuid|psid|pid|ppid|rid|uid|seid|panelist|panel ?id|member ?id|transaction_id|respondent ?id|prolific_pid|session_id|qos_session|qos_respondent)\b",
            re.I,
        ),
        LINKAGE,
    ),
    (
        "browser or device details",
        re.compile(r"user ?agent|useragent|fingerprint|device ?id|\bua\b", re.I),
        LINKAGE,
    ),
]
# Survey metadata whose names look personal but aren't, kept on purpose.
_KEEP = re.compile(
    r"^(?:record|status|qtime|start_date|vdropout|markers|list|decLang|source)$", re.I
)

_VALUE_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("web address", re.compile(r"https?://\S+|www\.\S+", re.I)),
    (
        "IP address",
        re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:[0-9a-f]{1,4}:){4,7}[0-9a-f]{1,4}\b", re.I),
    ),
    ("phone", re.compile(r"(?<!\w)(?:\+?\d[\s().-]?){9,15}\d(?!\w)")),
]


@dataclass
class ColumnFinding:
    """A column that identifies people."""

    name: str
    label: str
    reason: str
    kind: str


@dataclass
class ScanResult:
    """What a delivery would remove."""

    columns: list[ColumnFinding] = field(default_factory=list)
    # column -> {kind of value: count}
    values: dict[str, dict[str, int]] = field(default_factory=dict)
    examples: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "columns": [vars(item) for item in self.columns],
            "values": self.values,
            "examples": self.examples,
        }


def scan(frame: pd.DataFrame, variables: list[dict[str, Any]]) -> ScanResult:
    """Find identifying columns and personal details inside text answers.

    Args:
        frame: Respondent data.
        variables: Dataset variable metadata (name, label, is_text).

    Returns:
        Columns to remove, and personal details found in the text columns that stay.
    """
    meta = {str(item.get("name")): item for item in variables}
    result = ScanResult()
    flagged: set[str] = set()
    for name in frame.columns:
        item = meta.get(str(name), {})
        label = str(item.get("label") or "")
        if _KEEP.match(str(name)):
            continue
        for reason, pattern, kind in _COLUMN_RULES:
            # Reason: labels such as "Q3: Which brand name comes to mind?" mention
            # "name" without holding one; labels only count for direct rules on text.
            in_name = pattern.search(str(name))
            in_label = pattern.search(label) and _is_text(frame[name], item) and kind == DIRECT
            if in_name or in_label:
                result.columns.append(ColumnFinding(str(name), label, reason, kind))
                flagged.add(str(name))
                break
    for name in frame.columns:
        if str(name) in flagged or not _is_text(frame[name], meta.get(str(name), {})):
            continue
        counts: dict[str, int] = {}
        for value in frame[name].dropna().astype(str):
            for kind, pattern in _VALUE_RULES:
                hits = len(pattern.findall(value))
                if hits:
                    counts[kind] = counts.get(kind, 0) + hits
                    result.examples.setdefault(str(name), _mask(pattern.search(value).group(0)))
        if counts:
            result.values[str(name)] = counts
    return result


def scrub(
    frame: pd.DataFrame, findings: ScanResult, keep_linkage: bool = False
) -> tuple[pd.DataFrame, list[ColumnFinding]]:
    """Remove identifying columns and redact personal details in text answers.

    Args:
        frame: Respondent data.
        findings: Result of ``scan``.
        keep_linkage: Keep panel and respondent ids, user agents and sessions.

    Returns:
        The scrubbed copy, and the columns removed.
    """
    removed = [item for item in findings.columns if item.kind == DIRECT or not keep_linkage]
    clean = frame.drop(columns=[item.name for item in removed])
    for name in findings.values:
        if name in clean.columns:
            clean[name] = clean[name].map(redact)
    return clean, removed


def redact(value: Any) -> Any:
    """Replace emails, web addresses, IP addresses and phone numbers in one answer."""
    if not isinstance(value, str):
        return value
    for kind, pattern in _VALUE_RULES:
        value = pattern.sub(f"[{kind} removed]", value)
    return value


def _is_text(series: pd.Series, item: dict[str, Any]) -> bool:
    return bool(item.get("is_text")) or series.dtype == object


def _mask(text: str) -> str:
    """Show a found value without exposing it: first and last characters only."""
    return text if len(text) <= 4 else f"{text[:2]}…{text[-2:]}"


__all__ = ["DIRECT", "LINKAGE", "ColumnFinding", "ScanResult", "redact", "scan", "scrub"]
