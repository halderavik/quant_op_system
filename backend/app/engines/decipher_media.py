"""Show images, videos and audio in a Decipher survey.

What Decipher accepts, checked on a live survey:

- Files go in the survey's static folder, which takes PNG, JPG, GIF, SVG and MP3 (WebP,
  WAV, OGG, M4A and every video format are refused). The survey refers to a file as
  ``[rel filename]``, which Decipher turns into ``/survey/<path>/<filename>``.
- An image can be a plain ``<img>`` in the title, instruction, row or column.
- ``<video>``, ``<audio>`` and ``<iframe>`` are refused as tags ("Cannot nest
  attribute-tags"), but play when written inside CDATA, so players go in CDATA. Video
  therefore comes from a link: an MP4 or WebM file, YouTube or Vimeo.
"""

import html
import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlparse

from app.engines.decipher_markup import SurveyBuild
from app.schemas.questionnaire import MEDIA_KINDS, QuestionMedia, Questionnaire

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")
_TYPES = {"mp4": "video/mp4", "webm": "video/webm", "mp3": "audio/mpeg", "m4a": "audio/mp4"}
_LINK_KINDS = {
    "image": {"png", "jpg", "jpeg", "gif", "svg", "webp"},
    "video": {"mp4", "webm"},
    "audio": {"mp3", "m4a", "ogg", "wav"},
}
_QUESTION_TAGS = {"radio", "checkbox", "select", "number", "float", "text", "textarea"}
_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
# A marker ElementTree writes as plain text; replaced by the CDATA after serialising.
_TOKEN = "@@MEDIA{}@@"
_TOKEN_RE = re.compile(r"@@MEDIA(\d+)@@")
# A player whose CDATA was escaped by a tool that re-wrote the XML.
_ESCAPED_PLAYER = re.compile(r"&lt;(video|audio|iframe)\b.*?&lt;/\1&gt;", re.S)


def media_kind(filename: str) -> str | None:
    """``image`` or ``audio`` for a file Decipher's static folder takes, otherwise None."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return next((kind for kind, names in MEDIA_KINDS.items() if extension in names), None)


def embed_url(url: str) -> str | None:
    """The player address for a YouTube or Vimeo link, or None for any other link."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    parts = [part for part in parsed.path.split("/") if part]
    video = None
    if host in {"youtube.com", "youtube-nocookie.com"}:
        if parts[:1] == ["watch"]:
            video = (parse_qs(parsed.query).get("v") or [None])[0]
        elif parts[:1] in (["embed"], ["shorts"], ["live"]) and len(parts) > 1:
            video = parts[1]
    elif host == "youtu.be" and parts:
        video = parts[0]
    if video and _YOUTUBE_ID.fullmatch(video):
        return f"https://www.youtube-nocookie.com/embed/{video}"
    if host in {"vimeo.com", "player.vimeo.com"}:
        number = next((part for part in parts if part.isdigit()), None)
        if number:
            return f"https://player.vimeo.com/video/{number}"
    return None


def link_kind(url: str) -> str | None:
    """``video``, ``audio`` or ``image`` for a link the survey can show, otherwise None."""
    if embed_url(url):
        return "video"
    path = urlparse(url).path.lower()
    extension = path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
    return next((kind for kind, names in _LINK_KINDS.items() if extension in names), None)


