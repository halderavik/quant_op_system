"""Dataset routes: list a project's datasets and choose the one analysis and reports use."""

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.services import datasets

router = APIRouter()


class ActiveDataset(BaseModel):
    """The dataset to use."""

    dataset_id: str


@router.get("/projects/{project_id}/datasets")
def list_route(project_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """The project's datasets, newest first, with their source and the active one marked.

    Args:
        project_id: Project id.
        db: Session.

    Returns:
        Dataset entries.
    """
    return datasets.list_datasets(db, project_id)


@router.put("/projects/{project_id}/datasets/active")
def set_active_route(
    project_id: str, body: ActiveDataset, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Use this dataset for tables, analysis and reports.

    Args:
        project_id: Project id.
        body: Dataset to use.
        db: Session.

    Returns:
        The chosen dataset and a summary.
    """
    return datasets.set_active(db, project_id, body.dataset_id)
