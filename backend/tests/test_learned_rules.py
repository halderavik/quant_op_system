"""Learning phase 2: rules for every agent, learned from corrections, scoped, used, and judged."""

import asyncio

import pytest

from app.learning import rules as rules_module
from app.learning.bandits import prob_worse
from app.learning.provenance import current_trace, start_trace
from app.learning.rules import (
    WrittenRule,
    applicable_rules,
    distill_pending,
    leaf_changes,
    load_task_rules,
    pending_corrections,
    prepare_task_rules,
    refresh_attribution,
    stats_payload,
    with_rules,
)
from app.models.tables import LearnedRule, ProgrammingLesson, RuleStats
from tests.conftest import create_project

DRAFT = {"title": "Findings", "sections": [{"id": "s1", "text": "Awareness is high."}]}
EDITED = {"title": "Findings", "sections": [{"id": "s1", "text": "Awareness is 64% (n=400)."}]}


def _artifact_id(response) -> str:
    body = response.json()
    return body.get("artifact_id") or body["id"]


def _agent_draft_edited(
    client, project_id: str, author: str = "report_writer", kind: str = "report"
) -> str:
    created = client.post(
        f"/api/projects/{project_id}/artifacts",
        json={"type": kind, "name": "Findings", "content": DRAFT, "created_by": author},
    )
    assert created.status_code == 201, created.text
    artifact_id = _artifact_id(created)
    saved = client.post(
        f"/api/artifacts/{artifact_id}/revisions", json={"content": EDITED, "expected_version": 1}
    )
    assert saved.status_code == 201, saved.text
    return artifact_id


def _writer(
    rule: str = "Always give the percentage and base size behind a headline.", specific=False
):
    async def write(_settings, corrections, _session_id):
        return [
            WrittenRule(
                correction=index, rule=rule, applies_when="report headlines", specific=specific
            )
            for index, _item in enumerate(corrections)
        ]

    return write


def _session(client):
    return client.app.state.session_factory()


# ------------------------------------------------------------------ corrections


def test_leaf_changes_name_what_changed() -> None:
    assert leaf_changes(DRAFT, EDITED) == [
        "sections[id=s1].text: Awareness is high. -> Awareness is 64% (n=400)."
    ]
    assert leaf_changes(DRAFT, DRAFT) == []


def test_only_corrections_to_agent_work_are_pending(client) -> None:
    project = create_project(client)
    _agent_draft_edited(client, project["id"])
    _agent_draft_edited(client, project["id"], author="user")  # a person's own work
    _agent_draft_edited(client, project["id"], author="decipher_planner")
    rated = client.post(
        f"/api/projects/{project['id']}/artifacts",
        json={"type": "analysis", "name": "Drivers", "content": {"x": 1}, "created_by": "analysis"},
    )
    client.post(
        f"/api/artifacts/{_artifact_id(rated)}/feedback",
        json={"rating": "down", "note": "Use Shapley regression for drivers"},
    )
    db = _session(client)
    corrections, events = pending_corrections(db, project["id"])
    assert sorted(item["stage"] for item in corrections) == ["analysis", "report"]
    report = next(item for item in corrections if item["stage"] == "report")
    assert report["changes"] == leaf_changes(DRAFT, EDITED)
    feedback = next(item for item in corrections if item["stage"] == "analysis")
    assert feedback["words"] == "Use Shapley regression for drivers"
    assert feedback["kind"].startswith("rated not helpful")
    assert len(events) >= 3
    db.close()


