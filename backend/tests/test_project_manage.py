"""Renaming and deleting a project."""

from sqlalchemy import func, select

from app.models import Artifact, ArtifactRevision, Conversation, Dataset, Project, StoredFile
from app.models.tables import LearningEvent
from tests.conftest import create_project


def _session(client):
    return client.app.state.session_factory()


def _count(db, model, **where) -> int:
    query = select(func.count()).select_from(model)
    for column, value in where.items():
        query = query.where(getattr(model, column) == value)
    return db.scalar(query)


def _seed(client, project_id: str) -> str:
    """Give a project an artifact, a rating, and an uploaded data file."""
    created = client.post(
        f"/api/projects/{project_id}/artifacts",
        json={"type": "note", "name": "Note", "content": {"text": "hi"}},
    )
    assert created.status_code == 201, created.text
    artifact_id = created.json().get("artifact_id") or created.json()["id"]
    rated = client.post(f"/api/artifacts/{artifact_id}/feedback", json={"rating": "up"})
    assert rated.status_code == 201, rated.text
    uploaded = client.post(
        f"/api/projects/{project_id}/files",
        files={"file": ("wave1.csv", b"id,q1\n1,2\n2,3\n", "text/csv")},
    )
    assert uploaded.status_code == 201, uploaded.text
    return artifact_id


def test_rename_trims_the_name_and_keeps_the_rest(client) -> None:
    project = create_project(client, "Old name")
    renamed = client.patch(f"/api/projects/{project['id']}", json={"name": "  Brand Trust W2  "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Brand Trust W2"
    assert renamed.json()["id"] == project["id"]
    listed = {item["id"]: item for item in client.get("/api/projects").json()}
    assert listed[project["id"]]["name"] == "Brand Trust W2"
    assert listed[project["id"]]["conversation_id"] == project["conversation_id"]


def test_rename_rejects_blank_and_overlong_names(client) -> None:
    project = create_project(client, "Keep me")
    for name in ["", "   ", "x" * 201]:
        response = client.patch(f"/api/projects/{project['id']}", json={"name": name})
        assert response.status_code == 422, name
        assert response.json()["error"]["code"] == "validation_error"
    assert client.get(f"/api/projects/{project['id']}").json()["name"] == "Keep me"
    assert (
        client.patch(f"/api/projects/{project['id']}", json={"name": "x" * 200}).status_code == 200
    )


def test_rename_of_a_missing_project_is_not_found(client) -> None:
    response = client.patch("/api/projects/does-not-exist", json={"name": "New"})
    assert response.status_code == 404


def test_create_trims_the_name_too(client) -> None:
    assert client.post("/api/projects", json={"name": "   "}).status_code == 422
    assert create_project(client, "  Padded  ")["name"] == "Padded"


def test_delete_needs_confirmation(client) -> None:
    project = create_project(client)
    response = client.delete(f"/api/projects/{project['id']}")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "confirmation_required"
    assert client.get(f"/api/projects/{project['id']}").status_code == 200


def test_delete_removes_the_project_its_records_and_files(client) -> None:
    doomed = create_project(client, "Throwaway")
    kept = create_project(client, "Keeper")
    _seed(client, doomed["id"])
    kept_artifact = _seed(client, kept["id"])
    # Reason: Storage.project_root creates the folder, so check the path itself.
    folder = client.app.state.storage.root / "projects" / doomed["id"]
    assert any(folder.iterdir())

    response = client.delete(f"/api/projects/{doomed['id']}?confirm=true")
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": doomed["id"]}

    assert client.get(f"/api/projects/{doomed['id']}").status_code == 404
    assert [item["id"] for item in client.get("/api/projects").json()] == [kept["id"]]
    assert not folder.exists()
    with _session(client) as db:
        assert _count(db, Dataset, project_id=doomed["id"]) == 0
        for model in (Artifact, Conversation, StoredFile, LearningEvent):
            assert _count(db, model, project_id=doomed["id"]) == 0, model.__name__
            assert _count(db, model, project_id=kept["id"]) > 0, model.__name__
        assert _count(db, Project, id=doomed["id"]) == 0
        assert _count(db, ArtifactRevision, artifact_id=kept_artifact) == 1
    assert client.delete(f"/api/projects/{doomed['id']}?confirm=true").status_code == 404
