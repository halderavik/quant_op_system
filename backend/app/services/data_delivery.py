"""Deliver respondent data with personal details removed, and log every delivery.

A delivery writes a scrubbed copy of the active dataset (SPSS or CSV) and adds an
entry to the project's ``data_delivery`` log: who it is for and why, which dataset
version, what was removed and redacted, and the file's SHA-256 fingerprint. The log
is versioned like every artifact, so earlier entries can't be quietly changed.

Connectors send respondent-level files out only if they came from a delivery; a
send is then recorded on that delivery's entry.
"""

from __future__ import annotations

import hashlib
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.engines.pii import scan, scrub
from app.errors import AppError
from app.repositories.records import ArtifactRepository, DatasetRepository, ProjectRepository
from app.services.storage import Storage

ARTIFACT = "data_delivery"
# Files that hold one row per respondent.
_DATA_SUFFIXES = (".sav", ".zsav", ".por", ".csv", ".parquet", ".dta", ".tsv")
# Outputs whose downloads list respondents (flags, verbatims).
_RESPONDENT_ARTIFACTS = {"cleaning", "coding", "synthetic_data"}


def scan_project(db: Session, storage: Storage, project_id: str) -> dict[str, Any]:
    """What a delivery of the active dataset would remove.

    Args:
        db: Session.
        storage: Storage service.
        project_id: Project id.

    Returns:
        Dataset facts, columns to remove (direct and linkage), and personal
        details found in text answers.
    """
    dataset, frame = _dataset(db, storage, project_id)
    found = scan(frame, list(dataset.variables or []))
    return {
        "dataset_id": dataset.id,
        "dataset_version": dataset.version,
        "rows": int(len(frame)),
        "column_count": int(len(frame.columns)),
        **found.as_dict(),
    }


def deliver(
    db: Session,
    storage: Storage,
    project_id: str,
    *,
    recipient: str,
    purpose: str,
    keep_linkage: bool = False,
    file_format: str = "sav",
    delivered_by: str = "",
) -> dict[str, Any]:
    """Write a scrubbed copy of the active dataset and log the delivery.

    Args:
        db: Session.
        storage: Storage service.
        project_id: Project id.
        recipient: Who receives the data (person or organisation).
        purpose: Why they receive it.
        keep_linkage: Keep panel and respondent ids (direct identifiers always go).
        file_format: ``sav`` or ``csv``.
        delivered_by: Who made the delivery.

    Returns:
        The log entry, including the file id to download.
    """
    from app.services.stored_files import _write_export

    if not recipient.strip():
        raise AppError("Say who receives the data.", "bad_request", 400)
    if file_format not in {"sav", "csv"}:
        raise AppError("Deliver as sav or csv.", "bad_request", 400)
    dataset, frame = _dataset(db, storage, project_id)
    variables = list(dataset.variables or [])
    found = scan(frame, variables)
    clean, removed = scrub(frame, found, keep_linkage=keep_linkage)
    project = ProjectRepository(db).get(project_id)
    stem = "".join(c if c.isalnum() else "_" for c in project.name)[:40].strip("_") or "data"
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    name = f"{stem}_delivery_{stamp}.{file_format}"
    payload = _encode(clean, variables, file_format)
    file_id = _write_export(
        db,
        storage,
        project_id,
        name,
        payload,
        "application/x-spss-sav" if file_format == "sav" else "text/csv",
    )
    entry = {
        "id": uuid.uuid4().hex[:12],
        "delivered_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "recipient": recipient.strip()[:200],
        "purpose": purpose.strip()[:500],
        "delivered_by": delivered_by.strip()[:120],
        "dataset_id": dataset.id,
        "dataset_version": dataset.version,
        "rows": int(len(clean)),
        "columns_kept": int(len(clean.columns)),
        "removed": [vars(item) for item in removed],
        "kept_linkage": [vars(item) for item in found.columns if item not in removed],
        "redacted": found.values,
        "file_id": file_id,
        "file_name": name,
        "format": file_format,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "sent": [],
    }
    _append(db, project_id, entry)
    return entry


def delivery_log(db: Session, project_id: str) -> list[dict[str, Any]]:
    """Every delivery of the project, newest first."""
    latest = ArtifactRepository(db).latest_of_type(project_id, ARTIFACT)
    entries = list((latest.content or {}).get("deliveries") or []) if latest else []
    return sorted(entries, key=lambda entry: entry.get("delivered_at", ""), reverse=True)


def delivered_file_ids(db: Session, project_id: str) -> set[str]:
    """Files that came out of a delivery and may leave the project."""
    return {entry["file_id"] for entry in delivery_log(db, project_id) if entry.get("file_id")}