def test_a_thumbs_up_with_a_reason_teaches_what_to_keep_doing(client) -> None:
    """A helpful rating's reason is learned from; a bare thumbs up is not."""
    project = create_project(client)
    ids = []
    for name in ("Drivers", "Segments"):
        made = client.post(
            f"/api/projects/{project['id']}/artifacts",
            json={"type": "analysis", "name": name, "content": {"x": 1}, "created_by": "analysis"},
        )
        ids.append(_artifact_id(made))
    client.post(
        f"/api/artifacts/{ids[0]}/feedback",
        json={"rating": "up", "note": "Showing the base size on every chart was right"},
    )
    client.post(f"/api/artifacts/{ids[1]}/feedback", json={"rating": "up"})
    db = _session(client)
    corrections, _events = pending_corrections(db, project["id"])
    assert [(item["kind"], item["words"]) for item in corrections] == [
        (
            "rated helpful (the words say what to keep doing)",
            "Showing the base size on every chart was right",
        )
    ]
    seen: list[list[dict]] = []

    async def write(settings, items, session_id):
        seen.append(items)
        return [WrittenRule(correction=0, rule="Show the base size on every chart.")]

    assert (
        asyncio.run(distill_pending(db, client.app.state.settings, project["id"], writer=write))
        == 1
    )
    assert seen[0][0]["kind"].startswith("rated helpful")
    assert db.query(LearnedRule).one().rule == "Show the base size on every chart."
    db.close()


def test_a_reason_on_a_programmed_survey_becomes_a_programming_lesson(client) -> None:
    """Rating the Decipher survey teaches the planner, not an agent rule; a bare rating teaches nothing."""
    project = create_project(client)
    ids = []
    for name in ("Survey A", "Survey B", "Survey C"):
        made = client.post(
            f"/api/projects/{project['id']}/artifacts",
            json={
                "type": "decipher_survey",
                "name": name,
                "content": {"xml": "<survey/>"},
                "created_by": "decipher_planner",
            },
        )
        ids.append(_artifact_id(made))
    reasons = {
        "down": "Put the attention check halfway through, not at the end",
        "up": "Grouping the brand grids on one page worked well",
    }
    client.post(
        f"/api/artifacts/{ids[0]}/feedback", json={"rating": "down", "note": reasons["down"]}
    )
    client.post(f"/api/artifacts/{ids[1]}/feedback", json={"rating": "up", "note": reasons["up"]})
    client.post(f"/api/artifacts/{ids[2]}/feedback", json={"rating": "up"})
    db = _session(client)
    corrections, events = pending_corrections(db, project["id"])
    assert [(item["stage"], item["rating"], item["words"]) for item in corrections] == [
        ("decipher_survey", "down", reasons["down"]),
        ("decipher_survey", "up", reasons["up"]),
    ]
    seen: list[list[dict]] = []

    async def no_agent_rules(settings, items, session_id):
        raise AssertionError("survey ratings must not go to the agent rule writer")

    def write_lessons(pairs):
        seen.append(pairs)
        return {
            0: "Place the attention check near the middle of the survey.",
            1: "Keep related brand grids together on one page.",
        }

    count = asyncio.run(
        distill_pending(
            db,
            client.app.state.settings,
            project["id"],
            writer=no_agent_rules,
            lesson_writer=write_lessons,
        )
    )
    assert count == 2
    assert [pair["field"] for pair in seen[0]] == [
        "rated not helpful (the words say what to change)",
        "rated helpful (the words say what to keep doing)",
    ]
    assert [pair["instruction"] for pair in seen[0]] == [reasons["down"], reasons["up"]]
    lessons = db.query(ProgrammingLesson).order_by(ProgrammingLesson.rule).all()
    assert [(lesson.stage, lesson.rule) for lesson in lessons] == [
        ("programming", "Keep related brand grids together on one page."),
        ("programming", "Place the attention check near the middle of the survey."),
    ]
    assert all(lesson.source_project_id == project["id"] for lesson in lessons)
    assert db.query(LearnedRule).count() == 0
    assert pending_corrections(db, project["id"]) == ([], [])
    db.close()


def test_survey_wide_lessons_reach_every_batch_of_questions() -> None:
    """A lesson from a rating shares no words with a question, but still reaches the planner."""
    from app.learning.lessons import RATING_FIELDS, relevant_to_text

    lessons = [
        {
            "id": "a",
            "rule_key": "a",
            "rule": "Place the attention check near the middle of the survey.",
            "example": "Put it halfway",
            "field": RATING_FIELDS["down"],
            "question_type": "",
            "support": 1,
        },
        {
            "id": "b",
            "rule_key": "b",
            "rule": "Rotate brand lists.",
            "example": "Rotate",
            "field": "randomize_options",
            "question_type": "",
            "support": 1,
        },
    ]
    chosen = relevant_to_text(lessons, "How old are you? Under 18 terminate.")
    assert [lesson["id"] for lesson in chosen] == ["a"]


