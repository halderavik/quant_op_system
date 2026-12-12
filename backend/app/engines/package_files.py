"""Recognise the files of a questionnaire package and read the clarification log and media.

A package is what a client sends with a complex questionnaire: the quota file, a
clarification log (a sheet of questions and agreed answers), email instructions and a
zip of images and videos. Files are recognised by what they hold, not by their names.
"""

from __future__ import annotations

import html
import re
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PurePosixPath

from app.schemas.decipher import QuotaSheet
from app.schemas.package import Clarification

_QUESTION_HEADERS = ("question", "q#", "qno", "q no", "question no", "variable")
_ITEM_HEADERS = ("item", "issue", "query", "comment", "clarification", "description", "note")
_ANSWER_HEADERS = ("follow", "resolution", "response", "answer", "reply", "client", "decision")
_SKIP_HEADERS = ("date", "urgency", "priority", "status", "owner", "raised")
_ID = re.compile(r"\b([A-Za-z]{1,4}\d{1,3}[A-Za-z]?(?:_\d+)?)\b")
_QUESTION_LINE = re.compile(r"^\s*(?:[A-Z]{1,3}\d{1,3}[a-z]?)[.):\s]", re.MULTILINE)
_MEDIA_NOUN = re.compile(
    r"\b(image|images|picture|photo|video|videos|clip|ad|ads|advert|advertisement|creative|"
    r"creatives|logo|logos|stimulus|stimuli|concept board|mp4|jpg|jpeg|png|gif|audio)\b",
    re.IGNORECASE,
)
_SHOW_VERB = re.compile(r"\b(show|display|insert|play|view|watch|see|shown)\b", re.IGNORECASE)
_VIDEO_WORDS = re.compile(r"\b(video|videos|clip|mp4)\b", re.IGNORECASE)
_STOP = {"final", "copy", "img", "image", "photo", "pic", "file", "the", "and", "for", "new", "v1"}
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "svg"}
AUDIO_EXTENSIONS = {"mp3"}
VIDEO_EXTENSIONS = {"mp4", "webm", "mov", "avi", "mkv", "m4v", "wmv"}
MAX_ZIP_FILES = 200
MAX_ZIP_BYTES = 200 * 1024 * 1024


def clarification_header(sheet: QuotaSheet) -> tuple[int, dict[str, int]] | None:
    """Where a clarification log's header row is, and which column holds what.

    Returns:
        The header row index and columns (question, item, answers as answer0...), or
        None when the sheet is not a clarification log.
    """
    for index, row in enumerate(sheet.rows[:20]):
        cells = [str(value or "").strip().lower() for value in row]
        question = next(
            (place for place, cell in enumerate(cells) if cell in _QUESTION_HEADERS), None
        )
        item = next(
            (
                place
                for place, cell in enumerate(cells)
                if place != question and any(cell.startswith(word) for word in _ITEM_HEADERS)
            ),
            None,
        )
        if question is None or item is None:
            continue
        columns = {"question": question, "item": item}
        answers = [
            place
            for place, cell in enumerate(cells)
            if place not in {question, item}
            and cell
            and any(word in cell for word in _ANSWER_HEADERS)
            and not any(cell.startswith(word) for word in _SKIP_HEADERS)
        ]
        for number, place in enumerate(answers):
            columns[f"answer{number}"] = place
        return index, columns
    return None


def is_clarification_log(sheets: list[QuotaSheet]) -> bool:
    """Whether any sheet has a question and an item column."""
    return any(clarification_header(sheet) for sheet in sheets)


