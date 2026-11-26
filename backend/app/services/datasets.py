"""List a project's datasets by where they came from, and choose the one analysis and reports use."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models.tables import Dataset, StoredFile
from app.repositories.records import ProjectRepository

SYNTHETIC_FILENAME = "synthetic-data.sav"
SOURCE_LABELS = {
    "synthetic": "Synthetic",
    "decipher": "Decipher pull",
    "upload": "Uploaded",
}


def source_of(filename: str | None) -> str:
    """Where a dataset's file came from: ``synthetic``, ``decipher`` or ``upload``.

    Args:
        filename: Stored file name of the dataset's source file.

    Returns:
        Source key.
    """
    name = (filename or "").lower()
    if name == SYNTHETIC_FILENAME:
        return "synthetic"
    # Reason: the field monitor names pulled files decipher-<path>-<stamp>.sav.
    if name.startswith("decipher-"):
        return "decipher"
    return "upload"


def list_datasets(db: Session, project_id: str) -> list[dict[str, Any]]:
    """The project's datasets, newest first, with the active one marked.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        One entry per dataset: id, source, label, rows, variable count, version,
        created time, and whether it is active.
    """
    project = ProjectRepository(db).get(project_id)
    rows = db.execute(
        select(Dataset, StoredFile.filename)
        .outerjoin(StoredFile, StoredFile.id == Dataset.source_file_id)
        .where(Dataset.project_id == project_id)
        .order_by(Dataset.created_at.desc())
    ).all()
    listed: list[dict[str, Any]] = []
    for dataset, filename in rows:
        source = source_of(filename)
        version = int(dataset.version or 1)
        label = SOURCE_LABELS[source]
        if version > 1:
            # Reason: cleaning, weighting and segments each save a new version of the same file.
            label += f" (version {version})"
        listed.append(
            {
                "id": dataset.id,
                "source": source,
                "label": label,
                "filename": filename,
                "rows": int(dataset.row_count or 0),
                "variables": len(dataset.variables or []),
                "version": version,
                "created_at": _utc(dataset.created_at),
                "active": dataset.id == project.active_dataset_id,
            }
        )
    return listed


def _utc(moment: datetime | None) -> str | None:
    """ISO time in UTC; SQLite returns stored times without a zone."""
    if moment is None:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).isoformat()


def set_active(db: Session, project_id: str, dataset_id: str) -> dict[str, Any]:
    """Make one of the project's datasets the one tables, analysis and reports use.

    The report plan notices the change and refits itself to the new data the next
    time a report is planned or generated.

    Args:
        db: Session.
        project_id: Project id.
        dataset_id: Dataset to use.

    Returns:
        The chosen dataset's entry and a one-line summary.

    Raises:
        AppError: The dataset is not in this project.
    """
    project = ProjectRepository(db).get(project_id)
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.project_id != project_id:
        raise AppError("That dataset is not in this project.", "not_found", 404)
    project.active_dataset_id = dataset.id
    db.flush()
    chosen = next(item for item in list_datasets(db, project_id) if item["id"] == dataset.id)
    summary = (
        f"Now using {chosen['label'].lower()} data ({chosen['rows']:,} rows) for tables, "
        "analysis and reports."
    )
    if chosen["source"] == "synthetic":
        summary += " Results describe synthetic respondents, not real fieldwork."
    return {"dataset": chosen, "summary": summary}
