"""Learning phase 1: provenance of agent work, correction cost, and the replay benchmark."""

import asyncio

from app.learning.provenance import (
    policy_key,
    policy_snapshot,
    record_call,
    record_lessons,
    start_trace,
)
from app.learning.replay import (
    compare_runs,
    create_run,
    execute_run,
    policy_lessons,
    programming_cases,
    resolve_policy,
)
from app.learning.reward import edit_share, flatten
from app.models.tables import ProgrammingLesson, ReplayRun, RevisionProvenance
from app.repositories.records import ArtifactRepository
from app.schemas.questionnaire import Questionnaire
from tests.conftest import create_project


def _q(qid: str, **fields) -> dict:
    return {"id": qid, "type": "single_select", "text": f"Question {qid}", **fields}


def _questionnaire(*questions: dict) -> dict:
    return Questionnaire.model_validate(
        {"id": "qn", "title": "Coffee tracker", "questions": list(questions)}
    ).model_dump(mode="json")


# ------------------------------------------------------------------ edit share


def test_edit_share_is_zero_for_no_change_and_small_for_one_inserted_question() -> None:
    before = {"questions": [{"id": f"Q{i}", "text": f"Question {i}"} for i in range(10)]}
    after = {
        "questions": [
            *before["questions"][:2],
            {"id": "QX", "text": "New"},
            *before["questions"][2:],
        ]
    }
    assert edit_share(before, before) == 0
    # Reason: keyed by id, an insert is one new item, not a shift of every later one.
    assert 0 < edit_share(before, after) <= 0.1
    assert "questions[id=Q3].text" in flatten(before)


def test_edit_share_gives_partial_credit_for_reworded_text_and_ignores_file_ids() -> None:
    reworded = edit_share({"title": "Brand health tracker"}, {"title": "Brand health tracker 2026"})
    assert 0 < reworded < 0.5
    assert (
        edit_share({"title": "A", "export_file_id": "f1"}, {"title": "A", "export_file_id": "f2"})
        == 0
    )
    assert edit_share({"a": 1}, {"b": 2}) == 1


# ------------------------------------------------------------------ provenance


def test_policy_key_follows_models_prompts_and_rules_but_not_call_counts() -> None:
    def key(calls: int, lessons: list[str], model: str = "m1") -> str:
        start_trace("t1")
        for _ in range(calls):
            record_call(
                name="planner", role="questionnaire", model=model, instructions="Plan the logic."
            )
        record_lessons([{"id": lesson, "rule_key": lesson} for lesson in lessons])
        from app.learning.provenance import current_trace

        return policy_key(policy_snapshot(current_trace()))

    assert key(1, ["a"]) == key(3, ["a"])
    assert key(1, ["a"]) != key(1, ["a", "b"])
    assert key(1, ["a"]) != key(1, ["a"], model="m2")


def test_model_calls_and_rules_are_stored_beside_the_agent_revision(client, monkeypatch) -> None:
    from app.agents import sdk
    from app.learning.lessons import lessons_block

    async def fake_model(*_args, **_kwargs):
        return {"ok": True}

    monkeypatch.setattr(sdk, "_run_model", fake_model)
    project = create_project(client)
    factory = client.app.state.session_factory

    async def work() -> str:
        start_trace("task-1", intent="draft_questionnaire")
        await sdk.run_structured(
            client.app.state.settings,
            name="questionnaire_writer",
            instructions="Write a questionnaire.",
            prompt="Brief",
            output_type=dict,
            role="questionnaire",
            session_id="",
        )
        lessons_block(
            [{"id": "L1", "rule_key": "k1", "rule": "Rule", "support": 2, "example": "e"}]
        )
        db = factory()
        revision = ArtifactRepository(db).create(
            project_id=project["id"],
            artifact_type="questionnaire",
            name="Draft",
            content=_questionnaire(_q("Q1")),
            content_schema="questionnaire/1",
            created_by="questionnaire",
        )
        db.commit()
        db.close()
        return revision.artifact_id

    artifact_id = asyncio.run(work())
    rows = client.get(f"/api/artifacts/{artifact_id}/provenance").json()
    assert len(rows) == 1
    row = rows[0]
    assert row["task_id"] == "task-1" and row["created_by"] == "questionnaire"
    assert row["policy"]["lessons"] == ["L1"]
    call = row["policy"]["calls"][0]
    assert (call["name"], call["role"], call["count"]) == (
        "questionnaire_writer",
        "questionnaire",
        1,
    )
    assert "Write a questionnaire" not in str(
        row["policy"]
    )  # Reason: hashes only, never prompt text.
    assert len(row["policy_key"]) == 16