def read_clarifications(sheets: list[QuotaSheet], question_ids: list[str]) -> list[Clarification]:
    """Each row of the log as a proposed change, tied to its questions.

    Args:
        sheets: The workbook's sheets.
        question_ids: The questionnaire's question and variable ids, to tie rows to.

    Returns:
        One clarification per row with an item, in the log's order.
    """
    known = {item.lower(): item for item in question_ids}
    found: list[Clarification] = []
    for sheet in sheets:
        header = clarification_header(sheet)
        if header is None:
            continue
        start, columns = header
        answer_columns = [
            place for key, place in sorted(columns.items()) if key.startswith("answer")
        ]
        for row in sheet.rows[start + 1 :]:
            cells = [_clean(value) for value in row]

            def at(place: int, cells: list[str] = cells) -> str:
                return cells[place] if place < len(cells) else ""

            item = at(columns["item"])
            if not item:
                continue
            topic = at(columns["question"]) or "General"
            answers = [at(place) for place in answer_columns if at(place)]
            ids = _question_ids(topic, known)
            resolution = " / ".join(answers)
            change = f"{topic}: {item}" if topic.lower() != "general" else item
            if resolution:
                change += f" Agreed: {resolution}"
            found.append(
                Clarification(
                    id=f"C{len(found) + 1}",
                    topic=topic,
                    question_ids=ids,
                    item=item,
                    resolution=resolution,
                    change=change,
                )
            )
    return found


def _question_ids(topic: str, known: dict[str, str]) -> list[str]:
    """Question ids a topic cell names ("Q12a/Q12b", "S3", "Q26 - Q27")."""
    ids: list[str] = []
    for match in _ID.findall(topic):
        real = known.get(match.lower())
        if real and real not in ids:
            ids.append(real)
    return ids


def _clean(value: object) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value)).replace("�", "'")
    return " ".join(text.split())


def looks_like_questionnaire(text: str) -> bool:
    """A document with many numbered question lines (S1., Q3a), not an email or note."""
    return len(_QUESTION_LINE.findall(text)) >= 8


# Media.


@dataclass
class ZipMedia:
    """One file from a media zip."""

    name: str
    data: bytes
    extension: str


@dataclass
class MediaMatch:
    """Where the files of a media zip go, and what is still missing."""

    # File name to question id.
    placed: dict[str, str] = field(default_factory=dict)
    # File name to the answer code it shows beside, when its name is that answer's label.
    answers: dict[str, str] = field(default_factory=dict)
    # File name to the loop item code it is the creative for (placed on the loop's question).
    loop_items: dict[str, str] = field(default_factory=dict)
    # Loop items no file was found for, when the loop got some: (question id, code, label).
    loop_missing: list[tuple[str, str, str]] = field(default_factory=list)
    # Files no question refers to clearly enough.
    unplaced: list[str] = field(default_factory=list)
    # Questions that show media no file was found for, with the kind expected.
    missing: list[tuple[str, str]] = field(default_factory=list)


