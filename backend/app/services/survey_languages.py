"""The Languages tab: the survey's other languages, translator sheets, AI drafts and live checks.

Translations are stored in the questionnaire (``translations``) with the wording they were
made from, and written into Decipher ``LANGUAGE.xml`` files on every build
(``engines/decipher.py``), which go up next to survey.xml.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.decipher_languages import (
    Key,
    decipher_languages,
    export_workbook,
    keys_of_xml,
    placeholders,
    read_workbook,
    report,
)
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.questionnaire import Questionnaire, SurveyLanguage, Translation

DRAFT_BATCH = 60
DRAFT_SECONDS = 180
_ENDINGS = {"qualified": "completed", "terminated": "terminated", "overquota": "over_quota"}


def _load(db: Session, project_id: str) -> tuple[Questionnaire, dict[str, Any]]:
    repo = ArtifactRepository(db)
    current = repo.latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError("There is no questionnaire in this project yet.", "not_found", 404)
    survey = repo.latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey is not None else {}
    return Questionnaire.model_validate(current.content), content


def _keys(content: dict[str, Any]) -> list[Key]:
    xml = content.get("xml") or ""
    return keys_of_xml(xml) if xml else []


def _language(name: str) -> str:
    names = decipher_languages()
    if name not in names:
        raise AppError(f"Decipher has no language called {name}.", "bad_request", 400)
    return name


def _used(document: Questionnaire, name: str) -> str:
    if name not in {language.name for language in document.languages}:
        raise AppError(f"Add {name} to the survey's languages first.", "bad_request", 400)
    return name


def _project_translations(db: Session, project_id: str) -> list[dict[str, Any]]:
    """The project's questionnaire translations, to fill a survey language from."""
    from app.services.translation import ARTIFACT

    repo = ArtifactRepository(db)
    found = []
    for artifact in repo.list_project(project_id):
        latest = repo.latest(artifact.id) if artifact.type == ARTIFACT else None
        if latest is not None and isinstance(latest.content, dict):
            found.append(
                {
                    "id": artifact.id,
                    "language": str(latest.content.get("language") or ""),
                    "status": str(latest.content.get("status") or "draft"),
                }
            )
    return found


def _rebuild(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    document: Questionnaire,
    summary: str,
) -> str | None:
    """Save the questionnaire and rebuild the XML and language files (never uploading)."""
    from app.services.programmer_todos import _save_and_rebuild

    return _save_and_rebuild(db, storage, settings, project_id, document, summary)["artifact_id"]


def language_state(db: Session, project_id: str, artifact_id: str | None = None) -> dict[str, Any]:
    """What the Languages tab shows.

    Returns:
        The shared-text setting, each language with how much is translated, the languages
        Decipher offers, and whether the survey has been programmed.
    """
    document, content = _load(db, project_id)
    keys = _keys(content)
    names = decipher_languages()
    return {
        "artifact_id": artifact_id,
        "use_resources": document.use_resources,
        "programmed": bool(keys),
        "texts": len(keys),
        "languages": [
            {
                "name": language.name,
                "label": language.label or names.get(language.name, language.name),
                **report(keys, document.translations.get(language.name, {})).plain(),
            }
            for language in document.languages
        ],
        "translations": _project_translations(db, project_id),
        "available": [
            {"name": name, "label": label} for name, label in names.items() if name != "english"
        ],
    }


def set_languages(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    names: list[str] | None,
    use_resources: bool | None,
) -> dict[str, Any]:
    """Set the survey's other languages and the shared-text setting, then rebuild the XML.

    Translations of a language that is removed are kept, so adding it back restores them.
    """
    document, _ = _load(db, project_id)
    update: dict[str, Any] = {}
    labels = decipher_languages()
    if names is not None:
        chosen = list(dict.fromkeys(_language(name) for name in names if name != "english"))
        update["languages"] = [SurveyLanguage(name=name, label=labels[name]) for name in chosen]
    if use_resources is not None:
        update["use_resources"] = use_resources
    if not update:
        return language_state(db, project_id)
    document = document.model_copy(update=update)
    bits = []
    if "languages" in update:
        shown = ", ".join(language.label for language in update["languages"]) or "none"
        bits.append(f"other languages: {shown}")
    if "use_resources" in update:
        bits.append(f"shared text {'on' if use_resources else 'off'}")
    artifact_id = _rebuild(
        db,
        storage,
        settings,
        project_id,
        document,
        "Survey languages set (" + "; ".join(bits) + ").",
    )
    return language_state(db, project_id, artifact_id)