def test_person_saves_get_no_provenance_row(client) -> None:
    project = create_project(client)
    created = client.post(
        f"/api/projects/{project['id']}/artifacts",
        json={"type": "note", "name": "Note", "content": {"text": "hi"}},
    )
    artifact_id = created.json().get("artifact_id") or created.json()["id"]
    assert client.get(f"/api/artifacts/{artifact_id}/provenance").json() == []


# ------------------------------------------------------------------ correction cost


def _artifact_id(response) -> str:
    body = response.json()
    return body.get("artifact_id") or body["id"]


def test_correction_cost_counts_edits_and_ratings_and_skips_unobserved_drafts(client) -> None:
    project = create_project(client)
    draft = {"title": "Report", "sections": [{"id": "s1", "text": "Awareness is high."}]}
    edited = {"title": "Report", "sections": [{"id": "s1", "text": "Awareness rose to 64%."}]}
    created = client.post(
        f"/api/projects/{project['id']}/artifacts",
        json={"type": "note", "name": "Findings", "content": draft, "created_by": "report_writer"},
    )
    artifact_id = _artifact_id(created)
    saved = client.post(
        f"/api/artifacts/{artifact_id}/revisions", json={"content": edited, "expected_version": 1}
    )
    assert saved.status_code == 201, saved.text
    client.post(
        f"/api/artifacts/{artifact_id}/feedback", json={"rating": "down", "note": "Too vague"}
    )
    untouched = client.post(
        f"/api/projects/{project['id']}/artifacts",
        json={"type": "note", "name": "Other", "content": draft, "created_by": "report_writer"},
    )
    assert untouched.status_code == 201

    episodes = client.get(f"/api/artifacts/{artifact_id}/correction-cost").json()
    assert len(episodes) == 1
    episode = episodes[0]
    assert (episode["draft_version"], episode["final_version"], episode["human_edits"]) == (1, 2, 1)
    assert 0 < episode["edit_share"] < 1
    assert episode["rating"] == "down" and episode["observed"]
    assert episode["correction_cost"] == min(1, round(episode["edit_share"] + 0.5, 4))
    assert episode["policy_key"]

    summary = client.get(f"/api/learning/correction-cost?project_id={project['id']}").json()
    assert summary["overall"]["episodes"] == 2
    assert summary["overall"]["observed"] == 1
    assert summary["overall"]["mean_cost"] == episode["correction_cost"]
    observed = client.get(
        f"/api/learning/episodes?project_id={project['id']}&observed_only=true"
    ).json()
    assert [item["artifact_id"] for item in observed] == [artifact_id]


def test_a_downloaded_draft_counts_as_kept_with_no_cost(client) -> None:
    from pathlib import Path

    project = create_project(client)
    fixture = Path(__file__).resolve().parents[2] / "fixtures" / "survey_small.sav"
    with fixture.open("rb") as handle:
        uploaded = client.post(
            f"/api/projects/{project['id']}/files",
            files={"file": ("survey_small.sav", handle, "application/octet-stream")},
        )
    file_id = uploaded.json().get("file_id") or uploaded.json().get("id")
    created = client.post(
        f"/api/projects/{project['id']}/artifacts",
        json={
            "type": "note",
            "name": "Tables",
            "content": {"title": "Tables", "export_file_id": file_id},
            "created_by": "tabspec",
        },
    )
    artifact_id = _artifact_id(created)
    assert client.get(f"/api/files/{file_id}/download").status_code == 200
    episode = client.get(f"/api/artifacts/{artifact_id}/correction-cost").json()[0]
    assert episode["downloaded"] and episode["observed"]
    assert episode["correction_cost"] == 0 and episode["reward"] == 1


