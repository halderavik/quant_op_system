"""Footprint Thompson sampling (app/learning/footprint.py) and the offline simulation."""

import math
import random

import numpy as np
import pytest
from scipy import integrate, stats

from app.learning import bandits
from app.learning import footprint as fp
from app.learning import simulation as sim
from app.learning.reward import edit_share


def _stats(show: list[tuple[float, float]], hold: list[tuple[float, float]]) -> dict:
    record = fp.empty_stats()
    for local, outside in show:
        fp.add_draft(record, True, local, outside)
    for local, outside in hold:
        fp.add_draft(record, False, local, outside)
    return record


# ------------------------------------------------------------------ footprints


def test_template_drops_list_keys() -> None:
    path = "questions[id=Q1].options[code=2].text"
    assert fp.template(path) == "questions[].options[].text"
    assert fp.in_footprint(path, ["questions[].options*"])
    assert not fp.in_footprint("questions[id=Q1].text", ["questions[].options*"])


def test_local_and_outside_costs_add_up_to_the_edit_share() -> None:
    before = {
        "questions": [
            {"id": "Q1", "text": "How old are you?", "options": [{"code": 1, "label": "Under 18"}]},
            {"id": "Q2", "text": "Which brands do you know?", "type": "multi"},
        ]
    }
    after = {
        "questions": [
            {
                "id": "Q1",
                "text": "How old are you?",
                "options": [{"code": 1, "label": "Under 18"}, {"code": 99, "label": "Prefer not"}],
            },
            {"id": "Q2", "text": "Which of these brands have you heard of?", "type": "multi"},
        ]
    }
    costs = fp.local_costs(
        before, after, {"options": ["questions[].options*"], "wording": ["questions[].text"]}, 0.25
    )
    share = edit_share(before, after)
    for local, outside in costs.values():
        assert local + outside == pytest.approx(share + 0.25, abs=1e-3)
    assert costs["options"][0] > 0
    assert costs["wording"][0] > 0
    assert costs["options"][0] + costs["wording"][0] == pytest.approx(share, abs=1e-3)


# ------------------------------------------------------------------ posterior


def test_no_data_gives_the_prior() -> None:
    mean, variance = fp.effect_posterior(fp.empty_stats(), prior=(-0.01, 0.04))
    assert mean == pytest.approx(-0.01)
    assert variance == pytest.approx(0.04**2)
    assert fp.prob_helps(None, prior=(-0.01, 0.04)) == pytest.approx(stats.norm.cdf(0.01 / 0.04))
    assert fp.prob_harm(None) is None


def test_posterior_mean_lies_between_prior_and_data() -> None:
    record = _stats([(0.30, 0.1)] * 10, [(0.10, 0.1)] * 10)
    mean, variance = fp.effect_posterior(record, prior=(0.0, 0.05))
    assert 0.0 < mean < 0.2
    assert variance < 0.05**2
    assert fp.prob_helps(record) < 0.05


def test_labels_tilt_the_posterior_and_match_numerical_integration() -> None:
    record = _stats([(0.10, 0.0), (0.0, 0.0), (0.05, 0.0)], [(0.04, 0.0), (0.0, 0.0)])
    record["blame"], record["credit"] = 3, 1
    accuracy = 0.75
    mean, variance = fp.effect_posterior(record)
    sd = math.sqrt(variance)
    log_odds = fp.label_log_odds(record, accuracy)
    assert log_odds == pytest.approx(2 * math.log(3))

    def density(delta: float) -> float:
        return stats.norm.pdf(delta, mean, sd) * (math.exp(log_odds) if delta > 0 else 1.0)

    lo, hi = mean - 12 * sd, mean + 12 * sd
    norm = integrate.quad(density, lo, 0)[0] + integrate.quad(density, 0, hi)[0]
    above = integrate.quad(density, 0.05, hi)[0] / norm
    assert fp.prob_above(0.05, mean, variance, log_odds) == pytest.approx(above, rel=1e-6)
    helps = integrate.quad(density, lo, 0)[0] / norm
    assert fp.prob_helps(record, accuracy=accuracy) == pytest.approx(helps, rel=1e-6)
    no_labels = dict(record, blame=0, credit=0)
    assert fp.prob_helps(record) < fp.prob_helps(no_labels)


def test_keep_rule_is_a_draw_with_the_closed_form_probability() -> None:
    record = _stats([(0.12, 0.0)] * 6, [(0.10, 0.0)] * 6)
    rng = random.Random(3)
    shown = sum(fp.keep_rule(record, rng=rng) for _ in range(20000)) / 20000
    assert shown == pytest.approx(fp.prob_helps(record), abs=0.015)


def test_retirement_uses_heavier_t_tails_than_the_normal() -> None:
    record = _stats(
        [(0.40, 0.0), (0.30, 0.0), (0.35, 0.0), (0.45, 0.0), (0.30, 0.0)], [(0.0, 0.0)] * 5
    )
    harm = fp.prob_harm(record)
    mean, variance = fp.effect_posterior(record)
    assert harm is not None and 0.5 < harm < fp.prob_above(fp.HARM_MARGIN, mean, variance)


