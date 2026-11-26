"""A project lists its datasets by source and chooses the one analysis and reports use."""

from pathlib import Path

from app.services.datasets import source_of
from tests.conftest import create_project

ROOT = Path(__file__).resolve().parents[2] / "fixtures"


def _upload(client, project_id: str, path: Path, name: str) -> str:
    with path.open("rb") as handle:
        response = client.post(
            f"/api/projects/{project_id}/files",
            files={"file": (name, handle, "application/octet-stream")},
        )
    assert response.status_code == 201, response.text
    return response.json()["dataset_id"]


def test_source_comes_from_the_file_name() -> None:
    assert source_of("synthetic-data.sav") == "synthetic"
    assert source_of("decipher-selfserve-563-261171-20261124.sav") == "decipher"
    assert source_of("brand_wave1.sav") == "upload"
    assert source_of(None) == "upload"


def test_datasets_are_listed_and_the_synthetic_one_can_be_chosen(client) -> None:
    project = create_project(client)
    pulled = _upload(client, project["id"], ROOT / "survey_small.sav", "decipher-selfserve-1-2-x.sav")
    synthetic = _upload(client, project["id"], ROOT / "survey_analysis.sav", "synthetic-data.sav")

    listed = client.get(f"/api/projects/{project['id']}/datasets").json()
    by_id = {item["id"]: item for item in listed}
    assert by_id[pulled]["source"] == "decipher" and by_id[pulled]["label"] == "Decipher pull"
    assert by_id[synthetic]["source"] == "synthetic"
    assert by_id[synthetic]["rows"] > 0 and by_id[synthetic]["variables"] > 0
    assert sum(item["active"] for item in listed) == 1
    assert listed[0]["created_at"].endswith("+00:00")

    chosen = client.put(
        f"/api/projects/{project['id']}/datasets/active", json={"dataset_id": synthetic}
    )
    assert chosen.status_code == 200, chosen.text
    assert "synthetic respondents" in chosen.json()["summary"]
    assert client.get(f"/api/projects/{project['id']}").json()["active_dataset_id"] == synthetic
    listed = client.get(f"/api/projects/{project['id']}/datasets").json()
    assert [item["id"] for item in listed if item["active"]] == [synthetic]


def test_a_dataset_from_another_project_cannot_be_chosen(client) -> None:
    first = create_project(client)
    other = create_project(client)
    foreign = _upload(client, other["id"], ROOT / "survey_small.sav", "survey_small.sav")

    response = client.put(
        f"/api/projects/{first['id']}/datasets/active", json={"dataset_id": foreign}
    )
    assert response.status_code == 404
    patched = client.patch(f"/api/projects/{first['id']}", json={"active_dataset_id": foreign})
    assert patched.status_code == 404