# ------------------------------------------------------------------ replay


def _programming_history(client) -> tuple[dict, str]:
    """An imported questionnaire, the planner's logic, and a person's fix before programming."""
    project = create_project(client)
    imported = _questionnaire(
        _q("Q1", programmer_notes=["Randomise the list"]), _q("Q2", programmer_notes=["Optional"])
    )
    planned = _questionnaire(
        _q("Q1", programmer_notes=["Randomise the list"], randomize_options=False),
        _q("Q2", programmer_notes=["Optional"], required=True),
    )
    approved = _questionnaire(
        _q("Q1", programmer_notes=["Randomise the list"], randomize_options=True),
        _q("Q2", programmer_notes=["Optional"], required=False),
    )
    db = client.app.state.session_factory()
    repo = ArtifactRepository(db)
    first = repo.create(
        project_id=project["id"],
        artifact_type="questionnaire",
        name="Questionnaire",
        content=imported,
        content_schema="questionnaire/1",
        created_by="questionnaire_import",
    )
    for content, author in ((planned, "decipher_planner"), (approved, "user")):
        repo.create(
            project_id=project["id"],
            artifact_type="questionnaire",
            name="Questionnaire",
            content=content,
            content_schema="questionnaire/1",
            created_by=author,
            artifact_id=first.artifact_id,
        )
    repo.create(
        project_id=project["id"],
        artifact_type="decipher_survey",
        name="Survey XML",
        content={"xml": "<survey/>"},
        content_schema="decipher/1",
        created_by="decipher",
    )
    db.commit()
    db.close()
    return project, first.artifact_id


def test_replay_cases_are_planner_drafts_that_went_on_to_be_programmed(client) -> None:
    _project, artifact_id = _programming_history(client)
    cases = client.get("/api/learning/replay-cases").json()
    assert cases == [
        {
            "id": f"{artifact_id}:2",
            "project_id": cases[0]["project_id"],
            "artifact_id": artifact_id,
            "input_version": 1,
            "draft_version": 2,
            "accepted_version": 3,
        }
    ]


def test_a_replay_scores_a_policy_against_the_accepted_logic_and_runs_compare(client) -> None:
    _programming_history(client)
    factory = client.app.state.session_factory
    settings = client.app.state.settings

    async def perfect(_settings, document: Questionnaire, _lessons) -> Questionnaire:
        fixed = document.model_copy(deep=True)
        fixed.questions[0].randomize_options = True
        fixed.questions[1].required = False
        return fixed

    async def unchanged(_settings, document: Questionnaire, _lessons) -> Questionnaire:
        return document

    def run(name: str, planner) -> str:
        db = factory()
        replay = create_run(db, "programming_plan", name, resolve_policy(name), "all")
        db.commit()
        db.close()
        asyncio.run(execute_run(factory, settings, replay.id, planner=planner))
        return replay.id

    good, bad = run("current", perfect), run("no_lessons", unchanged)
    detail = client.get(f"/api/learning/replay-runs/{good}").json()
    assert detail["status"] == "completed"
    case = detail["cases"][0]
    assert (case["historical_corrections"], case["replay_corrections"]) == (2, 0)
    assert detail["summary"]["better"] == 1
    # Reason: the unplanned input keeps both defaults, so both corrections are still needed.
    assert (
        client.get(f"/api/learning/replay-runs/{bad}").json()["cases"][0]["replay_corrections"] == 2
    )
    compared = client.get(
        f"/api/learning/replay-runs/compare?baseline={bad}&candidate={good}"
    ).json()
    assert compared["candidate_better"] == 1 and compared["shared_cases"] == 1
    # Reason: both runs can share a clock tick on Windows, so compare without order.
    assert {row["id"] for row in client.get("/api/learning/replay-runs").json()} == {bad, good}

    db = factory()
    rows = db.query(ReplayRun).all()
    assert compare_runs(rows[0], rows[0])["candidate_better"] == 0
    db.close()


