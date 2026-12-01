"""Learning phase 3: Thompson sampling over learned rules and listed candidate models."""

import asyncio

import pytest

from app.learning import bandits
from app.learning.bandits import (
    beta_params,
    choose_model,
    keep_rule,
    model_candidates,
    refresh_arms,
)
from app.learning.provenance import (
    clear_trace,
    current_trace,
    policy_key,
    policy_snapshot,
    start_trace,
)
from app.learning.rules import with_rules
from app.models.tables import BanditArm


def _share_kept(stats: dict | None, draws: int = 2000) -> float:
    bandits.seed(7)
    return sum(keep_rule(stats) for _ in range(draws)) / draws


def test_a_new_rule_is_usually_shown_and_evidence_moves_it() -> None:
    record = {"observed_without": 40, "cost_without": 0.1}
    new = _share_kept({**record, "observed_with": 0, "cost_with": None})
    helps = _share_kept({**record, "observed_with": 20, "cost_with": 0.0})
    hurts = _share_kept({**record, "observed_with": 20, "cost_with": 0.5})
    assert 0.5 < new < 0.95
    assert helps > 0.95
    assert hurts < 0.05
    assert 0.3 < _share_kept(None) < 0.9


def test_beta_params_add_fractional_rewards_to_the_prior() -> None:
    assert beta_params(0, None, 0.9, 2.0) == pytest.approx((1.8, 0.2))
    alpha, beta = beta_params(10, 0.2, 0.5, 2.0)
    assert (round(alpha, 6), round(beta, 6)) == (9.0, 3.0)


def test_with_rules_holds_back_rules_the_bandit_rejects_and_records_them(monkeypatch) -> None:
    trace = start_trace("t")
    trace["bandits"] = True
    trace["rules_pool"] = [
        {
            "id": rule_id,
            "rule_key": rule_id,
            "stage": "report",
            "rule": f"Give the base size for every headline {rule_id}",
            "example": "headline base size",
            "question_type": "",
            "support": 2,
            "stats": {"tag": rule_id},
        }
        for rule_id in ("keep", "drop")
    ]
    monkeypatch.setattr(bandits, "keep_rule", lambda _stats, _key="": False)
    assert with_rules("Report writer", "Write.", "headline base size") == "Write."
    monkeypatch.setattr(bandits, "keep_rule", lambda stats, _key="": stats["tag"] == "keep")
    text = with_rules("Report writer", "Write.", "headline base size")
    assert "RULES LEARNED" in text
    snapshot = policy_snapshot(current_trace())
    assert snapshot["lessons"] == ["keep"] and snapshot["held_back"] == ["drop"]


def test_models_are_chosen_only_among_listed_candidates_once_per_task(settings) -> None:
    settings.model_candidates = "analysis=model-a|model-b; questionnaire=only-one"
    assert model_candidates(settings) == {"analysis": ["model-a", "model-b"]}
    clear_trace()
    assert choose_model(settings, "analysis", "default") == "default"  # no task trace
    trace = start_trace("t")
    trace["bandit_arms"] = {
        "model:analysis": {
            "model-a": {"observed": 50, "mean_cost": 0.6},
            "model-b": {"observed": 50, "mean_cost": 0.0},
        }
    }
    bandits.seed(1)
    first = choose_model(settings, "analysis", "default")
    assert first == "model-b"
    assert all(choose_model(settings, "analysis", "default") == first for _ in range(5))
    assert choose_model(settings, "questionnaire", "default") == "default"
    assert trace["decisions"] == {"model:analysis": "model-b"}
    settings.learning_bandits = False
    start_trace("t2")
    assert choose_model(settings, "analysis", "default") == "default"


def test_decisions_change_the_policy_key_only_when_present() -> None:
    start_trace("t")
    plain = policy_key(policy_snapshot(current_trace()))
    current_trace()["decisions"] = {"model:analysis": "model-b"}
    assert policy_key(policy_snapshot(current_trace())) != plain
    current_trace()["decisions"] = {}
    assert policy_key(policy_snapshot(current_trace())) == plain


def test_arms_are_tallied_from_scored_drafts(client) -> None:
    episodes = [
        {"decisions": {"model:analysis": "a"}, "observed": True, "correction_cost": 0.2},
        {"decisions": {"model:analysis": "a"}, "observed": False, "correction_cost": 0.0},
        {"decisions": {"model:analysis": "b"}, "observed": True, "correction_cost": 0.0},
        {"decisions": {}, "observed": True, "correction_cost": 0.5},
    ]
    db = client.app.state.session_factory()
    assert refresh_arms(db, episodes) == 2
    db.commit()
    row = db.get(BanditArm, ("model:analysis", "a"))
    assert (row.pulls, row.observed, row.mean_cost) == (2, 1, 0.2)
    rows = client.get("/api/learning/bandits").json()
    assert [(row["arm"], row["pulls"]) for row in rows] == [("a", 2), ("b", 1)]
    db.close()


def test_a_chosen_model_is_used_for_the_call(client, monkeypatch) -> None:
    from app.agents import sdk

    settings = client.app.state.settings
    monkeypatch.setattr(settings, "model_candidates", "general=model-x|model-y")
    used = []

    async def fake_model(_settings, model, *_args):
        used.append(model)
        return {"ok": True}

    monkeypatch.setattr(sdk, "_run_model", fake_model)

    async def call() -> str:
        start_trace("t")
        await sdk.run_structured(
            settings,
            name="Report writer",
            instructions="I",
            prompt="P",
            output_type=dict,
            role="general",
            session_id="",
        )
        return current_trace()["decisions"]["model:general"]

    chosen = asyncio.run(call())
    assert used == [chosen] and chosen in {"model-x", "model-y"}


def test_cached_calls_draw_rules_repeatably_but_still_explore() -> None:
    stats = {"observed_without": 40, "cost_without": 0.1, "observed_with": 0, "cost_with": None}
    repeat = {keep_rule(stats, "rule-1:prompt-a") for _ in range(20)}
    assert len(repeat) == 1  # a retried call makes the same choice
    shown = sum(keep_rule(stats, f"rule-1:prompt-{index}") for index in range(2000)) / 2000
    assert abs(shown - _share_kept(stats)) < 0.05  # across prompts it is still Thompson
    moved = {**stats, "observed_with": 20, "cost_with": 0.5}
    assert sum(keep_rule(moved, f"rule-1:prompt-{index}") for index in range(500)) < 25


def test_a_cached_translator_call_builds_the_same_instructions_on_retry() -> None:
    trace = start_trace("t")
    trace["bandits"] = True
    trace["rules_pool"] = [
        {
            "id": f"r{index}",
            "rule_key": f"r{index}",
            "stage": "translation",
            "rule": f"Keep brand names untranslated in survey answer lists {index}",
            "example": "brand names answer lists",
            "question_type": "",
            "support": 2,
            "stats": {"observed_without": 10, "cost_without": 0.2},
        }
        for index in range(8)
    ]
    prompt = "Translate the brand names answer lists"
    from app.learning.rules import RULE_AGENTS

    agent = next(name for name, stage in RULE_AGENTS.items() if stage == "translation")
    first = with_rules(agent, "Translate.", prompt, stable=True)
    assert all(with_rules(agent, "Translate.", prompt, stable=True) == first for _ in range(10))
