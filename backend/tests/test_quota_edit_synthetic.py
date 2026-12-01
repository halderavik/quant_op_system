"""Quota limits edited from the panel and sent to Decipher; synthetic data follows the quota plan."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.engines.decipher import compile_decipher
from app.engines.decipher_quota import sheet_limits
from app.engines.quota_targets import targets_from_plan
from app.main import create_app
from app.repositories.records import ArtifactRepository, DatasetRepository, ProjectRepository
from app.schemas.decipher import QuotaSheet
from app.schemas.expression import Comparison
from app.schemas.questionnaire import QuotaCell, QuotaMarker, QuotaPlan, QuotaTable
from app.services import decipher_launch
from app.services.decipher_launch import DecipherRequestError, set_quota_limits
from app.services.execute import load_frame
from app.services.synthetic_run import run_synthetic
from tests.conftest import create_project
from tests.test_decipher_launch import _API_KEY, _BASE, _patch_transport, _settings
from tests.test_decipher_quotas import _document

LABELS = {"S1": "S1", "S2": "S2", "Q1": "Q1"}


# ------------------------------------------------------------------ synthetic data


def test_the_plan_becomes_one_set_of_cells_per_question() -> None:
    targets, notes = targets_from_plan(_document().quotas, LABELS, {"S2"})

    assert [(t.question, t.label, t.code, t.lower, t.upper, t.share) for t in targets] == [
        ("S1", "Male", "1", None, None, 0.5),
        ("S1", "Female", "2", None, None, 0.5),
        ("S2", "18-34", None, None, 34.0, 0.5),
        ("S2", "35+", None, 35.0, None, 0.5),
    ]
    assert notes == [
        "Quota Age x Gender is nested; synthetic data matches each question's totals, "
        "not every combined cell."
    ]


def test_open_cells_share_what_the_total_leaves_and_lists_split_their_share() -> None:
    plan = QuotaPlan(
        total=300,
        markers=[
            QuotaMarker(id="Drinkers", when=Comparison(op="eq", ref="Q1", value=1)),
            QuotaMarker(id="Others", when=Comparison(op="in", ref="S1", value=[1, 2])),
            QuotaMarker(id="Rest", when=Comparison(op="eq", ref="Q1", value=2)),
            QuotaMarker(id="Segment", when=Comparison(op="eq", ref="HV_SEG", value=1)),
        ],
        tables=[
            QuotaTable(
                id="Coffee",
                cells=[QuotaCell(markers=["Drinkers"], limit=200), QuotaCell(markers=["Rest"])],
            ),
            QuotaTable(id="Both", cells=[QuotaCell(markers=["Others"], limit=10)]),
            QuotaTable(id="Seg", cells=[QuotaCell(markers=["Segment"], limit=10)]),
        ],
    )
    targets, notes = targets_from_plan(plan, LABELS, {"S2"})

    shares = {(t.question, t.code): round(t.share, 3) for t in targets}
    assert shares == {("Q1", "1"): 0.667, ("Q1", "2"): 0.333, ("S1", "1"): 0.5, ("S1", "2"): 0.5}
    assert notes == [
        "Quota Seg is not applied to synthetic data: it counts HV_SEG, which is not an answer "
        "the generator draws."
    ]


def _synthetic_settings(tmp_path) -> Settings:
    return Settings(
        openai_api_key="",
        anthropic_api_key="",
        database_url=f"sqlite:///{(tmp_path / 'studio.db').as_posix()}",
        storage_root=tmp_path / "storage",
        session_db_path=tmp_path / "sessions.db",
        run_tasks_inline=True,
        cors_origins="http://localhost:5173",
        decipher_api_base="",
        decipher_api_key="",
    )


def _run(tmp_path, request: str):
    settings = _synthetic_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        project = create_project(client)
        conversation = client.get(f"/api/projects/{project['id']}/conversations").json()[0]["id"]
    document = _document()
    program = compile_decipher(document)
    db = app.state.session_factory()
    try:
        repo = ArtifactRepository(db)
        for kind, content in (
            ("questionnaire", document.model_dump(mode="json")),
            ("decipher_survey", program.model_dump(mode="json")),
        ):
            repo.create(
                project_id=project["id"],
                artifact_type=kind,
                name=kind,
                content=content,
                content_schema=f"{kind}/1",
                created_by="test",
                validation_status="passed",
            )
        db.commit()
        outcome = asyncio.run(
            run_synthetic(db, app.state.storage, settings, project["id"], conversation, request)
        )
        db.commit()
        saved = ArtifactRepository(db).latest_of_type(project["id"], "synthetic_data")
        dataset = DatasetRepository(db).get(
            ProjectRepository(db).get(project["id"]).active_dataset_id
        )
        frame = load_frame(app.state.storage, dataset)
    finally:
        db.close()
    return outcome, saved.content, frame


def test_synthetic_data_follows_the_programmed_quotas(tmp_path) -> None:
    outcome, report, frame = _run(tmp_path, "Generate 200 synthetic respondents")

    assert report["quota_source"] == "quota_plan"
    assert len(frame) == 200
    assert frame["S1"].value_counts().to_dict() == {1: 100, 2: 100}
    assert int((frame["S2"] <= 34).sum()) == 100
    assert "The quotas follow the programmed quota plan." in outcome["summary"]
    assert any("(the programmed quotas still apply)" in w for w in report["warnings"])


def test_the_quota_total_sets_the_sample_size(tmp_path) -> None:
    _, report, frame = _run(tmp_path, "Generate synthetic data")

    assert report["sample_size"] == 400 and len(frame) == 400


# ------------------------------------------------------------------ editing limits


def test_sheet_limits_keep_percentages_and_their_table_total() -> None:
    limits = sheet_limits(compile_decipher(_document()).quota_sheets)

    assert limits == {
        "Screener/0": "400",
        "/Screener/Male": "50%",
        "/Screener/Female": "50%",
        "/Screener/Male/Young": "100",
        "/Screener/Male/Older": "100",
        "/Screener/Female/Young": "100",
        "/Screener/Female/Older": "100",
        "/Screener/qual": "400",
    }


def _programmed_project(client: TestClient) -> str:
    project = create_project(client)
    saved = client.post(
        f"/api/projects/{project['id']}/questionnaires", json=_document().model_dump(mode="json")
    )
    assert saved.status_code == 200, saved.text
    programmed = client.post(f"/api/projects/{project['id']}/questionnaires/decipher")
    assert programmed.status_code == 200, programmed.text
    return project["id"]


def _limits(gender=(45, 55), young_men=90, total=500) -> dict:
    return {
        "total": total,
        "tables": [
            {"id": "Gender", "cells": [{"percent": gender[0]}, {"percent": gender[1]}]},
            {
                "id": "Age_Gender",
                "cells": [{"limit": young_men}, {"limit": 100}, {"limit": 100}, {"limit": None}],
            },
        ],
    }


def test_saving_limits_rebuilds_quota_xls(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = _programmed_project(client)
        view = client.get(f"/api/projects/{project_id}/decipher/quotas").json()
        saved = client.put(f"/api/projects/{project_id}/decipher/quotas", json=_limits())
        artifacts = client.get(f"/api/projects/{project_id}/artifacts").json()
    assert view["total"] == 400 and view["tables"][0]["percent"] is True
    assert view["tables"][1]["cells"][0] == {
        "groups": ["Male", "18-34"],
        "limit": 100,
        "percent": None,
    }
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["total"] == 500 and body["xml_current"] is True and body["artifact_id"]
    survey = next(a for a in artifacts if a["type"] == "decipher_survey")["latest"]["content"]
    limits = sheet_limits([QuotaSheet.model_validate(sheet) for sheet in survey["quota_sheets"]])
    assert limits["Screener/0"] == "500" and limits["/Screener/Male"] == "45%"
    assert limits["/Screener/Male/Young"] == "90" and limits["/Screener/Female/Older"] == "inf"
    assert limits["/Screener/qual"] == "500"


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        (_limits(gender=(45, 50)), "must add to 100"),
        (_limits(total=None), "need an overall total"),
        ({"total": 400, "tables": [{"id": "Gender", "cells": [{"percent": 50}]}]}, "has 2 cells"),
    ],
)
def test_limits_that_do_not_fit_are_refused(tmp_path, limits, message) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = _programmed_project(client)
        refused = client.put(f"/api/projects/{project_id}/decipher/quotas", json=limits)
    assert refused.status_code == 422
    assert message in json.dumps(refused.json())


def test_apply_needs_a_survey_in_decipher(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = _programmed_project(client)
        refused = client.post(f"/api/projects/{project_id}/decipher/quotas/apply")
    assert refused.status_code != 200
    assert "not in Decipher yet" in refused.text


def test_applying_sends_the_saved_limits(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_transport(
        monkeypatch, lambda request: httpx.Response(200, json={"path": "selfserve/9/100"})
    )
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        decipher_launch,
        "set_quota_limits",
        lambda settings, path, limits: sent.append((path, limits)),
    )
    settings = _settings(tmp_path, decipher_api_key=_API_KEY, decipher_api_base=_BASE)
    with TestClient(create_app(settings)) as client:
        project_id = _programmed_project(client)
        uploaded = client.post(f"/api/projects/{project_id}/decipher/upload")
        assert uploaded.status_code == 200, uploaded.text
        client.put(f"/api/projects/{project_id}/decipher/quotas", json=_limits())
        view = client.get(f"/api/projects/{project_id}/decipher/quotas").json()
        applied = client.post(f"/api/projects/{project_id}/decipher/quotas/apply")
    assert view["in_decipher"] is True and view["survey_path"] == "selfserve/9/100"
    assert applied.status_code == 200, applied.text
    assert applied.json()["sent"] == 8
    path, limits = sent[0]
    assert path == "selfserve/9/100" and limits["/Screener/Male"] == "45%"


def test_set_quota_limits_puts_the_limits_and_explains_a_refusal(tmp_path) -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PUT"
        assert request.url.path == "/api/v1/surveys/selfserve/9/100/quota/edit"
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return httpx.Response(200, json={})
        return httpx.Response(400, json={"$error": ["/Screener/Male: Total percentage is 50%"]})

    settings = _settings(tmp_path, decipher_api_key=_API_KEY, decipher_api_base=_BASE)
    transport = httpx.MockTransport(handler)
    set_quota_limits(settings, "selfserve/9/100", {"/Screener/qual": "400"}, transport)
    with pytest.raises(DecipherRequestError) as raised:
        set_quota_limits(settings, "selfserve/9/100", {"/Screener/Male": "50%"}, transport)
    assert bodies[0] == {"limits": {"/Screener/qual": "400"}}
    assert raised.value.message == (
        "Decipher did not accept the quota limits. /Screener/Male: Total percentage is 50%"
    )


# ------------------------------------------------------------------ deleting a project


def test_deleting_a_project_removes_its_learning_records(tmp_path) -> None:
    from app.models.tables import CallRecord, LearningEvent, RevisionProvenance

    app = create_app(_settings(tmp_path))
    with TestClient(app) as client:
        project_id = _programmed_project(client)
        db = app.state.session_factory()
        try:
            revision = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
            revision_id = revision.id
            db.add(
                RevisionProvenance(
                    revision_id=revision_id, artifact_id=revision.artifact_id, project_id=project_id
                )
            )
            db.add(LearningEvent(id="ev-1", project_id=project_id, kind="feedback"))
            db.add(
                CallRecord(
                    id="call-1",
                    revision_id=revision_id,
                    name="n",
                    role="questionnaire",
                    model="m",
                    instructions="",
                    prompt="secret prompt",
                )
            )
            db.commit()
        finally:
            db.close()
        deleted = client.delete(f"/api/projects/{project_id}", params={"confirm": "true"})
        db = app.state.session_factory()
        try:
            left = [
                db.query(model).count() for model in (RevisionProvenance, LearningEvent, CallRecord)
            ]
        finally:
            db.close()
    assert deleted.status_code == 200, deleted.text
    assert left == [0, 0, 0]