def test_leakage_switches_to_the_whole_cost() -> None:
    rng = random.Random(1)
    record = fp.empty_stats()
    for _ in range(30):
        fp.add_draft(record, True, rng.uniform(0, 0.02), 0.3 + rng.uniform(0, 0.05))
        fp.add_draft(record, False, rng.uniform(0.05, 0.07), rng.uniform(0, 0.05))
    assert fp.leaky(record)
    local_mean, _ = fp.effect_posterior(record, whole=False)
    whole = fp.effect_posterior(record, whole=True)
    assert local_mean < 0 < whole[0]
    record["leaky"] = True
    assert fp.effect_posterior(record) == pytest.approx(whole, rel=1e-9)
    assert not fp.leaky(_stats([(0.1, 0.2)] * 30, [(0.1, 0.2)] * 30))


def test_stage_prior_needs_enough_rules_and_keeps_a_floor() -> None:
    rng = random.Random(2)
    few = [_stats([(0.1, 0.0)] * 5, [(0.1, 0.0)] * 5) for _ in range(3)]
    assert fp.stage_prior(few) == (fp.PRIOR_MEAN, fp.PRIOR_SD)
    many = []
    for _ in range(40):
        effect = rng.gauss(-0.03, 0.06)
        many.append(
            _stats(
                [(max(0.0, 0.2 + effect + rng.gauss(0, 0.05)), 0.0) for _ in range(40)],
                [(max(0.0, 0.2 + rng.gauss(0, 0.05)), 0.0) for _ in range(40)],
            )
        )
    mean, sd = fp.stage_prior(many)
    assert mean == pytest.approx(-0.03, abs=0.03)
    assert fp.EB_MIN_SD <= sd < 0.12
    same = [_stats([(0.1, 0.0)] * 5, [(0.1, 0.0)] * 5) for _ in range(12)]
    assert fp.stage_prior(same)[1] == pytest.approx(fp.EB_MIN_SD)


# ------------------------------------------------------------------ simulation


@pytest.mark.parametrize(
    "record",
    [
        {"observed_with": 5, "cost_with": 0.26, "observed_without": 5, "cost_without": 0.16},
        {"observed_with": 30, "cost_with": 0.30, "observed_without": 70, "cost_without": 0.16},
        {"observed_with": 10, "cost_with": 0.08, "observed_without": 70, "cost_without": 0.16},
    ],
)
def test_batched_prob_worse_matches_production(record: dict) -> None:
    base, rule = bandits.rule_posteriors(record)
    batched = sim.prob_worse_batch(np.array([base]), np.array([rule]))[0]
    assert batched == pytest.approx(bandits.prob_worse(record), abs=1e-9)


def test_today_regime_is_fitted_to_the_stored_costs() -> None:
    shape = sim.profile(sim.regimes(6000)["today"], show_share=0.0)
    assert shape["zero_share"] == pytest.approx(0.89, abs=0.04)
    assert shape["mean"] == pytest.approx(0.026, abs=0.01)
    assert shape["sd"] == pytest.approx(0.088, abs=0.02)


@pytest.mark.parametrize("policy", list(sim.POLICIES))
def test_every_policy_runs(policy: str) -> None:
    regime = sim.regimes(300)["active"]
    result = sim.run(regime, policy, seed=1)
    assert result["regret"] >= 0
    assert len(result["curve"]) == 20
    assert result["curve"] == sorted(result["curve"])
    assert 0 <= result["harmful_retired"] <= result["harmful"]


def test_runs_repeat_and_share_the_same_drafts() -> None:
    regime = sim.regimes(400)["leakage"]
    timing = {"decide_us_per_rule", "decide_us_per_draft"}
    first = sim.run(regime, "FTS", seed=4)
    again = sim.run(regime, "FTS", seed=4)
    assert {k: v for k, v in again.items() if k not in timing} == {
        k: v for k, v in first.items() if k not in timing
    }
    current = sim.run(regime, "Current TS", seed=4)
    assert current["harmful"] == first["harmful"]
    assert current["relevant_harmful"] == first["relevant_harmful"]


def test_true_effects_match_the_simulated_costs() -> None:
    """Showing a rule changes the expected cost by its delta (Monte Carlo over drafts)."""
    regime = sim.regimes(20000)["leakage"]
    world = sim.make_world(regime, np.random.default_rng(0))
    drafts = sim.make_drafts(regime, world, np.random.default_rng(1))
    rule = int(np.argmax(world.delta))
    gaps = []
    for draft in drafts:
        if rule not in draft.relevant:
            continue
        index = int(np.flatnonzero(draft.relevant == rule)[0])
        active = np.ones(len(draft.relevant), dtype=bool)
        shown = np.zeros(len(draft.relevant), dtype=bool)
        held, local_held, *_ = sim.outcome(regime, world, draft, shown, active)
        shown[index] = True
        with_rule, local_shown, *_ = sim.outcome(regime, world, draft, shown, active)
        gaps.append(with_rule - held)
        assert with_rule >= local_shown.max() - 1e-12
    assert len(gaps) > 300
    assert np.mean(gaps) == pytest.approx(
        world.delta[rule], abs=4 * np.std(gaps) / len(gaps) ** 0.5
    )