def export_sheet(
    db: Session, project_id: str, language: str, only_needed: bool = False
) -> tuple[str, bytes]:
    """A translator sheet for one language, as (file name, XLSX bytes)."""
    document, content = _load(db, project_id)
    keys = _keys(content)
    if not keys:
        raise AppError("Program the survey before exporting text to translate.", "bad_request", 400)
    _language(language)
    data = export_workbook(keys, language, document.translations.get(language, {}), only_needed)
    return f"translate-{language}.xlsx", data


def import_sheet(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    language: str,
    data: bytes,
) -> dict[str, Any]:
    """Store a returned translator sheet's translations and rebuild the language file."""
    document, content = _load(db, project_id)
    _used(document, _language(language))
    keys = _keys(content)
    if not keys:
        raise AppError("Program the survey before importing translations.", "bad_request", 400)
    try:
        result = read_workbook(data, keys)
    except ValueError as exc:
        raise AppError(str(exc), "bad_request", 400) from exc
    artifact_id = None
    if result.accepted:
        translations = _merged(
            document,
            language,
            {
                key: Translation(text=item["text"], original=item["original"], source="human")
                for key, item in result.accepted.items()
            },
        )
        artifact_id = _rebuild(
            db,
            storage,
            settings,
            project_id,
            document.model_copy(update={"translations": translations}),
            f"Imported {len(result.accepted)} {language} translations.",
        )
    return {**result.plain(), "state": language_state(db, project_id, artifact_id)}


def _merged(
    document: Questionnaire, language: str, new: dict[str, Translation]
) -> dict[str, dict[str, Translation]]:
    translations = {name: dict(items) for name, items in document.translations.items()}
    translations.setdefault(language, {}).update(new)
    return translations


class DraftItem(BaseModel):
    """One machine translation."""

    key: str
    text: str


class DraftOut(BaseModel):
    """The translator's answer for one batch."""

    items: list[DraftItem] = Field(default_factory=list)


_DRAFT_INSTRUCTIONS = """You translate market research survey text for Decipher surveys.
Translate each item's text into the target language, in the register a respondent expects
from a professional survey (polite, plain, short). Keep exactly, character for character,
anything in ${...} and anything in square brackets such as [pipe: Q1] or [loopvar: label],
and keep HTML tags. Do not add or drop answer options. Return every key you were given."""


async def draft_translations(
    db: Session, storage: Any, settings: Settings, project_id: str, language: str
) -> dict[str, Any]:
    """Machine-translate the texts that are missing or outdated, marked as machine drafts.

    A translation a person gave for the current wording is never replaced.
    """
    from app.agents.sdk import run_structured

    document, content = _load(db, project_id)
    _used(document, _language(language))
    keys = _keys(content)
    if not keys:
        raise AppError("Program the survey before drafting translations.", "bad_request", 400)
    found = report(keys, document.translations.get(language, {}))
    wanted = set(found.missing) | set(found.outdated)
    todo = [key for key in keys if key.key in wanted]
    if not todo:
        return {"drafted": 0, "refused": [], "state": language_state(db, project_id)}
    if not settings.llm_configured:
        raise AppError(
            "Drafting translations needs a model; none is set up.", "missing_api_key", 503
        )
    label = decipher_languages()[language]
    by_key = {key.key: key for key in todo}
    drafted: dict[str, Translation] = {}
    refused: list[str] = []
    artifact_id = None
    db.commit()
    for start in range(0, len(todo), DRAFT_BATCH):
        batch = todo[start : start + DRAFT_BATCH]
        prompt = f"Target language: {label} (Decipher name {language}).\nItems:\n" + "\n".join(
            f"{key.key}\t{key.original}" for key in batch
        )
        try:
            answer = await asyncio.wait_for(
                run_structured(
                    settings,
                    name="Survey translator",
                    instructions=_DRAFT_INSTRUCTIONS,
                    prompt=prompt,
                    output_type=DraftOut,
                    role="questionnaire",
                    session_id=f"translate-{project_id}-{uuid.uuid4().hex[:6]}",
                ),
                timeout=DRAFT_SECONDS,
            )
        except TimeoutError as exc:
            raise AppError("The translator took too long; try again.", "timeout", 504) from exc
        for item in answer.items:
            key = by_key.get(item.key)
            text = item.text.strip()
            if key is None or not text:
                continue
            if placeholders(text) != placeholders(key.original):
                refused.append(key.key)
                continue
            drafted[key.key] = Translation(text=text, original=key.original, source="machine")
    if drafted:
        artifact_id = _rebuild(
            db,
            storage,
            settings,
            project_id,
            document.model_copy(update={"translations": _merged(document, language, drafted)}),
            f"Drafted {len(drafted)} {language} translations by machine; review before launch.",
        )
    return {
        "drafted": len(drafted),
        "refused": refused[:50],
        "state": language_state(db, project_id, artifact_id),
    }