# ------------------------------------------------------------------ learning and scope


def test_rules_are_learned_once_and_widen_only_as_projects_confirm_them(client) -> None:
    settings = client.app.state.settings
    projects = [create_project(client, f"Study {index}")["id"] for index in range(3)]
    scopes = []
    for project_id in projects:
        _agent_draft_edited(client, project_id)
        db = _session(client)
        assert asyncio.run(distill_pending(db, settings, project_id, writer=_writer())) == 1
        assert pending_corrections(db, project_id)[0] == []
        rule = db.query(LearnedRule).one()
        scopes.append((rule.scope, rule.support))
        db.close()
    assert scopes == [("project", 1), ("study_type", 2), ("house", 3)]


def test_a_specific_rule_never_leaves_its_project(client) -> None:
    settings = client.app.state.settings
    for index in range(3):
        project_id = create_project(client, f"Client study {index}")["id"]
        _agent_draft_edited(client, project_id)
        db = _session(client)
        asyncio.run(distill_pending(db, settings, project_id, writer=_writer(specific=True)))
        db.close()
    db = _session(client)
    rule = db.query(LearnedRule).one()
    assert (rule.scope, rule.support, len(rule.projects)) == ("project", 3, 3)
    db.close()


def test_one_off_corrections_are_handled_without_a_rule(client) -> None:
    project_id = create_project(client)["id"]
    _agent_draft_edited(client, project_id)

    async def skip_all(_settings, _corrections, _session_id):
        return []

    db = _session(client)
    assert (
        asyncio.run(distill_pending(db, client.app.state.settings, project_id, writer=skip_all))
        == 0
    )
    assert db.query(LearnedRule).count() == 0
    assert pending_corrections(db, project_id)[0] == []
    db.close()


def test_without_a_model_corrections_stay_pending(client, monkeypatch) -> None:
    monkeypatch.setattr(rules_module, "model_available", lambda _settings: False)
    project_id = create_project(client)["id"]
    _agent_draft_edited(client, project_id)
    db = _session(client)
    assert asyncio.run(distill_pending(db, client.app.state.settings, project_id)) == 0
    assert len(pending_corrections(db, project_id)[0]) == 1
    db.close()


def test_rules_apply_by_scope_and_status(client) -> None:
    home = create_project(client, "Home")["id"]
    other = create_project(client, "Other")["id"]
    db = _session(client)
    for rule_id, scope, status in (
        ("p", "project", "active"),
        ("h", "house", "active"),
        ("off", "house", "disabled"),
    ):
        db.add(
            LearnedRule(
                id=rule_id,
                stage="report",
                rule=f"Rule {rule_id}",
                rule_key=rule_id,
                scope=scope,
                status=status,
                projects=[home],
            )
        )
    db.commit()
    assert sorted(rule["id"] for rule in applicable_rules(db, home)) == ["h", "p"]
    assert [rule["id"] for rule in applicable_rules(db, other)] == ["h"]
    db.close()


# ------------------------------------------------------------------ using rules


def _seed_rule(client, project_id: str, stage: str = "report") -> None:
    db = _session(client)
    db.add(
        LearnedRule(
            id="r1",
            stage=stage,
            rule="Give the percentage and base size behind every headline.",
            rule_key="headline-base",
            applies_when="report headlines about brand awareness",
            scope="project",
            projects=[project_id],
        )
    )
    db.commit()
    db.close()


