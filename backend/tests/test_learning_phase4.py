"""Learning phase 4: kept model calls, graders, and fine-tuning files from corrections."""

import asyncio
import json

from app.learning.datasets import grade_questionnaire, readiness, shape_matches
from app.learning.provenance import start_trace
from app.models.tables import CallRecord, RevisionProvenance
from app.repositories.records import ArtifactRepository
from app.schemas.questionnaire import Questionnaire
from tests.conftest import create_project


def _questionnaire(text: str = "How likely are you to recommend BrewCo?") -> dict:
    return Questionnaire.model_validate(
        {
            "id": "qn",
            "title": "Coffee tracker",
            "questions": [
                {
                    "id": "Q1",
                    "type": "single_select",
                    "text": text,
                    "options": [{"code": 1, "label": "Yes"}],
                }
            ],
        }
    ).model_dump(mode="json")


def _agent_draft(
    client, monkeypatch, store: bool, prompt: str = "Brief: email ana@example.com"
) -> tuple[str, str]:
    from app.agents import sdk

    settings = client.app.state.settings
    draft = _questionnaire()

    async def fake_model(*_args):
        return Questionnaire.model_validate(draft)

    monkeypatch.setattr(sdk, "_run_model", fake_model)
    monkeypatch.setattr(settings, "learning_bandits", False)
    project_id = create_project(client)["id"]
    factory = client.app.state.session_factory

    async def work() -> str:
        trace = start_trace("task-q")
        trace["store_prompts"] = store
        answer = await sdk.run_structured(
            settings,
            name="Questionnaire specialist",
            instructions="Draft a questionnaire.",
            prompt=prompt,
            output_type=Questionnaire,
            role="questionnaire",
            session_id="",
        )
        db = factory()
        revision = ArtifactRepository(db).create(
            project_id=project_id,
            artifact_type="questionnaire",
            name="Draft",
            content=answer.model_dump(mode="json"),
            content_schema="questionnaire/1",
            created_by="questionnaire",
        )
        db.commit()
        db.close()
        return revision.artifact_id

    return project_id, asyncio.run(work())


def test_calls_are_kept_masked_only_when_prompts_are_stored(client, monkeypatch) -> None:
    _project, kept = _agent_draft(client, monkeypatch, store=True)
    _project2, not_kept = _agent_draft(client, monkeypatch, store=False)
    db = client.app.state.session_factory()
    rows = db.query(CallRecord).all()
    assert len(rows) == 1
    assert "ana@example.com" not in rows[0].prompt
    assert rows[0].output["questions"][0]["id"] == "Q1"
    provenance = db.query(RevisionProvenance).filter_by(artifact_id=kept).one()
    assert provenance.policy["call_ids"] == [rows[0].id]
    assert (
        db.query(RevisionProvenance).filter_by(artifact_id=not_kept).one().policy["call_ids"] == []
    )
    db.close()


def test_an_edited_draft_becomes_an_sft_example_and_a_dpo_pair(client, monkeypatch) -> None:
    _project, artifact_id = _agent_draft(client, monkeypatch, store=True)
    edited = _questionnaire("How likely are you to recommend BrewCo to a friend?")
    saved = client.post(
        f"/api/artifacts/{artifact_id}/revisions", json={"content": edited, "expected_version": 1}
    )
    assert saved.status_code == 201, saved.text

    ready = client.get("/api/learning/datasets").json()
    row = next(item for item in ready["agents"] if item["stage"] == "questionnaire")
    assert (row["sft"], row["dpo"], row["ready"]) == (1, 1, False)

    dpo = client.get("/api/learning/datasets/questionnaire?kind=dpo")
    assert dpo.status_code == 200 and dpo.headers["x-example-count"] == "1"
    record = json.loads(dpo.text.strip())
    assert record["input"]["messages"][0] == {"role": "system", "content": "Draft a questionnaire."}
    assert "to a friend" in record["preferred_output"][0]["content"]
    assert "to a friend" not in record["non_preferred_output"][0]["content"]
    sft = json.loads(client.get("/api/learning/datasets/questionnaire?kind=sft").text.strip())
    assert "to a friend" in sft["messages"][-1]["content"]
    assert client.get("/api/learning/datasets/report?kind=dpo").status_code == 404


def test_an_unreviewed_draft_teaches_nothing_and_a_kept_one_is_sft_only(
    client, monkeypatch
) -> None:
    _project, artifact_id = _agent_draft(client, monkeypatch, store=True)
    db = client.app.state.session_factory()
    assert all(row["sft"] == 0 for row in readiness(db))
    db.close()
    client.post(f"/api/artifacts/{artifact_id}/feedback", json={"rating": "up"})
    db = client.app.state.session_factory()
    row = next(item for item in readiness(db) if item["stage"] == "questionnaire")
    assert (row["sft"], row["dpo"]) == (1, 0)
    db.close()


def test_graders_and_shape_checks() -> None:
    assert grade_questionnaire(_questionnaire()) == 1.0
    broken = _questionnaire()
    broken["questions"].append(dict(broken["questions"][0]))  # duplicate id
    assert grade_questionnaire(broken) < 1.0
    assert grade_questionnaire({"nonsense": True}) == 0.0
    assert shape_matches(
        {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}, {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5}
    )
    assert not shape_matches({"headline": "x"}, {"title": "y", "sections": []})


def test_translation_grader_checks_what_the_translator_must_keep() -> None:
    from app.learning.datasets import grade

    content = {
        "segments": [
            {
                "key": "Q1.text",
                "source": "Which of [PIPE IN BRAND] do you know?",
                "text": "Welche [PIPE IN BRAND] kennen Sie?",
            },
            {
                "key": "Q2.text",
                "source": "Spend over 1,000 USD in 12 months?",
                "text": "Mehr als 1.000 USD in 12 Monaten ausgegeben?",
            },
            {"key": "Q3.text", "source": "Rate <b>BrewCo</b>", "text": "Bewerten Sie BrewCo"},
            {"key": "Q4.text", "source": "Age", "text": ""},
        ]
    }
    assert grade("translation", content) == 0.5
    assert grade("translation", {"segments": []}) is None


def test_report_plan_grader_finds_storyline_gaps() -> None:
    from app.learning.datasets import grade

    plan = {
        "title": "Brand health",
        "objectives": [{"id": "o1", "text": "Awareness"}, {"id": "o2", "text": "Usage"}],
        "sections": [
            {
                "id": "s1",
                "title": "Awareness",
                "slides": [
                    {"id": "a", "kind": "distribution", "title": "Aware", "objective_ids": ["o1"]},
                ],
            },
        ],
        "coverage": [{"question_id": "Q9", "slide_ids": []}],
    }
    assert grade("report_plan", plan) == 0.7  # o2 unanswered, Q9 unexplained
    plan["sections"][0]["slides"][0]["objective_ids"] = ["o1", "o2"]
    plan["coverage"][0]["reason"] = "Screener only"
    assert grade("report_plan", plan) == 1.0
    assert grade("report_plan", {"sections": "nonsense"}) == 0.0
