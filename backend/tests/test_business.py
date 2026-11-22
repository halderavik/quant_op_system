"""Tier 3: data deliveries with personal details removed, client sign-off, proposals."""

from datetime import date
from io import BytesIO
from pathlib import Path

import pandas as pd
import pyreadstat
import pytest
from fastapi.testclient import TestClient

from app.engines.pii import redact, scan, scrub
from app.engines.proposal import Deliverables, ProposalInputs, build
from app.errors import AppError
from app.schemas.questionnaire import Option, Question, Questionnaire
from tests.conftest import create_project


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "record": [1, 2, 3],
            "uuid": ["a1", "b2", "c3"],
            "email": ["ann@example.com", "bob@example.org", ""],
            "first_name": ["Ann", "Bob", "Cy"],
            "ipAddress": ["10.0.0.1", "10.0.0.2", "10.0.0.3"],
            "Q1": [1.0, 2.0, 1.0],
            "Q2oe": [
                "Great coffee, email me at ann@example.com",
                "Call 07700 900123 if you need",
                "See www.example.com for details",
            ],
        }
    )


VARIABLES = [
    {"name": "record", "label": "Record number"},
    {"name": "uuid", "label": "Participant identifier"},
    {"name": "email", "label": "Email", "is_text": True},
    {"name": "first_name", "label": "First name", "is_text": True},
    {"name": "ipAddress", "label": "IP", "is_text": True},
    {
        "name": "Q1",
        "label": "Q1: Which brand name comes to mind first?",
        "value_labels": {"1.0": "Alpha", "2.0": "Beta"},
    },
    {"name": "Q2oe", "label": "Why?", "is_text": True},
]


def test_scan_finds_identifying_columns_and_details_in_answers() -> None:
    found = scan(_frame(), VARIABLES)
    columns = {item.name: (item.reason, item.kind) for item in found.columns}
    assert columns["email"] == ("email address", "direct")
    assert columns["first_name"][1] == "direct"
    assert columns["ipAddress"] == ("IP address", "direct")
    assert columns["uuid"][1] == "linkage"
    assert "record" not in columns and "Q1" not in columns  # "brand name" in a label is not a name
    assert found.values["Q2oe"] == {"email": 1, "phone": 1, "web address": 1}
    assert "@" not in found.examples["Q2oe"] or "…" in found.examples["Q2oe"]


def test_scrub_removes_columns_and_redacts_answers() -> None:
    found = scan(_frame(), VARIABLES)
    clean, removed = scrub(_frame(), found)
    assert list(clean.columns) == ["record", "Q1", "Q2oe"]
    assert clean.loc[0, "Q2oe"] == "Great coffee, email me at [email removed]"
    assert "[phone removed]" in clean.loc[1, "Q2oe"]
    kept, _ = scrub(_frame(), found, keep_linkage=True)
    assert "uuid" in kept.columns and "email" not in kept.columns
    assert redact(3) == 3


def _upload(client: TestClient, project_id: str, path: Path) -> None:
    frame = _frame()
    pyreadstat.write_sav(
        frame,
        path,
        column_labels=[item["label"] for item in VARIABLES],
        variable_value_labels={"Q1": {1.0: "Alpha", 2.0: "Beta"}},
    )
    with path.open("rb") as handle:
        response = client.post(
            f"/api/projects/{project_id}/files",
            files={"file": (path.name, handle, "application/octet-stream")},
        )
    assert response.status_code == 201, response.text