def test_agents_get_their_own_rules_and_provenance_records_them(client) -> None:
    project_id = create_project(client)["id"]
    _seed_rule(client, project_id)
    db = _session(client)
    start_trace("task-1")
    assert load_task_rules(db, project_id) == 1
    db.close()
    text = with_rules(
        "Report writer", "Write the report.", "Headline on brand awareness and base size"
    )
    assert "Give the percentage and base size" in text
    assert current_trace()["lessons"] == {"r1": "headline-base"}
    assert with_rules("Statistical analysis specialist", "Plan.", "brand awareness") == "Plan."
    assert with_rules("Orchestrator", "Route.", "brand awareness headline base") == "Route."


def test_run_structured_sends_the_rules_to_the_model(client, monkeypatch) -> None:
    from app.agents import sdk

    project_id = create_project(client)["id"]
    _seed_rule(client, project_id)
    seen = {}

    async def fake_model(_settings, _model, _name, instructions, *_args):
        seen["instructions"] = instructions
        return {"ok": True}

    monkeypatch.setattr(sdk, "_run_model", fake_model)
    # Reason: with bandits on, a new rule is shown only most of the time.
    monkeypatch.setattr(client.app.state.settings, "learning_bandits", False)

    async def call() -> None:
        db = _session(client)
        start_trace("task-2")
        await prepare_task_rules(db, client.app.state.settings, project_id, "", lambda _m: None)
        db.close()
        await sdk.run_structured(
            client.app.state.settings,
            name="Report writer",
            instructions="Write the report.",
            prompt="Brand awareness headline with base size",
            output_type=dict,
            role="general",
            session_id="",
        )

    asyncio.run(call())
    assert "RULES LEARNED FROM HOW PEOPLE CORRECTED" in seen["instructions"]
    assert "base size behind every headline" in seen["instructions"]


# ------------------------------------------------------------------ attribution


def _episode(
    cost: float,
    rules: list[str],
    at: str = "2030-01-01T00:00:00",
    drafted_by: str = "report_writer",
    held_back: list[str] | None = None,
):
    return {
        "artifact_type": "report" if drafted_by != "decipher_planner" else "questionnaire",
        "observed": True,
        "correction_cost": cost,
        "rules": rules,
        "held_back": held_back or [],
        "drafted_at": at,
        "drafted_by": drafted_by,
    }


def test_attribution_retires_a_learned_rule_that_clearly_hurts(client, monkeypatch) -> None:
    episodes = [_episode(0.6, ["bad"]) for _ in range(5)] + [_episode(0.1, []) for _ in range(5)]
    episodes += [_episode(0.0, ["good"]) for _ in range(5)]
    monkeypatch.setattr(rules_module, "project_episodes", lambda _db: episodes)
    db = _session(client)
    for rule_id in ("bad", "good"):
        db.add(LearnedRule(id=rule_id, stage="report", rule=rule_id, rule_key=rule_id))
    db.commit()
    result = refresh_attribution(db)
    db.commit()
    assert result["retired"] == ["bad"]
    bad, good = db.get(LearnedRule, "bad"), db.get(LearnedRule, "good")
    assert bad.status == "retired" and "more corrections" in bad.retired_reason
    assert good.status == "active"
    stat = db.get(RuleStats, "bad")
    assert (stat.observed_with, stat.observed_without, stat.cost_with) == (5, 10, 0.6)
    assert db.get(RuleStats, "good").delta < 0
    db.close()


def test_attribution_compares_with_held_back_drafts_once_there_are_enough(
    client, monkeypatch
) -> None:
    # Reason: drafts where the rule was not even relevant were easier; only held-back ones compare.
    episodes = [_episode(0.5, ["rule"]) for _ in range(5)]
    episodes += [_episode(0.5, [], held_back=["rule"]) for _ in range(5)]
    episodes += [_episode(0.0, []) for _ in range(20)]
    monkeypatch.setattr(rules_module, "project_episodes", lambda _db: episodes)
    db = _session(client)
    db.add(LearnedRule(id="rule", stage="report", rule="rule", rule_key="rule"))
    db.commit()
    assert refresh_attribution(db)["retired"] == []
    db.commit()
    stat = db.get(RuleStats, "rule")
    assert (stat.observed_without, stat.cost_without, stat.delta) == (5, 0.5, 0.0)
    assert db.get(LearnedRule, "rule").status == "active"
    db.close()