def read_media_zip(data: bytes) -> tuple[list[ZipMedia], list[str]]:
    """The image, audio and video files in a zip, and the names it skipped.

    Folders, hidden files and other types are skipped; nothing is extracted to disk.
    """
    files: list[ZipMedia] = []
    skipped: list[str] = []
    total = 0
    with zipfile.ZipFile(BytesIO(data)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            path = PurePosixPath(info.filename.replace("\\", "/"))
            if any(part.startswith((".", "__MACOSX")) for part in path.parts):
                continue
            extension = path.suffix.lower().lstrip(".")
            if extension not in IMAGE_EXTENSIONS | AUDIO_EXTENSIONS | VIDEO_EXTENSIONS:
                skipped.append(path.name)
                continue
            if len(files) >= MAX_ZIP_FILES:
                skipped.append(path.name)
                continue
            total += info.file_size
            if total > MAX_ZIP_BYTES:
                skipped.append(path.name)
                continue
            files.append(ZipMedia(name=path.name, data=archive.read(info), extension=extension))
    return files, skipped


def media_references(document: object) -> dict[str, tuple[str, str]]:
    """Questions whose wording or notes say to show media, with that text and its kind."""
    found: dict[str, tuple[str, str]] = {}
    for question in getattr(document, "questions", []):
        parts = [
            question.text,
            question.instruction or "",
            *question.programmer_notes,
            *question.notes,
        ]
        for part in parts:
            if part and _shows_media(part):
                kind = "video" if _VIDEO_WORDS.search(part) else "image"
                found[question.id] = (" ".join(parts), kind)
                break
    return found


def _shows_media(text: str) -> bool:
    """Whether a note says to show media ("SHOW AD"), not to hold it back ("SHOW NO IMAGES")."""
    if not _SHOW_VERB.search(text):
        return False
    for match in _MEDIA_NOUN.finditer(text):
        before = text[max(0, match.start() - 30) : match.start()].lower()
        if not re.search(r"\b(no|not|without|never)\b", before):
            return True
    return False


def match_media(files: list[ZipMedia], document: object) -> MediaMatch:
    """Match each file to the question that refers to it, by name.

    A file goes to a question when its name is written there, or when more of its name's
    words appear in that question's text and notes than in any other. Ties and files with
    no matching words stay unplaced for the researcher to place.
    """
    references = media_references(document)
    texts = {
        question.id: " ".join(
            [
                question.text,
                question.instruction or "",
                *question.programmer_notes,
                *question.notes,
            ]
        ).lower()
        for question in getattr(document, "questions", [])
    }
    result = MediaMatch()
    loops = _loops(document)
    for item in files:
        stem = PurePosixPath(item.name).stem
        named = [qid for qid, text in texts.items() if item.name.lower() in text]
        if len(named) == 1:
            result.placed[item.name] = named[0]
            continue
        looped = _loop_item_for(stem, loops, references)
        if looped is not None:
            result.placed[item.name], result.loop_items[item.name] = looped
            continue
        words = {
            word
            for word in re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", stem).lower())
            if len(word) >= 3 and word not in _STOP
        }
        if not words:
            looped = _loop_item_for(stem, loops, references, weakest=1)
            if looped is not None:
                result.placed[item.name], result.loop_items[item.name] = looped
            else:
                result.unplaced.append(item.name)
            continue
        scores = {
            qid: sum(1 for word in words if re.search(rf"\b{re.escape(word)}", text))
            for qid, text in texts.items()
        }
        best = max(scores.values(), default=0)
        leaders = [qid for qid, score in scores.items() if score == best]
        # Reason: prefer a question that says to show media when several score the same.
        if len(leaders) > 1:
            shown = [qid for qid in leaders if qid in references]
            leaders = shown if len(shown) == 1 else leaders
        if best >= 1 and len(leaders) == 1:
            result.placed[item.name] = leaders[0]
            continue
        # Reason: one shared word ("parchment") is enough for a loop item when no question
        # claims the file.
        looped = _loop_item_for(stem, loops, references, weakest=1)
        if looped is not None:
            result.placed[item.name], result.loop_items[item.name] = looped
            continue
        answer = _answer_for(words, document)
        if answer is not None:
            result.placed[item.name], result.answers[item.name] = answer
        else:
            result.unplaced.append(item.name)
    matched = {(result.placed[name], code) for name, code in result.loop_items.items()}
    for qid, items in loops.items():
        if any(found_qid == qid for found_qid, _ in matched):
            result.loop_missing.extend(
                (qid, code, label) for code, label in items if (qid, code) not in matched
            )
    covered = set(result.placed.values())
    for qid, (_, kind) in references.items():
        if qid not in covered:
            result.missing.append((qid, kind))
    return result


def loop_items(document: object, question: object) -> list[tuple[str, str]]:
    """The items of the loop a question starts, as (code, label).

    Its own list, else the answers of the question it loops over, else the values of the
    hidden variable it loops over, else a loop question's own options.
    """
    spec = getattr(question, "programming", None)
    loop = spec.loop if spec is not None else None
    if loop is None:
        return []
    if loop.items:
        return [(str(item.code), item.label) for item in loop.items]
    for source in getattr(document, "questions", []):
        if source.id == loop.source:
            return [(str(option.code), option.label) for option in source.options]
    for variable in getattr(document, "derived_variables", []):
        if variable.id == loop.source:
            return [(str(value.code), value.label) for value in variable.values]
    if getattr(question, "type", "") == "loop":
        return [(str(option.code), option.label) for option in question.options]
    return []


def _loops(document: object) -> dict[str, list[tuple[str, str]]]:
    """Loop items by the question that starts the loop."""
    found = {}
    for question in getattr(document, "questions", []):
        items = loop_items(document, question)
        if items:
            found[question.id] = items
    return found


def _parts(text: str) -> set[str]:
    """Letter runs and numbers, with camel case split and "51s" read as 51 and s."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower()
    return set(re.findall(r"[a-z]+|\d+", text))


def _tokens(text: str) -> set[str]:
    """Words of 3+ letters (not filler) and numbers."""
    return {
        token
        for token in _parts(text)
        if token.isdigit() or (len(token) >= 3 and token not in _STOP)
    }


def _loop_item_for(
    stem: str, loops: dict[str, list[tuple[str, str]]], references: dict, weakest: int = 2
) -> tuple[str, str] | None:
    """The one loop item a file name points to: (loop question id, item code).

    An item scores the words and numbers its label shares with the file name, plus one when
    the name has every part of its code ("4a" in "video_4a"). It needs ``weakest`` shared
    (one is enough on a loop that says to show media) and no other item as high; ties stay
    for the researcher.
    """
    words, parts = _tokens(stem), _parts(stem)
    scores: list[tuple[int, str, str]] = []
    for qid, items in loops.items():
        for code, label in items:
            shared = len(words & _tokens(label))
            code_parts = _parts(code)
            if code_parts and code_parts <= parts:
                shared += 1
            if shared:
                scores.append((shared, qid, code))
    if not scores:
        return None
    best = max(score for score, _, _ in scores)
    leaders = [(qid, code) for score, qid, code in scores if score == best]
    if len(leaders) != 1:
        return None
    qid, code = leaders[0]
    if best >= weakest or qid in references:
        return qid, code
    return None


def _answer_for(words: set[str], document: object) -> tuple[str, str] | None:
    """The one answer whose label has every word of a file name (a brand logo, a pack)."""
    found: list[tuple[str, str]] = []
    for question in getattr(document, "questions", []):
        for option in question.options:
            label = set(re.findall(r"[a-z]+", option.label.lower()))
            if words <= label:
                found.append((question.id, str(option.code)))
    return found[0] if len(found) == 1 else None


def placeholder_svg(title: str, detail: str = "") -> bytes:
    """A labelled grey placeholder image ("AD CREATIVE NOT YET SUPPLIED")."""
    title = html.escape(title[:60])
    detail = html.escape(detail[:80])
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">'
        '<rect width="640" height="360" fill="#e5e7eb" stroke="#9ca3af" stroke-width="4"/>'
        '<text x="320" y="170" font-family="Arial, sans-serif" font-size="28" '
        f'font-weight="bold" fill="#374151" text-anchor="middle">{title}</text>'
        '<text x="320" y="215" font-family="Arial, sans-serif" font-size="18" '
        f'fill="#4b5563" text-anchor="middle">{detail}</text>'
        "</svg>"
    ).encode("utf-8")


_ZIP_KEY = re.compile(r"^\d{3,5}$")
_ZIP_HEADER = re.compile(r"\b(zip|postal|postcode)\b", re.I)


def zip_table(sheets: list) -> tuple[list[str], list[list[str]]] | None:
    """A ZIP code table: the value columns' headers, and rows of ZIP then values.

    A sheet qualifies when its first column is headed ZIP (or postal code) or holds
    3- to 5-digit numbers in at least 9 of 10 rows, with at least one value column and
    ten rows. A ZIP stored as a number loses its leading zeros, so keys are padded to 5.

    Args:
        sheets: Workbook sheets (``QuotaSheet``: name and rows).

    Returns:
        (headers, rows) or None.
    """
    for sheet in sheets:
        rows = [
            [str(cell).strip() if cell is not None else "" for cell in row] for row in sheet.rows
        ]
        rows = [row for row in rows if any(row)]
        if len(rows) < 11 or len(rows[0]) < 2:
            continue
        header, body = rows[0], rows[1:]
        keys = [_zip_text(row[0]) for row in body if row]
        numeric = sum(1 for key in keys if _ZIP_KEY.match(key))
        if not (_ZIP_HEADER.search(header[0]) or numeric >= 0.9 * len(body)):
            continue
        width = max(len(row) for row in body)
        headers = [
            (header[index] if index < len(header) and header[index] else f"Column {index + 1}")
            for index in range(1, width)
        ]
        table = [
            [
                _zip_text(row[0]).zfill(5),
                *[(row[i] if i < len(row) else "") for i in range(1, width)],
            ]
            for row in body
            if row and _ZIP_KEY.match(_zip_text(row[0]))
        ]
        return headers, table
    return None


def _zip_text(value: str) -> str:
    """A ZIP as typed: "501.0" (read as a number) is 501."""
    text = value.strip()
    return text[:-2] if text.endswith(".0") else text