def is_respondent_level(filename: str, produced_by: str | None) -> bool:
    """Whether a file holds one row per respondent (data, flags or verbatims).

    Args:
        filename: File name.
        produced_by: Artifact type that produced it, when known.

    Returns:
        True for data files and respondent-level outputs.
    """
    return filename.lower().endswith(_DATA_SUFFIXES) or produced_by in _RESPONDENT_ARTIFACTS


def check_outbound(
    db: Session, project_id: str, file_id: str, filename: str, produced_by: str | None
) -> None:
    """Refuse to send respondent-level data that didn't go through a delivery.

    Raises:
        AppError: The file holds respondent rows and has not been delivered.
    """
    if not is_respondent_level(filename, produced_by):
        return
    if file_id in delivered_file_ids(db, project_id):
        return
    raise AppError(
        f"{filename} holds respondent-level data. Respondent data leaves the project only "
        "through Deliver data (Project tab), which removes personal details and logs who "
        "receives it. Deliver it there, then send the delivered file.",
        "pii_guard",
        400,
    )


def record_send(db: Session, project_id: str, file_id: str, where: str) -> None:
    """Note on a delivery's entry that its file was sent through a connector."""
    latest = ArtifactRepository(db).latest_of_type(project_id, ARTIFACT)
    if latest is None:
        return
    entries = list((latest.content or {}).get("deliveries") or [])
    changed = False
    for entry in entries:
        if entry.get("file_id") == file_id:
            entry.setdefault("sent", []).append(
                {"at": datetime.now(UTC).isoformat(timespec="seconds"), "where": where[:300]}
            )
            changed = True
    if changed:
        _save(db, project_id, entries, latest)


def produced_by(db: Session, project_id: str, file_id: str) -> str | None:
    """Which artifact type a stored file belongs to, if any."""
    repo = ArtifactRepository(db)
    for artifact in repo.list_project(project_id):
        latest = repo.latest(artifact.id)
        content = (latest.content or {}) if latest else {}
        if file_id in {str(value) for key, value in content.items() if key.endswith("file_id")}:
            return artifact.type
    return None


# ---------------------------------------------------------------- helpers


def _dataset(db: Session, storage: Storage, project_id: str) -> tuple[Any, pd.DataFrame]:
    from app.services.execute import load_frame

    project = ProjectRepository(db).get(project_id)
    if not project.active_dataset_id:
        raise AppError("There is no dataset in this project to deliver.", "not_found", 404)
    dataset = DatasetRepository(db).get(project.active_dataset_id)
    return dataset, load_frame(storage, dataset)


def _encode(frame: pd.DataFrame, variables: list[dict[str, Any]], file_format: str) -> bytes:
    """SPSS with the original labels, or UTF-8 CSV."""
    if file_format == "csv":
        return frame.to_csv(index=False).encode("utf-8")
    import pyreadstat

    meta = {str(item.get("name")): item for item in variables}
    labels = [str(meta.get(str(c), {}).get("label") or "") for c in frame.columns]
    value_labels: dict[str, dict[float, str]] = {}
    for column in frame.columns:
        raw = meta.get(str(column), {}).get("value_labels") or {}
        parsed = {}
        for key, text in raw.items():
            try:
                parsed[float(key)] = str(text)
            except (TypeError, ValueError):
                continue
        if parsed and pd.api.types.is_numeric_dtype(frame[column]):
            value_labels[str(column)] = parsed
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "delivery.sav"
        pyreadstat.write_sav(
            frame, str(path), column_labels=labels, variable_value_labels=value_labels
        )
        return path.read_bytes()


def _append(db: Session, project_id: str, entry: dict[str, Any]) -> None:
    latest = ArtifactRepository(db).latest_of_type(project_id, ARTIFACT)
    entries = list((latest.content or {}).get("deliveries") or []) if latest else []
    _save(db, project_id, [*entries, entry], latest)


def _save(db: Session, project_id: str, entries: list[dict[str, Any]], existing: Any) -> None:
    ArtifactRepository(db).create(
        project_id=project_id,
        artifact_type=ARTIFACT,
        name="Data deliveries",
        content={"deliveries": entries},
        content_schema="data_delivery/1",
        created_by="data_delivery",
        validation_status="passed",
        artifact_id=existing.artifact_id if existing is not None else None,
        expected_version=existing.version if existing is not None else None,
    )


__all__ = [
    "check_outbound",
    "deliver",
    "delivered_file_ids",
    "delivery_log",
    "is_respondent_level",
    "produced_by",
    "record_send",
    "scan_project",
]
