"""Thompson-sampling choices that learn from correction cost (learning phase 3).

Two kinds of choice are made this way, both of things a person reviews anyway:

* **Which learned rules to show.** Every relevant rule is weighed against the
  agent's record without it. A rule's posterior is a Beta distribution over reward
  (1 - correction cost) on reviewed drafts that used it. Its prior is centred a
  little above the agent's own record, worth ``PRIOR_DRAFTS`` drafts, so a new
  rule is usually shown (people asked for it) while evidence that it does not help
  holds it back more and more often, long before attribution retires it.
* **Which model an agent role uses**, only among candidates a person listed in
  ``MODEL_CANDIDATES`` (for example ``analysis=claude-sonnet-5-5|claude-haiku-5-5``).
  Each candidate has a Beta posterior over reward on reviewed drafts it produced.
  One draw per task keeps a task on one model.

Analysis settings (cleaning thresholds, significance levels, weighting) are never
chosen this way: exploring them would silently change results between studies.

Rewards are fractional: a draft with cost c adds 1 - c successes and c failures.
"""

import hashlib
import json
import random
from collections import defaultdict
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.learning.provenance import current_trace
from app.models.tables import BanditArm, utcnow

PRIOR_DRAFTS = 4.0
PRIOR_LIFT = 0.02
# Reason: a rule must cost 5 points of reward to count as harmful, not just be no better.
HARM_MARGIN = 0.05
_BINS = 2000
_RNG = random.Random()


def seed(value: int) -> None:
    """Make draws repeatable (tests)."""
    _RNG.seed(value)


def beta_params(
    observed: int, cost: float | None, prior_mean: float, prior_weight: float
) -> tuple[float, float]:
    """Beta parameters from a prior and ``observed`` drafts with mean correction cost ``cost``."""
    mean = min(0.99, max(0.01, prior_mean))
    alpha = prior_weight * mean
    beta = prior_weight * (1 - mean)
    if observed and cost is not None:
        alpha += observed * (1 - cost)
        beta += observed * cost
    return alpha, beta


def sample(alpha: float, beta: float, rng: random.Random | None = None) -> float:
    """One Thompson draw."""
    return (rng or _RNG).betavariate(max(alpha, 1e-3), max(beta, 1e-3))


def stable_rng(*parts: Any) -> random.Random:
    """A generator seeded from ``parts``: the same parts always give the same draws.

    Used for calls whose answers are cached. Seeding by rule, prompt, and posterior
    makes a retried call draw the same rules (so it hits the cache) while different
    prompts, or a posterior that has moved, still get independent draws.
    """
    digest = hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


# ------------------------------------------------------------------ rules