def media_markup(item: QuestionMedia) -> ET.Element | str:
    """The markup for one item: an ``<img>`` element, or player HTML for CDATA.

    Args:
        item: The media item.

    Returns:
        An ``<img>`` element, or the HTML of a ``<video>``, ``<audio>`` or ``<iframe>``.
    """
    src = item.url or f"[rel {item.filename}]"
    width = f"max-width:{item.width}px;" if item.width else "max-width:100%;"
    if item.kind == "image":
        return ET.Element(
            "img",
            {
                "src": src,
                "alt": item.alt or "",
                "style": f"{width}width:100%;height:auto;display:block;margin:8px 0;",
            },
        )
    label = html.escape(item.alt or "", quote=True)
    if item.url and (player := embed_url(item.url)):
        size = width if item.width else "max-width:640px;"
        return (
            f'<iframe src="{html.escape(player, quote=True)}" title="{label or "Video"}" '
            'allow="encrypted-media; picture-in-picture; fullscreen" '
            f'allowfullscreen="allowfullscreen" style="{size}width:100%;aspect-ratio:16/9;'
            'border:0;display:block;margin:8px 0;"></iframe>'
        )
    path = urlparse(src).path if item.url else item.filename
    extension = path.rsplit(".", 1)[-1].lower()
    inline = ' playsinline="playsinline"' if item.kind == "video" else ""
    aria = f' aria-label="{label}"' if label else ""
    return (
        f'<{item.kind} controls="controls" preload="metadata"{inline}{aria} '
        f'style="{width}width:100%;display:block;margin:8px 0;">'
        f'<source src="{html.escape(src, quote=True)}" type="{_TYPES.get(extension, "")}"/>'
        f"</{item.kind}>"
    )


def place_media(survey: ET.Element, document: Questionnaire, build: SurveyBuild) -> list[str]:
    """Put every media item into its question, replacing image placeholders it covers.

    Players are left as text markers; ``with_players`` swaps them for CDATA once the
    survey is written out.

    Args:
        survey: The survey element, fully built.
        document: Questionnaire with ``media``.
        build: Build state with question labels, rows and columns; warnings go here.

    Returns:
        Player HTML, in marker order.
    """
    players: list[str] = []
    by_question: dict[str, list[QuestionMedia]] = {}
    by_loop: dict[str, list[QuestionMedia]] = {}
    for item in document.media:
        target = by_loop if item.place == "loop_item" else by_question
        target.setdefault(item.question_id, []).append(item)
    for question_id, items in by_loop.items():
        _loop_media(survey, question_id, items, build, players)
    for question_id, items in by_question.items():
        label = build.labels.get(question_id)
        node = _question_node(survey, label) if label else None
        if node is None:
            build.warnings.append(
                f"{question_id}: media not placed, because the question is not in the survey "
                f"({', '.join(item.name for item in items)})."
            )
            continue
        if any(item.place == "question" for item in items):
            _drop_placeholders(node, question_id, build)
        for item in items:
            target = _target(node, item, question_id, build)
            if target is None:
                continue
            markup = media_markup(item)
            if isinstance(markup, str):
                players.append(markup)
                _insert_text(target, _TOKEN.format(len(players) - 1), item.position)
            else:
                _insert(target, markup, item.position)
    return players


MEDIA_VAR = "media"


def _loop_media(
    survey: ET.Element,
    question_id: str,
    items: list[QuestionMedia],
    build: SurveyBuild,
    players: list[str],
) -> None:
    """Each loop item's creative, shown with every question asked for that item.

    The loop gets a second loop variable holding the item's creative (empty for an item
    without one), and each question in the loop shows ``[loopvar: media]`` under its
    wording, so the creative stays on screen through the loop's questions.
    """
    label = build.labels.get(question_id)
    node = _question_node(survey, label) if label else None
    parents = {child: parent for parent in survey.iter() for child in parent}
    loop = node
    while loop is not None and loop.tag != "loop":
        loop = parents.get(loop)
    if loop is None:
        build.warnings.append(
            f"{question_id}: the loop creatives were not placed, because the question does "
            f"not start a loop ({', '.join(item.name for item in items)})."
        )
        return
    names = [name for name in (loop.get("vars") or "").split(",") if name]
    if MEDIA_VAR not in names:
        loop.set("vars", ",".join([*names, MEDIA_VAR]))
    by_code = {_loop_row_label(item.code): item for item in items}
    rows = loop.findall("looprow")
    for looprow in rows:
        var = ET.SubElement(looprow, "loopvar", {"name": MEDIA_VAR})
        item = by_code.pop(looprow.get("label") or "", None)
        if item is None:
            continue
        markup = media_markup(item)
        if isinstance(markup, str):
            players.append(markup)
            var.text = _TOKEN.format(len(players) - 1)
        else:
            var.append(markup)
    for code, item in by_code.items():
        build.warnings.append(
            f"{question_id}: {item.name} was not placed, because the loop has no item {code}."
        )
    for question in loop.iter():
        if question.tag in _QUESTION_TAGS and (title := question.find("title")) is not None:
            _insert_text(title, "[loopvar: media]", "after")