def test_attribution_does_not_retire_on_a_small_noisy_gap(client, monkeypatch) -> None:
    # Reason: ten points worse over five drafts each is within noise; the old rule retired it.
    episodes = [_episode(0.26, ["rule"]) for _ in range(5)]
    episodes += [_episode(0.16, []) for _ in range(5)]
    monkeypatch.setattr(rules_module, "project_episodes", lambda _db: episodes)
    db = _session(client)
    db.add(LearnedRule(id="rule", stage="report", rule="rule", rule_key="rule"))
    db.commit()
    assert refresh_attribution(db)["retired"] == []
    db.commit()
    assert db.get(LearnedRule, "rule").status == "active"
    assert 0.3 < stats_payload(db.get(RuleStats, "rule"))["prob_worse"] < 0.7
    db.close()


def test_harm_probability_grows_with_evidence_and_needs_both_sides() -> None:
    def stats(n_with: int, cost_with: float, n_without: int, cost_without: float) -> dict:
        return {
            "observed_with": n_with,
            "cost_with": cost_with,
            "observed_without": n_without,
            "cost_without": cost_without,
        }

    assert prob_worse(stats(0, 0.0, 10, 0.1)) is None
    assert prob_worse(stats(5, 0.3, 0, 0.0)) is None
    small, large = prob_worse(stats(5, 0.4, 50, 0.1)), prob_worse(stats(60, 0.4, 50, 0.1))
    assert 0.5 < small < large and large > 0.99
    assert prob_worse(stats(60, 0.05, 50, 0.1)) < 0.05


def test_attribution_needs_enough_drafts_and_only_measures_programming_lessons(
    client, monkeypatch
) -> None:
    episodes = [_episode(0.9, ["few"]) for _ in range(2)] + [_episode(0.0, []) for _ in range(6)]
    episodes += [_episode(0.9, ["lesson"], drafted_by="decipher_planner") for _ in range(6)]
    episodes += [_episode(0.0, [], drafted_by="decipher_planner") for _ in range(6)]
    monkeypatch.setattr(rules_module, "project_episodes", lambda _db: episodes)
    db = _session(client)
    db.add(LearnedRule(id="few", stage="report", rule="few", rule_key="few"))
    db.add(ProgrammingLesson(id="lesson", rule="lesson", rule_key="lesson"))
    db.commit()
    assert refresh_attribution(db)["retired"] == []
    db.commit()
    assert db.get(LearnedRule, "few").status == "active"
    assert db.get(ProgrammingLesson, "lesson").status == "active"
    assert db.get(RuleStats, "lesson").delta == pytest.approx(0.9)
    db.close()


# ------------------------------------------------------------------ API


def test_rules_api_lists_switches_and_refreshes(client) -> None:
    project_id = create_project(client)["id"]
    _seed_rule(client, project_id)
    rows = client.get("/api/learning/rules").json()
    assert [row["id"] for row in rows] == ["r1"]
    assert rows[0]["scope"] == "project" and rows[0]["attribution"] is None
    assert (
        client.patch("/api/learning/rules/r1", json={"status": "disabled"}).json()["status"]
        == "disabled"
    )
    assert client.get("/api/learning/rules?status=active").json() == []
    assert client.patch("/api/learning/rules/r1", json={"status": "retired"}).status_code == 422
    assert client.patch("/api/learning/rules/nope", json={"status": "active"}).status_code == 404
    refreshed = client.post("/api/learning/attribution/refresh").json()
    assert refreshed["measured"] == 1
    assert client.get("/api/learning/rules").json()[0]["attribution"]["shown"] == 0
    lessons = client.get("/api/learning/programming-lessons").json()
    assert lessons == []


