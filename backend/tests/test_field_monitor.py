"""Field monitor: pulling data from Decipher, fieldwork status, quotas, and the first-completes check."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pandas as pd
import pyreadstat
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.engines.field_monitor import (
    QuotaCell,
    Targets,
    question_order,
    respondent_status,
    summarize,
)
from app.main import create_app
from app.services.field_monitor import due, pull_due
from tests.conftest import create_project

XML = """<?xml version="1.0" encoding="UTF-8"?>
<survey xmlns:ss="http://decipherinc.com/ss" name="Test" compat="153">
  <radio label="S1"><title>Age?</title><row label="r1">18-34</row><row label="r2">Under 18</row></radio>
  <radio label="Q1"><title>Gender?</title><row label="r1" value="1">Man</row><row label="r2" value="2">Woman</row></radio>
  <checkbox label="Q2" atleast="1"><title>Brands?</title><row label="r1">A</row><row label="r2">B</row></checkbox>
  <float label="SCORE" where="execute,survey,report"><title>Score</title></float>
  <radio label="Q3"><title>Long grid</title><row label="r1">x</row><col label="c1">1</col></radio>
  <text label="Q4"><title>Why?</title></text>
</survey>"""


def _rows() -> list[dict]:
    rows: list[dict] = []
    day = datetime(2026, 11, 20, 9, 0)
    for i in range(60):  # completes, 20 minutes each
        man = i % 3 != 0
        rows.append({
            "record": i, "uuid": f"c{i}", "status": 3, "qtime": 1200 + i,
            "markers": "qualified," + ("/Gender/Male" if man else "/Gender/Female"),
            "date": (day + timedelta(days=i // 30)).strftime("%m/%d/%Y %H:%M"),
            "S1": 1, "Q1": 1 if man else 2, "Q2r1": 1, "Q2r2": 0, "Q3r1": 1, "Q4": "Because",
        })
    for i in range(40):  # terminated at S1
        rows.append({"record": 100 + i, "status": 1, "qtime": 30, "markers": "term:Age", "S1": 2})
    for i in range(5):
        rows.append({"record": 200 + i, "status": 2, "qtime": 60, "markers": "OQ", "S1": 1, "Q1": 1})
    for i in range(8):  # stopped at the long grid, worked out from their answers
        rows.append({"record": 300 + i, "status": 4, "S1": 1, "Q1": 2, "Q2r1": 1, "Q2r2": 0, "Q3r1": "", "Q4": ""})
    for i in range(2):  # Decipher's own marker says where they left
        rows.append({"record": 400 + i, "status": "4", "markers": "autorecover,_v2_last_Q3", "S1": 1})
    return rows


def test_question_order_skips_computed_variables() -> None:
    assert question_order(XML) == ["S1", "Q1", "Q2", "Q3", "Q4"]


def test_status_from_code_or_markers() -> None:
    assert respondent_status({"status": 3}) == "complete"
    assert respondent_status({"status": "4"}) == "partial"
    assert respondent_status({"markers": "term:Age"}) == "terminated"
    assert respondent_status({"markers": "qualified,/Gender/Male"}) == "complete"


def test_summary_counts_length_incidence_dropoff_and_quotas() -> None:
    summary = summarize(
        _rows(),
        question_order(XML),
        quota={"markers": {"/Gender/Male": {}, "/Gender/Female": {}}, "stopped": {}},
        cells=[QuotaCell(name="Women", variable="Q1", codes=["2"], target=30)],
        targets=Targets(completes=200, incidence=0.85, loi_minutes=15),
        cell_targets={"/Gender/Male": 30},
    )
    counts = summary["counts"]
    assert counts == {"terminated": 40, "overquota": 5, "complete": 60, "partial": 10, "starts": 115}
    assert summary["incidence"] == round(65 / 105, 3)
    assert summary["loi_minutes"] == 20.5
    assert summary["progress"] == 0.3
    assert summary["dropoff"][0] == {"question": "Q3", "count": 10, "share": 1.0}
    cells = {cell["name"]: cell for cell in summary["quotas"]}
    assert cells["/Gender/Male"]["filled"] == 40 and cells["/Gender/Male"]["target"] == 30
    assert cells["/Gender/Female"]["filled"] == 20 and cells["/Gender/Female"]["target"] is None
    assert cells["Women"]["filled"] == 20 and cells["Women"]["share"] == round(20 / 30, 3)
    assert summary["by_day"] == [{"day": "2026-11-20", "completes": 30}, {"day": "2026-11-21", "completes": 30}]
    ids = [check["id"] for check in summary["checks"]]
    assert "loi_long" in ids and "ir_low" in ids and "dropoff_Q3" in ids
    assert "quota_over_/Gender/Male" in ids
    assert "same_S1" in ids  # every complete answered 1 at the screener
    assert "same_Q4" not in ids  # identical open ends are not a coding signal
    assert summary["checks"][0]["level"] == "warning"
    assert "early" not in ids  # 60 completes passes the default check at 50


def test_quiet_survey_has_no_false_alarms() -> None:
    summary = summarize(_rows()[:10], question_order(XML), targets=Targets(loi_minutes=15))
    assert all(check["level"] != "warning" for check in summary["checks"])
    assert any(check["id"] == "early" for check in summary["checks"])


def test_schedule_due() -> None:
    now = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)
    state = {"settings": {"schedule_minutes": 30}, "last_pull": {"at": (now - timedelta(minutes=10)).isoformat()}}
    assert not due(state, now)
    assert due(state, now + timedelta(minutes=25))
    assert not due({"settings": {"schedule_minutes": 0}}, now)


@pytest.fixture
def decipher(tmp_path: Path) -> dict:
    sav = tmp_path / "completes.sav"
    frame = pd.DataFrame({"record": range(60), "Q1": [1 if i % 3 else 2 for i in range(60)]})
    pyreadstat.write_sav(frame, sav, variable_value_labels={"Q1": {1: "Man", 2: "Woman"}})
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
        assert request.headers["x-apikey"] == "test-key"
        assert request.method == "GET"  # a pull never changes anything in Decipher
        path = request.url.path
        if path.endswith("/data"):
            if request.url.params["format"] == "json":
                assert request.url.params["cond"] == "everything"
                return httpx.Response(200, json=_rows())
            return httpx.Response(200, content=sav.read_bytes())
        if path.endswith("/quota"):
            return httpx.Response(200, json={"markers": {"/Gender/Male": {}, "/Gender/Female": {}}})
        if path.endswith("/files/survey.xml"):
            return httpx.Response(200, text=XML)
        return httpx.Response(404, json={})

    return {"transport": httpx.MockTransport(handler), "calls": calls}


@pytest.fixture
def live_client(settings: Settings, decipher: dict) -> TestClient:
    configured = settings.model_copy(
        update={"decipher_api_key": "test-key", "decipher_api_base": "https://example.decipherinc.com/api/v1"}
    )
    app = create_app(configured)
    app.state.decipher_transport = decipher["transport"]
    with TestClient(app) as test_client:
        yield test_client


def test_pull_needs_a_survey_and_a_key(client: TestClient) -> None:
    project = create_project(client, "No survey")
    body = client.get(f"/api/projects/{project['id']}/field-monitor").json()
    assert body["configured"] is False and body["survey_path"] is None
    response = client.post(f"/api/projects/{project['id']}/field-monitor/pull")
    assert response.status_code == 400


def test_pull_from_decipher_updates_the_monitor_and_the_dataset(live_client: TestClient, decipher: dict) -> None:
    project = create_project(live_client, "Field check")
    pid = project["id"]
    bad = live_client.put(f"/api/projects/{pid}/field-monitor", json={"survey_path": "../etc"})
    assert bad.status_code == 400
    saved = live_client.put(
        f"/api/projects/{pid}/field-monitor",
        json={
            "survey_path": "selfserve/1a/123456",
            "schedule_minutes": 30,
            "targets": {"completes": 200, "incidence": 0.7, "loi_minutes": 15},
            "cells": [{"name": "Women", "variable": "Q1", "codes": ["2"], "target": 30}],
        },
    )
    assert saved.status_code == 200, saved.text

    body = live_client.post(f"/api/projects/{pid}/field-monitor/pull").json()
    snapshot = body["snapshot"]
    assert snapshot["counts"]["complete"] == 60
    assert snapshot["dropoff"][0]["question"] == "Q3"  # order read from survey.xml in Decipher
    assert body["last_pull"]["ok"] and "60 completes" in body["last_pull"]["message"]
    assert body["early_check"]["completes"] == 60
    assert any(c["id"] == "loi_long" for c in body["early_check"]["checks"])
    assert snapshot["targets"]["source"] == "set on the Fieldwork tab"

    projects = live_client.get("/api/projects").json()
    active = next(p for p in projects if p["id"] == pid)["active_dataset_id"]
    assert active == body["dataset"]["id"] and body["dataset"]["active"]

    # Same completes again: no new dataset; the first-completes check is kept as it was.
    again = live_client.post(f"/api/projects/{pid}/field-monitor/pull").json()
    assert again["dataset"]["id"] == body["dataset"]["id"]
    assert again["early_check"]["at"] == body["early_check"]["at"]
    assert len(again["history"]) == 2
    assert sum("spss16" in call for call in decipher["calls"]) == 1

    # Changing a target works the snapshot out again without another pull.
    calls = len(decipher["calls"])
    changed = live_client.put(
        f"/api/projects/{pid}/field-monitor",
        json={"survey_path": "selfserve/1a/123456", "targets": {"loi_minutes": 25}},
    ).json()
    assert len(decipher["calls"]) == calls
    assert all(c["id"] != "loi_long" for c in changed["snapshot"]["checks"])


def test_scheduled_pulls_run_when_due(live_client: TestClient) -> None:
    project = create_project(live_client, "Scheduled")
    live_client.put(
        f"/api/projects/{project['id']}/field-monitor",
        json={"survey_path": "selfserve/1a/123456", "schedule_minutes": 15, "import_data": False},
    )
    import asyncio

    pulled = asyncio.run(pull_due(live_client.app))
    assert pulled == [project["id"]]
    body = live_client.get(f"/api/projects/{project['id']}/field-monitor").json()
    assert body["last_pull"]["scheduled"] and body.get("dataset") is None
    assert asyncio.run(pull_due(live_client.app)) == []  # not due again yet


def test_costed_targets_come_from_the_proposal(live_client: TestClient) -> None:
    project = create_project(live_client, "Costed")
    defaults = live_client.get(f"/api/projects/{project['id']}/proposal").json()["defaults"]["inputs"]
    live_client.post(
        f"/api/projects/{project['id']}/proposal",
        json={"inputs": {**defaults, "sample_size": 400, "incidence": 0.35, "loi_minutes": 12}},
    )
    body = live_client.get(f"/api/projects/{project['id']}/field-monitor").json()
    markets = len(defaults.get("markets") or ["x"])
    assert body["costed"]["completes"] == 400 * markets
    assert body["costed"]["incidence"] == 0.35 and body["costed"]["loi_minutes"] == 12


def test_decipher_responses_without_quotas_or_with_server_errors(settings: Settings) -> None:
    from app.services.decipher_data import DecipherDataClient
    from app.services.decipher_launch import DecipherRequestError

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/quota"):
            return httpx.Response(400, json={"$error": "No quotas defined", "$code": 400})
        return httpx.Response(500, json={"$error": "Internal error AssertionError()", "$code": 500})

    configured = settings.model_copy(
        update={"decipher_api_key": "test-key", "decipher_api_base": "https://example.decipherinc.com/api/v1"}
    )
    client = DecipherDataClient(configured, transport=httpx.MockTransport(handler))
    assert client.quota("selfserve/1a/123456") == {}
    with pytest.raises(DecipherRequestError) as raised:
        client.rows("selfserve/1a/123456")
    assert "internal error (HTTP 500)" in raised.value.message and "test-key" not in raised.value.message


def test_looped_questions_match_their_per_item_fields() -> None:
    xml = (
        '<survey><radio label="S1"><title>a</title></radio><loop label="L" vars="item"><block label="B">'
        '<radio label="Q6_[loopvar: label]"><title>b</title></radio></block></loop></survey>'
    )
    order = question_order(xml)
    assert order == ["S1", "Q6"]
    partial = {"status": 4, "S1": 1, "Q6_1": "", "Q6_2": ""}
    summary = summarize([partial], order)
    assert summary["dropoff"][0]["question"] == "Q6"