def from_translation(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    language: str,
    translation_id: str,
) -> dict[str, Any]:
    """Fill a language from the project's questionnaire translation, matching texts exactly.

    A segment the translator edited, or a signed-off translation, counts as a person's
    translation; otherwise it is a machine draft. A person's translation of the current
    wording is never replaced by a machine draft.
    """
    document, content = _load(db, project_id)
    _used(document, _language(language))
    keys = _keys(content)
    if not keys:
        raise AppError("Program the survey before using a translation.", "bad_request", 400)
    from app.services.translation import _latest

    latest = _latest(db, project_id, translation_id)
    saved = latest.content if isinstance(latest.content, dict) else {}
    approved = saved.get("status") == "approved"
    by_source: dict[str, dict[str, Any]] = {}
    for segment in saved.get("segments") or []:
        source = " ".join(str(segment.get("source") or "").split())
        if source and str(segment.get("text") or "").strip():
            by_source.setdefault(source, segment)
    current = document.translations.get(language, {})
    filled: dict[str, Translation] = {}
    for key in keys:
        segment = by_source.get(key.original)
        if segment is None:
            continue
        text = str(segment["text"]).strip()
        if placeholders(text) != placeholders(key.original):
            continue
        human = approved or segment.get("state") == "edited"
        mine = current.get(key.key)
        if (
            mine is not None
            and mine.original == key.original
            and mine.source == "human"
            and not human
        ):
            continue
        filled[key.key] = Translation(
            text=text, original=key.original, source="human" if human else "machine"
        )
    artifact_id = None
    if filled:
        artifact_id = _rebuild(
            db,
            storage,
            settings,
            project_id,
            document.model_copy(update={"translations": _merged(document, language, filled)}),
            f"Filled {len(filled)} {language} texts from the questionnaire translation.",
        )
    return {"filled": len(filled), "state": language_state(db, project_id, artifact_id)}


def language_url(url: str, language: str) -> str:
    """The survey link that opens the survey in a language."""
    parts = urlparse(url)
    query = [(name, value) for name, value in parse_qsl(parts.query) if name != "decLang"]
    query.append(("decLang", language))
    return urlunparse(parts._replace(query=urlencode(query)))


def translated_exits(keys: list[Key], translations: dict[str, Any]) -> dict[str, str]:
    """End-page messages in a language, by ending, for reading how the survey ended."""
    texts = {key.key: key for key in keys}
    found: dict[str, str] = {}
    for cond, ending in _ENDINGS.items():
        key = f"samplesources,0,exit:{cond},cdata"
        item = translations.get(key)
        if key in texts and item is not None:
            text = item.get("text") if isinstance(item, dict) else item.text
            original = item.get("original") if isinstance(item, dict) else item.original
            if text and original == texts[key].original:
                found[ending] = " ".join(text.split())
    for cond, ending in _ENDINGS.items():
        key = texts.get(f"samplesources,0,exit:{cond},cdata")
        if key is not None:
            found.setdefault(ending, key.original)
    return found