def test_delivery_writes_a_scrubbed_file_and_logs_it(client: TestClient, tmp_path: Path) -> None:
    project = create_project(client)
    _upload(client, project["id"], tmp_path / "data.sav")
    scan_body = client.get(f"/api/projects/{project['id']}/deliveries/scan").json()
    assert scan_body["rows"] == 3 and len(scan_body["columns"]) == 4
    response = client.post(
        f"/api/projects/{project['id']}/deliveries",
        json={
            "recipient": "Client insights team",
            "purpose": "Final data",
            "delivered_by": "Researcher",
        },
    )
    assert response.status_code == 201, response.text
    entry = response.json()
    assert {item["name"] for item in entry["removed"]} == {
        "email",
        "first_name",
        "ipAddress",
        "uuid",
    }
    assert entry["redacted"]["Q2oe"]["email"] == 1 and len(entry["sha256"]) == 64
    data = client.get(f"/api/files/{entry['file_id']}/download").content
    delivered, meta = pyreadstat.read_sav(BytesIO(data))  # type: ignore[arg-type]
    assert list(delivered.columns) == ["record", "Q1", "Q2oe"]
    assert meta.variable_value_labels["Q1"] == {1.0: "Alpha", 2.0: "Beta"}
    log = client.get(f"/api/projects/{project['id']}/deliveries").json()["deliveries"]
    assert log[0]["recipient"] == "Client insights team"
    bad = client.post(
        f"/api/projects/{project['id']}/deliveries", json={"recipient": "X", "file_format": "xlsx"}
    )
    assert bad.status_code == 400


def test_connectors_send_respondent_data_only_from_a_delivery(
    client: TestClient, tmp_path: Path
) -> None:
    from app.connectors.agent import _file_bytes
    from app.repositories.records import FileRepository

    project = create_project(client)
    _upload(client, project["id"], tmp_path / "data.sav")
    session = client.app.state.session_factory()
    storage = client.app.state.storage
    try:
        raw = next(
            row
            for row in FileRepository(session).list_project(project["id"])
            if row.filename == "data.sav"
        )
        with pytest.raises(AppError) as refused:
            _file_bytes(session, storage, project["id"], raw.id)
        assert refused.value.code == "pii_guard"
    finally:
        session.close()
    entry = client.post(
        f"/api/projects/{project['id']}/deliveries", json={"recipient": "Client"}
    ).json()
    session = client.app.state.session_factory()
    try:
        name, _media, payload = _file_bytes(session, storage, project["id"], entry["file_id"])
        assert name.endswith(".sav") and payload
    finally:
        session.close()


def _questionnaire() -> Questionnaire:
    return Questionnaire(
        id="t",
        title="Coffee Study",
        questions=[
            Question(
                id="Q1",
                type="single_select",
                text="Brand?",
                options=[Option(code=1, label="A"), Option(code=2, label="B")],
            ),
        ],
    )


def test_signoff_tracks_versions_comments_and_decisions(client: TestClient) -> None:
    project = create_project(client)
    base = f"/api/projects/{project['id']}/signoff"
    stages = {row["stage"]: row for row in client.get(base).json()["stages"]}
    assert stages["questionnaire"]["state"] == "not_ready"
    client.post(
        f"/api/projects/{project['id']}/questionnaires",
        json=_questionnaire().model_dump(mode="json"),
    )
    assert client.get(base).json()["stages"][0]["state"] == "not_requested"

    requested = client.post(
        f"{base}/questionnaire/request",
        json={"reviewer": "Client lead", "due": "2026-12-01", "note": "Please review"},
    ).json()
    row = requested["stages"][0]
    assert (
        row["state"] == "pending"
        and row["requested_version"] == 1
        and row["comments"][0]["version"] == 1
    )
    client.post(
        f"{base}/questionnaire/comments",
        json={"author": "Client lead", "text": "Shorten Q1", "anchor": "Q1"},
    )
    changes = client.post(
        f"{base}/questionnaire/decision",
        json={"outcome": "changes_requested", "decided_by": "Client lead"},
    ).json()
    assert changes["stages"][0]["state"] == "changes_requested"

    # The team saves version 2; deciding on the old request is refused until it is requested again.
    client.post(
        f"/api/projects/{project['id']}/questionnaires",
        json=_questionnaire().model_dump(mode="json"),
    )
    client.post(f"{base}/questionnaire/request", json={"reviewer": "Client lead"})
    approved = client.post(
        f"{base}/questionnaire/decision", json={"outcome": "approved", "decided_by": "Client lead"}
    ).json()
    row = approved["stages"][0]
    assert row["state"] == "approved" and row["decision"]["version"] == 2
    assert row["history"][0]["decision"]["outcome"] == "changes_requested"
    assert [c["anchor"] for c in row["comments"]] == ["", "Q1"]

    # A version 3 after approval makes the approval out of date.
    client.post(
        f"/api/projects/{project['id']}/questionnaires",
        json=_questionnaire().model_dump(mode="json"),
    )
    assert client.get(base).json()["stages"][0]["state"] == "approved_outdated"
    client.post(f"{base}/questionnaire/request", json={})
    client.post(
        f"/api/projects/{project['id']}/questionnaires",
        json=_questionnaire().model_dump(mode="json"),
    )
    assert client.get(base).json()["stages"][0]["state"] == "request_outdated"
    stale = client.post(
        f"{base}/questionnaire/decision", json={"outcome": "approved", "decided_by": "Client lead"}
    )
    assert stale.status_code == 409
    assert client.post(f"{base}/nope/request", json={}).status_code == 400