def test_a_failing_case_is_reported_without_stopping_the_run(client) -> None:
    _programming_history(client)
    factory = client.app.state.session_factory

    async def broken(*_args):
        raise RuntimeError("model down")

    db = factory()
    replay = create_run(db, "programming_plan", "current", resolve_policy("current"), "all")
    db.commit()
    db.close()
    asyncio.run(execute_run(factory, client.app.state.settings, replay.id, planner=broken))
    detail = client.get(f"/api/learning/replay-runs/{replay.id}").json()
    assert detail["status"] == "completed"
    assert detail["cases"][0]["status"] == "failed" and "model down" in detail["cases"][0]["error"]
    assert detail["summary"] == {"cases": 1, "scored": 0}


def test_replay_never_shows_a_case_the_rules_learned_from_its_own_project(client) -> None:
    project, _artifact_id = _programming_history(client)
    db = client.app.state.session_factory()
    for lesson_id, source in (("own", project["id"]), ("other", "another-project")):
        db.add(
            ProgrammingLesson(
                id=lesson_id,
                rule=f"Rule {lesson_id}",
                rule_key=lesson_id,
                source_project_id=source,
            )
        )
    db.commit()
    shown = policy_lessons(db, resolve_policy("current"), project["id"])
    assert [lesson["id"] for lesson in shown] == ["other"]
    assert policy_lessons(db, resolve_policy("no_lessons"), project["id"]) == []
    assert len(programming_cases(db, "holdout")) + len(programming_cases(db, "tuning")) == 1
    assert db.query(RevisionProvenance).filter_by(created_by="decipher_planner").count() == 1
    db.close()


def test_starting_a_replay_needs_a_model_key(client, monkeypatch) -> None:
    monkeypatch.setattr(client.app.state.settings, "anthropic_api_key", "")
    response = client.post("/api/learning/replay-runs", json={"policy_name": "current"})
    assert response.status_code == 400
    assert "model API key" in response.text


def test_background_work_gets_its_own_trace_and_restores_the_callers() -> None:
    from app.learning.provenance import clear_trace, current_trace, trace_scope

    chat = start_trace("chat-task")
    with trace_scope(None, background="report_plan_refresh") as background:
        assert current_trace() is background
        assert background["task_id"] is None
        start_trace("nested-task")  # a task run inline inside the scope
    assert current_trace() is chat
    clear_trace()
    with trace_scope("task-2"):
        pass
    assert current_trace() is None


def test_a_background_report_refresh_has_its_own_trace_with_the_projects_rules(
    client, monkeypatch
) -> None:
    import uuid

    from app.learning.provenance import current_trace
    from app.models.tables import LearnedRule
    from app.services import report_plan_run, report_triggers
    from tests.conftest import create_project

    project_id = create_project(client)["id"]
    db = client.app.state.session_factory()
    db.add(
        LearnedRule(
            id=str(uuid.uuid4()),
            stage="report_plan",
            rule="Open every deck with the objectives slide",
            rule_key="deck objectives open slide",
            scope="house",
            projects=["a", "b", "c"],
        )
    )
    db.commit()
    db.close()
    seen: dict = {}

    async def _refresh(_db, _settings, _project_id, stage="", storage=None):
        trace = current_trace()
        seen["task_id"] = trace["task_id"]
        seen["labels"] = trace["labels"]
        seen["rules"] = [rule["stage"] for rule in trace.get("rules_pool") or []]

    monkeypatch.setattr(report_plan_run, "refresh_plan", _refresh)
    chat = start_trace("chat-task")
    asyncio.run(
        report_triggers.quiet_refresh(
            client.app.state.settings,
            client.app.state.session_factory,
            client.app.state.storage,
            project_id,
            "draft",
        )
    )
    assert seen == {
        "task_id": None,
        "labels": {"background": "report_plan_refresh", "stage": "draft"},
        "rules": ["report_plan"],
    }
    assert current_trace() is chat