def rule_posteriors(
    stats: dict[str, Any] | None,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Beta parameters of the agent's reward without a rule, and with it.

    Args:
        stats: The rule's attribution (observed_with, cost_with, observed_without, cost_without).

    Returns:
        ``(baseline, rule)``, each an ``(alpha, beta)`` pair.
    """
    stats = stats or {}
    without_n = int(stats.get("observed_without") or 0)
    without_cost = stats.get("cost_without")
    base_mean = 1 - without_cost if without_n and without_cost is not None else 0.9
    base = beta_params(without_n, without_cost, 0.9, 2.0)
    rule = beta_params(
        int(stats.get("observed_with") or 0),
        stats.get("cost_with"),
        base_mean + PRIOR_LIFT,
        PRIOR_DRAFTS,
    )
    return base, rule


def keep_rule(stats: dict[str, Any] | None, stable_key: str = "") -> bool:
    """Whether to show a relevant rule on this call, by Thompson sampling against its baseline.

    Args:
        stats: The rule's attribution (observed_with, cost_with, observed_without, cost_without).
        stable_key: For cached calls, the rule id and prompt; the draw is then repeatable
            for as long as the posterior is unchanged.

    Returns:
        True to show it.
    """
    base, rule = rule_posteriors(stats)
    rng = stable_rng(stable_key, base, rule) if stable_key else None
    return sample(*rule, rng) >= sample(*base, rng)


def prob_worse(stats: dict[str, Any] | None, margin: float = HARM_MARGIN) -> float | None:
    """Posterior probability that a rule lowers reward by more than ``margin``.

    ``P(theta_rule < theta_base - margin)`` under the same Beta posteriors the
    bandit samples from. The baseline is cut into bins of equal width; each bin's
    probability mass is weighted by the rule's CDF at the bin's midpoint minus the
    margin. Working with CDF differences stays accurate when a density is unbounded
    at 0 or 1.

    Args:
        stats: The rule's attribution.
        margin: How much worse counts as harm, in reward (1 - cost).

    Returns:
        A probability, or None when either side has no reviewed drafts.
    """
    stats = stats or {}
    if not stats.get("observed_with") or not stats.get("observed_without"):
        return None
    from scipy.stats import beta as beta_dist

    base, rule = rule_posteriors(stats)
    edges = np.linspace(0.0, 1.0, _BINS + 1)
    mass = np.diff(beta_dist.cdf(edges, *base))
    middles = (edges[:-1] + edges[1:]) / 2
    below = beta_dist.cdf(np.clip(middles - margin, 0.0, 1.0), *rule)
    return float(min(1.0, max(0.0, np.sum(mass * below))))


def record_held_back(rule_ids: list[str]) -> None:
    """Note rules that were relevant but held back on this call."""
    trace = current_trace()
    if trace is not None and rule_ids:
        held = trace.setdefault("held_back", [])
        held.extend(rule_id for rule_id in rule_ids if rule_id not in held)


# ------------------------------------------------------------------ models


def model_candidates(settings: Any) -> dict[str, list[str]]:
    """Candidate models per role from ``MODEL_CANDIDATES`` ("role=a|b;role2=c|d")."""
    text = str(getattr(settings, "model_candidates", "") or "")
    result: dict[str, list[str]] = {}
    for part in text.split(";"):
        if "=" not in part:
            continue
        role, models = part.split("=", 1)
        names = [name.strip() for name in models.split("|") if name.strip()]
        if role.strip() and len(names) >= 2:
            result[role.strip()] = list(dict.fromkeys(names))
    return result


def choose_model(settings: Any, role: str, default: str) -> str:
    """The model for a role on this task: a Thompson draw among listed candidates, else the default.

    The draw is made once per task and recorded in the trace, so provenance and
    rewards tie each draft to the model that wrote it.
    """
    candidates = model_candidates(settings).get(role)
    trace = current_trace()
    if not candidates or trace is None or not getattr(settings, "learning_bandits", True):
        return default
    decisions = trace.setdefault("decisions", {})
    key = f"model:{role}"
    if key in decisions:
        return decisions[key]
    arms = (trace.get("bandit_arms") or {}).get(key, {})
    draws = {}
    for model in candidates:
        arm = arms.get(model) or {}
        draws[model] = sample(
            *beta_params(int(arm.get("observed") or 0), arm.get("mean_cost"), 0.9, 2.0)
        )
    choice = max(draws, key=draws.get)
    decisions[key] = choice
    return choice


def load_arms(db: Session) -> dict[str, dict[str, dict[str, Any]]]:
    """Stored arm statistics by decision and arm, for the task trace."""
    arms: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in db.scalars(select(BanditArm)):
        arms[row.decision][row.arm] = {
            "observed": row.observed,
            "mean_cost": row.mean_cost,
            "pulls": row.pulls,
        }
    return dict(arms)


def refresh_arms(db: Session, episodes: list[dict[str, Any]]) -> int:
    """Recompute every decision arm's pulls and reward from scored drafts.

    Args:
        db: Session.
        episodes: From ``reward.project_episodes``.

    Returns:
        How many arms were stored.
    """
    tallies: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: {"pulls": 0, "costs": []})
    for episode in episodes:
        for decision, arm in (episode.get("decisions") or {}).items():
            tally = tallies[(decision, str(arm))]
            tally["pulls"] += 1
            if episode["observed"]:
                tally["costs"].append(episode["correction_cost"])
    existing = {(row.decision, row.arm): row for row in db.scalars(select(BanditArm))}
    for (decision, arm), tally in tallies.items():
        row = existing.get((decision, arm))
        if row is None:
            row = BanditArm(decision=decision, arm=arm)
            db.add(row)
        costs = tally["costs"]
        row.pulls = tally["pulls"]
        row.observed = len(costs)
        row.mean_cost = round(sum(costs) / len(costs), 4) if costs else None
        row.updated_at = utcnow()
    db.flush()
    return len(tallies)


def arms_payload(db: Session) -> list[dict[str, Any]]:
    """API shape of every decision arm."""
    rows = db.scalars(select(BanditArm).order_by(BanditArm.decision, BanditArm.arm))
    return [
        {
            "decision": row.decision,
            "arm": row.arm,
            "pulls": row.pulls,
            "observed": row.observed,
            "mean_cost": row.mean_cost,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
        for row in rows
    ]