def test_distill_endpoint_needs_a_model_only_when_corrections_wait(client, monkeypatch) -> None:
    monkeypatch.setattr(rules_module, "model_available", lambda _settings: False)
    assert client.post("/api/learning/rules/distill", json={}).json() == {"pending": 0, "rules": 0}
    project_id = create_project(client)["id"]
    _agent_draft_edited(client, project_id)
    response = client.post("/api/learning/rules/distill", json={"project_id": project_id})
    assert response.status_code == 400


def test_a_follow_up_counts_as_a_correction_only_when_it_redoes_the_analysis() -> None:
    from app.learning.reward import followup_is_correction

    van_westendorp = [{"kind": "report", "variables": ["VW1", "VW2", "VW3", "VW4"]}]
    gabor_granger = [{"kind": "top_box", "variables": ["GG79", "GG99", "GG119"]}]
    redo = [{"kind": "report", "variables": ["VW1", "VW2", "VW3", "VW4", "S1"]}]
    assert not followup_is_correction({"previous": {"plan": van_westendorp}, "plan": gabor_granger})
    assert followup_is_correction({"previous": {"plan": van_westendorp}, "plan": redo})
    assert followup_is_correction({"explicit_followup": True, "plan": gabor_granger})
    assert not followup_is_correction({"previous": {"plan": ["van_westendorp"]}, "plan": ["x"]})


def test_an_added_question_is_one_line_with_its_wording_first() -> None:
    before = {
        "modules": [{"id": "M", "question_ids": ["Q1"]}],
        "questions": [{"id": "Q1", "text": "Age"}],
    }
    after = {
        "modules": [{"id": "M", "question_ids": ["Q1", "Q2"]}],
        "questions": [
            {"id": "Q1", "text": "Age", "exclusive_codes": []},
            {"id": "Q2", "type": "single_select", "text": "Buy again?"},
        ],
    }
    lines = leaf_changes(before, after)
    assert lines[0].startswith('added questions[id=Q2]: {"text": "Buy again?"')
    assert lines[1] == 'modules[id=M].question_ids: ["Q1"] -> ["Q1", "Q2"]'
    assert len(lines) == 2  # Reason: an empty list where nothing was set is not an edit.


def test_a_reworded_rule_confirms_the_one_already_known(client) -> None:
    from app.learning.rules import store_rule

    db = _session(client)
    base = {"stage": "report", "words": "", "changes": [], "study_types": [], "event_id": "e"}
    first = store_rule(
        db,
        {**base, "project_id": "p1"},
        WrittenRule(
            correction=0, rule="Give the percentage and the base size behind every headline."
        ),
    )
    second = store_rule(
        db,
        {**base, "project_id": "p2"},
        WrittenRule(
            correction=0, rule="Behind every headline, give the base size and the percentage."
        ),
    )
    other = store_rule(
        db,
        {**base, "project_id": "p1"},
        WrittenRule(correction=0, rule="Order charts from largest to smallest share."),
    )
    assert second is first and first.support == 2 and first.scope == "study_type"
    assert other is not first
    db.close()


def test_a_backlog_is_read_one_batch_at_a_time_and_the_rest_stays_pending(client) -> None:
    project_id = create_project(client)["id"]
    for _ in range(5):
        _agent_draft_edited(client, project_id)
    seen: list[int] = []

    async def skip_all(_settings, corrections, _session_id):
        seen.append(len(corrections))
        return []

    db = _session(client)
    corrections, examined = pending_corrections(db, project_id, limit=2)
    assert len(corrections) == 2 and len(examined) == 2
    original = rules_module.MAX_CORRECTIONS_PER_BATCH
    rules_module.MAX_CORRECTIONS_PER_BATCH = 2
    try:
        settings = client.app.state.settings
        for _ in range(3):
            asyncio.run(rules_module.distill_pending(db, settings, project_id, writer=skip_all))
    finally:
        rules_module.MAX_CORRECTIONS_PER_BATCH = original
    assert seen == [2, 2, 1]
    assert pending_corrections(db, project_id)[0] == []
    assert all(
        event.distilled_at is not None
        for event in db.query(rules_module.LearningEvent).filter_by(project_id=project_id)
        if event.kind == "report_edit"
    )
    db.close()