def _loop_row_label(code: object) -> str:
    from app.engines.decipher_questions import _loop_label

    return _loop_label(code)


def with_players(xml: str, players: list[str]) -> str:
    """Swap each player marker for its HTML in CDATA."""
    if not players:
        return xml
    return _TOKEN_RE.sub(lambda match: f"<![CDATA[{players[int(match.group(1))]}]]>", xml)


def restore_players(xml: str) -> str:
    """Put players back in CDATA after a tool that re-wrote the XML escaped them."""
    return _ESCAPED_PLAYER.sub(lambda match: f"<![CDATA[{html.unescape(match.group(0))}]]>", xml)


def _question_node(survey: ET.Element, label: str) -> ET.Element | None:
    """The question element with this label, inside loops and blocks too.

    Reason: a MaxDiff or conjoint exercise is a loop labelled after the question, and the
    question it asks on every pass is ``<label>_[loopvar: label]``; media go on that one.
    """
    looped = f"{label}_[loopvar: label]"
    for node in survey.iter():
        if node.tag in _QUESTION_TAGS and node.get("label") in (label, looped):
            return node
    return None


def _target(
    node: ET.Element, item: QuestionMedia, question_id: str, build: SurveyBuild
) -> ET.Element | None:
    """The title, comment, row or column the item goes in; a warning when it is missing."""
    if item.place == "question":
        return node.find("title")
    if item.place == "instruction":
        comment = node.find("comment")
        if comment is None:
            comment = ET.Element("comment")
            title = node.find("title")
            index = list(node).index(title) + 1 if title is not None else 0
            node.insert(index, comment)
        return comment
    # Reason: answers are <row>s, or <col>s on a horizontal scale and <choice>s in a
    # dropdown; grid columns are <col>s.
    tags, labels = (
        ({"row", "col", "choice", "noanswer"}, build.rows.get(question_id, {}))
        if item.place == "answer"
        else ({"col"}, build.cols.get(question_id, {}))
    )
    wanted = labels.get(str(item.code))
    for child in node:
        if child.tag in tags and wanted and child.get("label") == wanted:
            return child
    noun = "answer" if item.place == "answer" else "column"
    build.warnings.append(
        f"{question_id}: {item.name} was not placed, because the question has no {noun} "
        f"with code {item.code}."
    )
    return None


def _insert(target: ET.Element, element: ET.Element, position: str) -> None:
    """Put the element after the text (a line break first), or before it."""
    if position == "before":
        element.tail = target.text
        target.text = None
        target.insert(0, element)
        return
    if (target.text or "").strip() or len(target):
        target.append(ET.Element("br"))
    target.append(element)


def _insert_text(target: ET.Element, token: str, position: str) -> None:
    """Put a player marker after the text, or before it."""
    if position == "before":
        target.text = token + (target.text or "")
        return
    if len(target):
        last = target[-1]
        last.tail = (last.tail or "") + token
    else:
        target.text = (target.text or "") + token


def _drop_placeholders(node: ET.Element, question_id: str, build: SurveyBuild) -> None:
    """Remove the questionnaire's "show image" placeholders now that real media are attached."""
    title = node.find("title")
    if title is None:
        return
    children = list(title)
    for index, child in enumerate(children):
        if child.tag == "img" and child.get("width") == "auto":
            title.remove(child)
            if index and children[index - 1].tag == "br" and children[index - 1] in list(title):
                title.remove(children[index - 1])
    prefix = f"{question_id}: upload "
    build.warnings[:] = [item for item in build.warnings if not item.startswith(prefix)]


__all__ = [
    "SAFE_NAME",
    "embed_url",
    "link_kind",
    "media_kind",
    "media_markup",
    "place_media",
    "restore_players",
    "with_players",
]
