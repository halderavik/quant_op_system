"""Field monitor: pull data from Decipher on a schedule and track how fieldwork is going.

The monitor's settings and its latest snapshot live in ``field/monitor.json`` in the
project's storage. A pull reads three things from Decipher (every row including
partials, the quota state, and, when asked, the completes as SPSS) and never changes
anything there.

Pulled SPSS data becomes a project dataset the same way an uploaded .sav does. It
becomes the active dataset only when the active one is an earlier pull, so a cleaned
or weighted version someone is working on is never replaced.

The first-completes check runs once, automatically, on the first pull that reaches
``check_at`` completes, and its result is kept for the record.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings
from app.engines import field_monitor as engine
from app.engines.field_monitor import QuotaCell, Targets
from app.errors import AppError
from app.repositories.records import ArtifactRepository, FileRepository, ProjectRepository
from app.services.decipher_data import DecipherDataClient
from app.services.decipher_launch import _clean_path
from app.services.storage import Storage
from app.util import new_id, sha256_bytes

logger = logging.getLogger(__name__)
STATE = "field/monitor.json"
SCHEDULES = (0, 15, 30, 60, 240, 1440)  # minutes; 0 is off
HISTORY = 500


class MonitorSettings(BaseModel):
    """What the person sets on the Field monitor."""

    survey_path: str | None = None
    schedule_minutes: int = 0
    import_data: bool = True
    check_at: int = Field(default=50, ge=10, le=500)
    cells: list[QuotaCell] = Field(default_factory=list)
    cell_targets: dict[str, int] = Field(default_factory=dict)
    # Set to override the costed values read from the proposal.
    targets: Targets = Field(default_factory=Targets)


def load(storage: Storage, project_id: str) -> dict[str, Any]:
    """The saved monitor, or a new one.

    Args:
        storage: Storage service.
        project_id: Project id.

    Returns:
        Settings, last pull, snapshot, first-completes check and history.
    """
    path = storage.resolve(project_id, STATE)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Field monitor state for %s could not be read; starting again.", project_id)
    return {"settings": MonitorSettings().model_dump(mode="json"), "history": []}


def save(storage: Storage, project_id: str, state: dict[str, Any]) -> None:
    storage.write_bytes(project_id, STATE, json.dumps(state, indent=1).encode("utf-8"))


def view(db: Session, storage: Storage, settings: Settings, project_id: str) -> dict[str, Any]:
    """The monitor as the panel shows it.

    Args:
        db: Session.
        storage: Storage service.
        settings: Settings.
        project_id: Project id.

    Returns:
        Saved state, plus the programmed survey's path, the costed targets, and
        whether the Decipher API is set up.
    """
    state = load(storage, project_id)
    current = MonitorSettings.model_validate(state.get("settings") or {})
    return {
        **state,
        "programmed_path": _programmed_path(db, project_id),
        "survey_path": current.survey_path or _programmed_path(db, project_id),
        "costed": costed_targets(db, project_id).model_dump(),
        "configured": bool(settings.decipher_api_key.strip()),
        "schedules": list(SCHEDULES),
    }


def update_settings(storage: Storage, project_id: str, new: MonitorSettings) -> dict[str, Any]:
    """Save monitor settings. The next scheduled pull uses them.

    Args:
        storage: Storage service.
        project_id: Project id.
        new: Settings from the panel.

    Returns:
        The saved state.

    Raises:
        AppError: The schedule or survey path isn't valid.
    """
    if new.schedule_minutes not in SCHEDULES:
        raise AppError("Choose one of the listed schedules.", "bad_request", 400)
    if new.survey_path and _clean_path(new.survey_path) is None:
        raise AppError(
            "That isn't a Decipher survey path. It looks like selfserve/123/456789.", "bad_request", 400
        )
    for cell in new.cells:
        if not cell.name.strip() or not cell.variable.strip() or not cell.codes:
            raise AppError("Each quota cell needs a name, a variable and at least one code.", "bad_request", 400)
    state = load(storage, project_id)
    state["settings"] = new.model_dump(mode="json")
    if state.get("raw_rows_relpath"):
        previous = state.get("snapshot") or {}
        state["snapshot"] = _resummarize(
            storage,
            project_id,
            state,
            new,
            Targets.model_validate(previous.get("costed") or {}),
            previous.get("pulled_at") or "",
        )
    save(storage, project_id, state)
    return state


def costed_targets(db: Session, project_id: str) -> Targets:
    """Completes, incidence and interview length from the latest proposal.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        Targets; empty when the project has no proposal.
    """
    proposal = ArtifactRepository(db).latest_of_type(project_id, "proposal")
    inputs = (proposal.content or {}).get("inputs") if proposal is not None else None
    if not inputs:
        return Targets()
    markets = max(1, len(inputs.get("markets") or []))
    return Targets(
        completes=int(inputs.get("sample_size", 0)) * markets or None,
        incidence=inputs.get("incidence"),
        loi_minutes=inputs.get("loi_minutes"),
        source=f"proposal version {proposal.version}",
    )


async def pull(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    *,
    session_factory: Any = None,
    transport: httpx.BaseTransport | None = None,
    scheduled: bool = False,
) -> dict[str, Any]:
    """Pull the survey's data from Decipher and update the monitor.

    Args:
        db: Session.
        storage: Storage service.
        settings: Settings.
        project_id: Project id.
        session_factory: Used to queue the report plan's data stage after a manual pull.
        transport: HTTP transport for tests.
        scheduled: True for a pull the schedule started.

    Returns:
        The updated state.

    Raises:
        AppError: No survey path, no API key, or Decipher refused the call.
    """
    state = load(storage, project_id)
    current = MonitorSettings.model_validate(state.get("settings") or {})
    path = current.survey_path or _programmed_path(db, project_id)
    if not path:
        raise AppError(
            "There's no Decipher survey to pull from. Upload the survey to Decipher, or enter its survey path.",
            "bad_request",
            400,
        )
    client = DecipherDataClient(settings, transport=transport)
    started = _now()
    try:
        rows = await asyncio.to_thread(client.rows, path)
        quota = await asyncio.to_thread(client.quota, path)
        xml = _survey_xml(db, project_id, path) or await asyncio.to_thread(_remote_xml, client, path)
    except AppError as exc:
        state["last_pull"] = {"at": started, "ok": False, "message": exc.message, "scheduled": scheduled}
        save(storage, project_id, state)
        raise

    raw = f"field/rows-{new_id()}.json"
    storage.write_bytes(project_id, raw, json.dumps(rows).encode("utf-8"))
    old_raw = state.get("raw_rows_relpath")
    state["raw_rows_relpath"] = raw
    state["quota"] = quota
    state["order"] = engine.question_order(xml) if xml else state.get("order", [])
    state["survey_path_pulled"] = path
    snapshot = _resummarize(storage, project_id, state, current, costed_targets(db, project_id), started)
    state["snapshot"] = snapshot
    counts = snapshot["counts"]
    state.setdefault("history", []).append({"at": started, **{k: counts[k] for k in ("starts", "complete", "terminated", "overquota", "partial")}})
    state["history"] = state["history"][-HISTORY:]
    if old_raw and old_raw != raw:
        try:
            storage.resolve(project_id, old_raw).unlink(missing_ok=True)
        except OSError:
            pass

    if counts["complete"] >= current.check_at and not state.get("early_check"):
        state["early_check"] = {
            "at": started,
            "completes": counts["complete"],
            "checks": [c for c in snapshot["checks"] if c["id"] != "early"],
        }

    message = f"Pulled {counts['starts']:,} respondents ({counts['complete']:,} completes) from {path}."
    imported = None
    previous = (state.get("dataset") or {}).get("completes")
    if current.import_data and counts["complete"] and counts["complete"] != previous:
        imported = await _import_dataset(
            db, storage, settings, project_id, client, path, counts["complete"], state, rows=rows
        )
        message += " " + imported["message"]
        if not scheduled and session_factory is not None:
            from app.services.report_triggers import schedule_data_stage

            db.commit()
            await schedule_data_stage(settings, session_factory, storage, db, project_id)
    state["last_pull"] = {"at": started, "ok": True, "message": message, "scheduled": scheduled}
    save(storage, project_id, state)
    return state


def due(state: dict[str, Any], now: datetime | None = None) -> bool:
    """Whether a scheduled pull should run now.

    Args:
        state: Saved monitor.
        now: Current time, for tests.

    Returns:
        True when a schedule is set and the last pull is older than it.
    """
    minutes = int((state.get("settings") or {}).get("schedule_minutes") or 0)
    if minutes <= 0:
        return False
    last = (state.get("last_pull") or {}).get("at")
    if not last:
        return True
    try:
        then = datetime.fromisoformat(last)
    except ValueError:
        return True
    return (now or datetime.now(UTC)) - then >= timedelta(minutes=minutes)


async def run_schedule(app: Any, interval_seconds: float = 60.0) -> None:
    """Pull every monitor whose schedule is due, once a minute, until cancelled.

    Args:
        app: FastAPI app, for settings, storage and the session factory.
        interval_seconds: Time between checks.
    """
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await pull_due(app)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduled field monitor pulls failed.")


async def pull_due(app: Any) -> list[str]:
    """Run every due scheduled pull.

    Args:
        app: FastAPI app.

    Returns:
        Project ids pulled.
    """
    settings: Settings = app.state.settings
    storage: Storage = app.state.storage
    if not settings.decipher_api_key.strip():
        return []
    pulled: list[str] = []
    for state_file in sorted((storage.root / "projects").glob(f"*/{STATE}")):
        project_id = state_file.parent.parent.name
        if not due(load(storage, project_id)):
            continue
        db = app.state.session_factory()
        try:
            ProjectRepository(db).get(project_id)
            await pull(
                db,
                storage,
                settings,
                project_id,
                transport=getattr(app.state, "decipher_transport", None),
                scheduled=True,
            )
            db.commit()
            pulled.append(project_id)
        except AppError as exc:
            db.rollback()
            logger.info("Scheduled pull for %s did not run: %s", project_id, exc.message)
        except Exception:
            db.rollback()
            logger.exception("Scheduled pull for %s failed.", project_id)
        finally:
            db.close()
    return pulled


def _resummarize(
    storage: Storage,
    project_id: str,
    state: dict[str, Any],
    current: MonitorSettings,
    costed: Targets,
    pulled_at: str,
) -> dict[str, Any]:
    """Work out the snapshot again from the saved rows, with the current settings."""
    rows = json.loads(storage.read_bytes(project_id, state["raw_rows_relpath"]).decode("utf-8"))
    snapshot = engine.summarize(
        rows,
        state.get("order") or [],
        quota=state.get("quota") or {},
        cells=current.cells,
        targets=_merge_targets(costed, current.targets),
        cell_targets=current.cell_targets,
        check_at=current.check_at,
    )
    snapshot["costed"] = costed.model_dump()
    snapshot["pulled_at"] = pulled_at
    return snapshot


def _merge_targets(costed: Targets, override: Targets) -> Targets:
    """The person's own targets win; the proposal fills the rest."""
    merged = costed.model_dump()
    for field, value in override.model_dump().items():
        if field != "source" and value is not None:
            merged[field] = value
            merged["source"] = "set on the Fieldwork tab" if not costed.source else f"{costed.source}, with your changes"
    return Targets.model_validate(merged)