def test_proposal_arithmetic_and_timeline() -> None:
    inputs = ProposalInputs(
        title="Brand health",
        objectives=["Awareness", "Image", "Drivers"],
        markets=["United States", "Germany"],
        sample_size=1000,
        incidence=0.5,
        loi_minutes=15,
        questions=40,
        cost_per_complete=2.5,
        deliverables=Deliverables(open_ends=2),
        start=date(2026, 11, 20),  # a Friday
    )
    result = build(inputs)
    assert result["price"]["lines"][1]["amount"] == 5000.0  # 2,000 completes at 2.50
    assert result["price"]["lines"][2]["item"] == "Translation"
    subtotal = result["price"]["subtotal"]
    assert result["price"]["total"] == round(subtotal * 1.1, 2)
    assert sum(t["cost"] for t in result["tasks"]) == result["price"]["lines"][0]["amount"]
    timeline = result["timeline"]
    assert (
        timeline[0]["start"] == "2026-11-20" and timeline[1]["start"] == "2026-11-23"
    )  # skips the weekend
    assert any(p["phase"] == "Translation and review" for p in timeline)
    assert result["fieldwork_days"] == 8  # 1,000 completes at 125 a day
    for phase in timeline:
        assert (
            date.fromisoformat(phase["start"]).weekday() < 5
            and date.fromisoformat(phase["end"]).weekday() < 5
        )


def test_proposal_defaults_save_export_and_accept(client: TestClient) -> None:
    project = create_project(client, "Coffee Tracker")
    client.post(
        f"/api/projects/{project['id']}/questionnaires",
        json=_questionnaire().model_dump(mode="json"),
    )
    body = client.get(f"/api/projects/{project['id']}/proposal").json()
    assert body["proposal"] is None and body["defaults"]["inputs"]["questions"] == 1
    inputs = {
        **body["defaults"]["inputs"],
        "client": "Example Co",
        "objectives": ["Awareness"],
        "cost_per_complete": 3,
    }
    saved = client.post(f"/api/projects/{project['id']}/proposal", json={"inputs": inputs}).json()
    assert saved["status"] == "draft" and saved["price"]["total"] > 0
    again = client.post(
        f"/api/projects/{project['id']}/proposal",
        json={"inputs": {**inputs, "sample_size": 800}, "artifact_id": saved["artifact_id"]},
    ).json()
    assert again["version"] == 2
    exported = client.post(f"/api/projects/{project['id']}/proposal/{saved['artifact_id']}/export")
    assert exported.status_code == 200, exported.text
    accepted = client.post(
        f"/api/projects/{project['id']}/proposal/{saved['artifact_id']}/accept",
        json={"accepted_by": "Client lead"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"
    projects = client.get("/api/projects").json()
    context = next(p for p in projects if p["id"] == project["id"])["study_context"]
    assert context["plan"]["sample_size"] == 800 and context["objectives"] == ["Awareness"]
    assert context["plan"]["milestones"][0]["phase"] == "Kick-off"
    locked = client.post(
        f"/api/projects/{project['id']}/proposal",
        json={"inputs": inputs, "artifact_id": saved["artifact_id"]},
    )
    assert locked.status_code == 409