def english_left(keys: list[Key], translations: dict[str, Any], page_text: str) -> list[str]:
    """Translated texts whose primary-language wording still shows on a page."""
    page = " ".join(page_text.split())
    left: list[str] = []
    for key in keys:
        item = translations.get(key.key)
        if item is None:
            continue
        text = item.get("text") if isinstance(item, dict) else item.text
        original = item.get("original") if isinstance(item, dict) else item.original
        if original != key.original or not text or text.strip() == key.original:
            continue
        if len(key.original.split()) >= 3 and key.original in page and key.original not in text:
            left.append(key.key)
    return left


_PAGE_TEXT = "document.body ? document.body.innerText : ''"
_OVERFLOW = "document.documentElement.scrollWidth > window.innerWidth + 2"


async def live_language_check(db: Session, project_id: str, language: str) -> dict[str, Any]:
    """Take a respondent through the uploaded survey in a language, on a desktop and a phone.

    Reports translated texts that still show in the primary language (the language file did
    not take), pages wider than a phone screen only in the language (long translations), and
    how it ended.
    """
    from app.services.live_respondent import labels_from_content

    document, content = _load(db, project_id)
    _used(document, _language(language))
    url = content.get("survey_url") or ""
    if not url or not content.get("xml"):
        raise AppError("Upload the survey to Decipher first.", "not_uploaded", 400)
    if urlparse(url).scheme != "https":
        raise AppError("The survey link is not an https address.", "bad_request", 400)
    translations = {
        key: item.model_dump() for key, item in document.translations.get(language, {}).items()
    }
    labels = labels_from_content(document, content)
    db.commit()
    return await run_language_check(url, content["xml"], language, translations, labels)


async def run_language_check(
    url: str, xml: str, language: str, translations: dict[str, Any], labels: Any
) -> dict[str, Any]:
    """The browser part of the language check, on the survey link and the uploaded XML."""
    from app.engines.request_check import Survey
    from app.services.live_respondent import _browser, _one_respondent

    keys = keys_of_xml(xml)
    survey = Survey(xml)
    exits = translated_exits(keys, translations)
    left: dict[str, None] = {}
    wide: dict[str, list[str]] = {"phone": [], "primary": []}
    runs: dict[str, Any] = {}
    passes = (("desktop", (1366, 900)), ("phone", (375, 812)), ("primary", (375, 812)))
    async with _browser() as browser:
        for device, viewport in passes:
            # Reason: the primary-language phone pass tells a long translation from a
            # question that is wide on a phone in any language.

            async def watch(page: Any, state: dict[str, Any], device: str = device) -> None:
                if device != "primary":
                    text = await page.evaluate(_PAGE_TEXT)
                    for key in english_left(keys, translations, text):
                        left.setdefault(key)
                if device != "desktop" and await page.evaluate(_OVERFLOW):
                    where = ", ".join(item["label"] for item in state.get("questions") or [])
                    wide[device].append(where or "a page of text")

            live = await _one_respondent(
                browser,
                url if device == "primary" else language_url(url, language),
                survey,
                {},
                labels,
                None,
                viewport=viewport,
                exits=None if device == "primary" else exits,
                watch=watch,
            )
            if device == "primary":
                continue
            runs[device] = {
                "ending": live.ending or "ended",
                "pages": live.pages,
                "problem": live.problem,
                "errors": live.run.errors,
            }
    too_wide = [where for where in dict.fromkeys(wide["phone"]) if where not in wide["primary"]]
    status = (
        "passed"
        if not left and not too_wide and all(run["ending"] == "completed" for run in runs.values())
        else "failed"
    )
    return {
        "language": language,
        "status": status,
        "english_left": list(left)[:50],
        "too_wide": too_wide[:20],
        "wide_in_primary": list(dict.fromkeys(wide["primary"]))[:20],
        "runs": runs,
        "missing": report(keys, translations).plain()["missing"],
    }


__all__ = [
    "draft_translations",
    "english_left",
    "export_sheet",
    "from_translation",
    "import_sheet",
    "language_state",
    "language_url",
    "live_language_check",
    "run_language_check",
    "set_languages",
    "translated_exits",
]