async def _import_dataset(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    client: DecipherDataClient,
    path: str,
    completes: int,
    state: dict[str, Any],
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Save the completes as SPSS and load them as a project dataset.

    Autosuggest answers, which the SPSS file leaves out, are added from ``rows`` (the JSON
    data) as the coded question the plan expects.
    """
    from app.services.execute import ingest_spss
    from app.services.quality_merge import merge_into_dataset

    try:
        data = await asyncio.to_thread(client.spss, path)
    except AppError as exc:
        return {"message": f"The SPSS file wasn't imported: {exc.message}"}
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    filename = f"decipher-{path.replace('/', '-')}-{stamp}.sav"
    relative = f"uploads/{new_id()}-{filename}"
    storage.write_bytes(project_id, relative, data)
    row = FileRepository(db).add(
        project_id=project_id,
        filename=filename,
        media_type="application/x-spss-sav",
        sha256=sha256_bytes(data),
        storage_relpath=relative,
        size_bytes=len(data),
    )
    try:
        dataset = ingest_spss(db, storage, settings, project_id, row.id)
    except Exception as exc:  # a file Decipher sent that pyreadstat can't read
        logger.warning("Pulled SPSS file could not be read: %s", exc)
        return {"message": "The SPSS file Decipher sent couldn't be read, so no dataset was made."}
    typed_note = _add_autosuggest(db, storage, project_id, dataset, rows or [])
    project = ProjectRepository(db).get(project_id)
    previous = (state.get("dataset") or {}).get("id")
    made_active = project.active_dataset_id in (None, previous, dataset.id)
    if made_active:
        project.active_dataset_id = dataset.id
    db.flush()
    try:
        await merge_into_dataset(db, storage, settings, project_id, dataset, new_version=False)
    except Exception:
        logger.info("Live quality flags were not merged into the pulled data.")
    state["dataset"] = {"id": dataset.id, "completes": completes, "at": _now(), "active": made_active}
    if made_active:
        return {"message": f"{completes:,} completes loaded as the active dataset.{typed_note}"}
    return {
        "message": f"{completes:,} completes saved as a dataset. Your active dataset is a version you've worked on, "
        f"so it was left as it is.{typed_note}"
    }


def _add_autosuggest(
    db: Session, storage: Storage, project_id: str, dataset: Any, rows: list[dict[str, Any]]
) -> str:
    """Add the survey's autosuggest answers to the pulled dataset; a sentence saying so, or ""."""
    from sqlalchemy.orm.attributes import flag_modified

    from app.schemas.questionnaire import Questionnaire
    from app.services.autosuggest_data import add_autosuggest_columns, autosuggest_questions
    from app.services.execute import load_frame

    repo = ArtifactRepository(db)
    survey = repo.latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey is not None else {}
    if not rows or "autosuggest" not in str(content.get("xml") or ""):
        return ""
    current = repo.latest_of_type(project_id, "questionnaire")
    try:
        document = Questionnaire.model_validate(current.content) if current is not None else None
    except ValueError:
        document = None
    questions = autosuggest_questions(str(content["xml"]), list(content.get("items") or []), document)
    if not questions:
        return ""
    frame, variables, added = add_autosuggest_columns(
        load_frame(storage, dataset), list(dataset.variables or []), rows, questions
    )
    if not added:
        return ""
    frame.to_parquet(storage.resolve(project_id, dataset.parquet_relpath))
    dataset.variables = variables
    flag_modified(dataset, "variables")
    labels = ", ".join(question.label for question in questions)
    return f" Autosuggest answers ({labels}) were added from the response data as coded questions."


def _programmed_path(db: Session, project_id: str) -> str | None:
    revision = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    return (revision.content or {}).get("survey_path") if revision is not None else None


def _survey_xml(db: Session, project_id: str, path: str) -> str | None:
    """The programmed XML, when the monitor pulls the survey this project uploaded."""
    revision = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    if revision is None:
        return None
    content = revision.content or {}
    if _clean_path(content.get("survey_path")) == _clean_path(path) or not content.get("survey_path"):
        return content.get("xml") or None
    return None


def _remote_xml(client: DecipherDataClient, path: str) -> str | None:
    """survey.xml from Decipher, for a survey programmed outside this project."""
    try:
        return client.survey_xml(path)
    except AppError:
        return None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
