"""Offline simulation of rule choice: Footprint Thompson sampling against general-purpose bandits.

No model is called. A *regime* describes a world fitted to the shape of Quant OS
learning data (stages, relevant rules per draft, how often a draft is reviewed,
zero-heavy correction costs, rating reasons, the scope hierarchy). Each seed draws
one world of rules with true effects and one stream of drafts; every policy sees
the same drafts and the same random events (common random numbers), so the
differences between policies are paired.

The generative model, per draft:

* a stage, a project (harder projects get more background corrections) and the
  rules relevant to it (more popular rules are relevant more often);
* each relevant rule addresses one recurring mistake in one *region* of the
  deliverable (its footprint). The mistake happens with probability ``p_miss``
  when the rule is held back and ``p_hit`` when it is shown; helpful rules have
  ``p_hit < p_miss``, harmful ones the reverse. A mistake costs a Beta-distributed
  share of the draft, and the cost lands in the rule's region;
* some regimes have *side-effect* rules: they help in their own region but cause
  mistakes elsewhere, which the footprint does not see (leakage);
* background corrections that no rule addresses;
* the draft is reviewed with probability ``obs_rate``; a reviewed draft may get a
  rating with a reason, which blames the shown rule whose mistake cost most or,
  for a thumbs up, credits a shown rule whose mistake did not happen. Some
  reasons name the wrong rule.

Regret per draft is the expected extra cost of the rules shown or held back
against the oracle that shows exactly the rules with a negative effect.

Run ``scripts/bandit_simulation.py`` for the full study.
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from app.learning import footprint as fp
from app.learning.bandits import HARM_MARGIN, rule_posteriors

RETIRE_CONFIDENCE = 0.9
MIN_OBSERVED = 5
REFRESH_EVERY = 50
SCOPES = ("project", "study_type", "house")
# Share of helpful, neutral, and harmful rules by scope when scope is informative:
# rules backed by more projects are assumed more often helpful (an assumption, varied
# in the "flat_scope" regime).
SCOPE_MIX = {
    "project": (0.55, 0.27, 0.18),
    "study_type": (0.65, 0.23, 0.12),
    "house": (0.75, 0.20, 0.05),
}
SCOPE_SHARE = (0.6, 0.25, 0.15)


@dataclass(frozen=True)
class Regime:
    """One simulated setting. Defaults are the "active" regime."""

    name: str
    label: str
    horizon: int = 4000
    stages: int = 4
    rules_per_stage: int = 25
    regions_per_stage: int = 8
    projects: int = 35
    relevant_max: int = 8
    obs_rate: float = 0.19
    rating_rate: float = 0.07
    misattribution: float = 0.2
    miss_mean: float = 0.10
    background_hazard: float = 0.45
    help_range: tuple[float, float] = (0.4, 0.9)
    harm_range: tuple[float, float] = (0.03, 0.12)
    side_effect_share: float = 0.0
    side_range: tuple[float, float] = (0.03, 0.10)
    scope_informative: bool = True
    magnitude: tuple[float, float] = (2.0, 12.0)


@dataclass
class World:
    """Rules with their true effects, for one seed."""

    stage: np.ndarray
    region: np.ndarray
    scope: np.ndarray
    p_miss: np.ndarray
    p_hit: np.ndarray
    side: np.ndarray
    delta: np.ndarray
    popularity: list[np.ndarray]
    project_factor: np.ndarray
    project_weight: np.ndarray

    @property
    def rules(self) -> int:
        return len(self.delta)


def mean_magnitude(regime: Regime) -> float:
    a, b = regime.magnitude
    return a / (a + b)


def make_world(regime: Regime, rng: np.random.Generator) -> World:
    """Draw rules, their scopes, footprints, and true effects."""
    count = regime.stages * regime.rules_per_stage
    em = mean_magnitude(regime)
    stage = np.repeat(np.arange(regime.stages), regime.rules_per_stage)
    region = stage * regime.regions_per_stage + rng.integers(0, regime.regions_per_stage, count)
    scope = rng.choice(3, size=count, p=SCOPE_SHARE)
    concentration = 10.0
    p_miss = rng.beta(
        regime.miss_mean * concentration, (1 - regime.miss_mean) * concentration, count
    )
    p_hit = p_miss.copy()
    side = np.zeros(count)
    for index in range(count):
        mix = SCOPE_MIX[SCOPES[scope[index]]] if regime.scope_informative else (0.6, 0.25, 0.15)
        kind = rng.choice(3, p=mix)
        if rng.random() < regime.side_effect_share:
            p_hit[index] = 0.5 * p_miss[index]
            gain = (p_miss[index] - p_hit[index]) * em
            side[index] = min(0.95, (gain + rng.uniform(*regime.side_range)) / em)
        elif kind == 0:
            p_hit[index] = p_miss[index] * (1 - rng.uniform(*regime.help_range))
        elif kind == 2:
            target = rng.uniform(*regime.harm_range)
            p_hit[index] = min(0.95, p_miss[index] + target / em)
    delta = (p_hit - p_miss + side) * em
    popularity = []
    for _ in range(regime.stages):
        weights = (1.0 + np.arange(regime.rules_per_stage)) ** -0.8
        weights = rng.permutation(weights)
        popularity.append(weights / weights.sum())
    project_weight = (1.0 + np.arange(regime.projects)) ** -0.7
    project_weight /= project_weight.sum()
    return World(
        stage=stage,
        region=region,
        scope=scope,
        p_miss=p_miss,
        p_hit=p_hit,
        side=side,
        delta=delta,
        popularity=popularity,
        project_factor=rng.lognormal(0.0, 0.5, regime.projects),
        project_weight=project_weight,
    )


@dataclass
class Draft:
    """Everything random about one draft that does not depend on the policy."""

    stage: int
    project: int
    relevant: np.ndarray
    u_event: np.ndarray
    magnitude: np.ndarray
    u_side: np.ndarray
    side_magnitude: np.ndarray
    background: float
    observed: bool
    rated: bool
    u_label: tuple[float, float, float]


def make_drafts(regime: Regime, world: World, rng: np.random.Generator) -> list[Draft]:
    """The stream of drafts for one seed."""
    a, b = regime.magnitude
    drafts = []
    for _ in range(regime.horizon):
        stage = int(rng.integers(regime.stages))
        project = int(rng.choice(regime.projects, p=world.project_weight))
        size = min(regime.relevant_max, 1 + int(rng.binomial(9, 0.5)))
        local = rng.choice(
            regime.rules_per_stage, size=size, replace=False, p=world.popularity[stage]
        )
        relevant = stage * regime.rules_per_stage + np.sort(local)
        hazard = min(0.9, regime.background_hazard * world.project_factor[project])
        background = float(rng.beta(a, b)) if rng.random() < hazard else 0.0
        observed = bool(rng.random() < regime.obs_rate)
        drafts.append(
            Draft(
                stage=stage,
                project=project,
                relevant=relevant,
                u_event=rng.random(size),
                magnitude=rng.beta(a, b, size),
                u_side=rng.random(size),
                side_magnitude=rng.beta(a, b, size),
                background=background,
                observed=observed,
                rated=observed and bool(rng.random() < regime.rating_rate),
                u_label=(float(rng.random()), float(rng.random()), float(rng.random())),
            )
        )
    return drafts


@dataclass
class Feedback:
    """What a reviewed draft tells a policy."""

    stage: int
    rules: np.ndarray
    shown: np.ndarray
    total: float
    local: np.ndarray
    blame: int | None = None
    credit: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def outcome(
    regime: Regime, world: World, draft: Draft, shown: np.ndarray, active: np.ndarray
) -> tuple[float, np.ndarray, int | None, int | None]:
    """Cost of a draft, each relevant rule's local cost, and any rating-reason label."""
    rules = draft.relevant
    hazard = np.where(shown, world.p_hit[rules], world.p_miss[rules])
    event = draft.u_event < hazard
    rule_cost = np.where(event, draft.magnitude, 0.0)
    side_cost = np.where(shown & (draft.u_side < world.side[rules]), draft.side_magnitude, 0.0)
    regions = world.region[rules]
    region_cost: dict[int, float] = {}
    for region, cost in zip(regions.tolist(), rule_cost.tolist(), strict=True):
        region_cost[region] = region_cost.get(region, 0.0) + cost
    total = float(rule_cost.sum() + side_cost.sum() + draft.background)
    local = np.array([region_cost[region] for region in regions.tolist()])
    blame = credit = None
    if draft.rated:
        u_pick, u_wrong, u_name = draft.u_label
        candidates = np.flatnonzero(shown & active)
        if total >= 0.15 and len(candidates):
            costly = candidates[rule_cost[candidates] > 0]
            if u_wrong < regime.misattribution:
                blame = int(candidates[int(u_pick * len(candidates))])
            elif len(costly):
                blame = int(costly[np.argmax(rule_cost[costly])])
        elif total < 0.15 and len(candidates) and u_name < 0.5:
            quiet = candidates[rule_cost[candidates] == 0]
            if u_wrong < regime.misattribution or not len(quiet):
                credit = int(candidates[int(u_pick * len(candidates))])
            else:
                credit = int(quiet[int(u_pick * len(quiet))])
    return total, local, blame, credit


# ------------------------------------------------------------------ policies


def prob_worse_batch(
    base: np.ndarray, rule: np.ndarray, margin: float = HARM_MARGIN, bins: int = 2000
) -> np.ndarray:
    """``bandits.prob_worse`` for many rules at once (same bins, same CDF differences)."""
    from scipy.stats import beta as beta_dist

    edges = np.linspace(0.0, 1.0, bins + 1)
    mass = np.diff(beta_dist.cdf(edges[None, :], base[:, :1], base[:, 1:]), axis=1)
    middles = (edges[:-1] + edges[1:]) / 2
    below = beta_dist.cdf(np.clip(middles - margin, 0.0, 1.0)[None, :], rule[:, :1], rule[:, 1:])
    return np.clip(np.sum(mass * below, axis=1), 0.0, 1.0)


class Policy:
    """Shows a subset of the relevant rules; learns from reviewed drafts.

    Every policy keeps the attribution statistics that production keeps (drafts
    with the rule, held-back drafts, all drafts of the stage), so baselines are
    retired by the production rule (``prob_worse`` at least 0.9 over at least five
    drafts each side).
    """

    name = "policy"

    def __init__(self, regime: Regime, world: World, rng: np.random.Generator) -> None:
        self.regime = regime
        self.world = world
        self.rng = rng
        count = world.rules
        self.n_show = np.zeros(count)
        self.s_show = np.zeros(count)
        self.n_hold = np.zeros(count)
        self.s_hold = np.zeros(count)
        self.n_stage = np.zeros(regime.stages)
        self.s_stage = np.zeros(regime.stages)
        self.retired = np.zeros(count, dtype=bool)

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        raise NotImplementedError

    def learn(self, feedback: Feedback) -> None:
        """Policy-specific learning, after the shared statistics are updated."""

    def update(self, feedback: Feedback) -> None:
        rules, shown, cost = feedback.rules, feedback.shown, feedback.total
        self.n_show[rules[shown]] += 1
        self.s_show[rules[shown]] += cost
        self.n_hold[rules[~shown]] += 1
        self.s_hold[rules[~shown]] += cost
        self.n_stage[feedback.stage] += 1
        self.s_stage[feedback.stage] += cost
        self.learn(feedback)

    def production_stats(self, rule: int) -> dict[str, Any]:
        """The rule's attribution as ``rules.refresh_attribution`` would compute it."""
        n_with = self.n_show[rule]
        if self.n_hold[rule] >= MIN_OBSERVED:
            n_without, s_without = self.n_hold[rule], self.s_hold[rule]
        else:
            stage = self.world.stage[rule]
            n_without = self.n_stage[stage] - n_with
            s_without = self.s_stage[stage] - self.s_show[rule]
        return {
            "observed_with": int(n_with),
            "cost_with": self.s_show[rule] / n_with if n_with else None,
            "observed_without": int(n_without),
            "cost_without": s_without / n_without if n_without else None,
        }

    def retire(self) -> list[int]:
        """Retire rules by the production rule; returns the newly retired."""
        candidates = [
            rule for rule in np.flatnonzero(~self.retired) if self.n_show[rule] >= MIN_OBSERVED
        ]
        params, keep = [], []
        for rule in candidates:
            stats = self.production_stats(int(rule))
            if stats["observed_without"] >= MIN_OBSERVED:
                base, posterior = rule_posteriors(stats)
                params.append((*base, *posterior))
                keep.append(int(rule))
        if not keep:
            return []
        table = np.array(params)
        harm = prob_worse_batch(table[:, :2], table[:, 2:])
        newly = [rule for rule, value in zip(keep, harm, strict=True) if value >= RETIRE_CONFIDENCE]
        self.retired[newly] = True
        return newly


class CurrentTS(Policy):
    """Production: Beta posteriors over 1 - cost, rule against its baseline (``bandits.keep_rule``)."""

    name = "Current TS"

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        shown = np.zeros(len(rules), dtype=bool)
        for index, rule in enumerate(rules.tolist()):
            base, posterior = rule_posteriors(self.production_stats(rule))
            shown[index] = self.rng.beta(*posterior) >= self.rng.beta(*base)
        return shown


class UCB1(Policy):
    """UCB1 per rule on show/hold, rewards 1 - cost of the whole draft (Auer et al., 2002)."""

    name = "UCB1"

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        n1, n0 = self.n_show[rules], self.n_hold[rules]
        total = np.maximum(n1 + n0, 1)
        with np.errstate(divide="ignore", invalid="ignore"):
            index1 = 1 - self.s_show[rules] / n1 + np.sqrt(2 * np.log(total) / n1)
            index0 = 1 - self.s_hold[rules] / n0 + np.sqrt(2 * np.log(total) / n0)
        index1 = np.where(n1 == 0, np.inf, index1)
        index0 = np.where((n0 == 0) & (n1 > 0), np.inf, index0)
        return index1 >= index0


class EpsilonGreedy(Policy):
    """Greedy on mean cost of the whole draft, a random choice with probability 0.1."""

    name = "eps-greedy"
    epsilon = 0.1

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        n1, n0 = self.n_show[rules], self.n_hold[rules]
        with np.errstate(divide="ignore", invalid="ignore"):
            greedy = np.where(
                (n1 > 0) & (n0 > 0),
                self.s_show[rules] / np.maximum(n1, 1) <= self.s_hold[rules] / np.maximum(n0, 1),
                True,
            )
        explore = self.rng.random(len(rules)) < self.epsilon
        return np.where(explore, self.rng.random(len(rules)) < 0.5, greedy)


class EXP3(Policy):
    """EXP3 per rule on show/hold with importance-weighted draft cost (Auer et al., 2002)."""

    name = "EXP3"
    gamma = 0.1

    def __init__(self, regime: Regime, world: World, rng: np.random.Generator) -> None:
        super().__init__(regime, world, rng)
        self.log_weight = np.zeros((world.rules, 2))
        self.last: dict[int, float] = {}

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        weights = self.log_weight[rules]
        weights = np.exp(weights - weights.max(axis=1, keepdims=True))
        p_show = (1 - self.gamma) * weights[:, 0] / weights.sum(axis=1) + self.gamma / 2
        shown = self.rng.random(len(rules)) < p_show
        self.last = {
            int(rule): float(p if show else 1 - p)
            for rule, p, show in zip(rules, p_show, shown, strict=True)
        }
        return shown

    def learn(self, feedback: Feedback) -> None:
        loss = min(1.0, feedback.total)
        for rule, show in zip(feedback.rules.tolist(), feedback.shown.tolist(), strict=True):
            probability = self.last.get(rule)
            if probability:
                self.log_weight[rule, 0 if show else 1] -= self.gamma * loss / probability / 2


class _Linear(Policy):
    """Ridge regression of draft cost on stage, relevance, and shown indicators per rule.

    ``x = [1, stage one-hot, relevant_r for each rule, shown_r for each rule]``, so the
    coefficient of ``shown_r`` is the effect of showing ``r`` where it is relevant.
    """

    def __init__(self, regime: Regime, world: World, rng: np.random.Generator) -> None:
        super().__init__(regime, world, rng)
        self.dim = 1 + regime.stages + 2 * world.rules
        self.a_inv = np.eye(self.dim)
        self.b = np.zeros(self.dim)
        self.theta = np.zeros(self.dim)
        self.scale = regime_noise(regime)

    def shown_index(self, rules: np.ndarray) -> np.ndarray:
        return 1 + self.regime.stages + self.world.rules + rules

    def learn(self, feedback: Feedback) -> None:
        x = np.zeros(self.dim)
        x[0] = 1
        x[1 + feedback.stage] = 1
        x[1 + self.regime.stages + feedback.rules] = 1
        x[self.shown_index(feedback.rules[feedback.shown])] = 1
        ax = self.a_inv @ x
        self.a_inv -= np.outer(ax, ax) / (1 + x @ ax)
        self.b += feedback.total * x
        self.theta = self.a_inv @ self.b


class LinUCB(_Linear):
    """Per-coordinate optimism: show a rule if its effect's lower confidence bound is below 0."""

    name = "LinUCB"

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        index = self.shown_index(rules)
        width = np.sqrt(np.maximum(np.diag(self.a_inv)[index], 0))
        return self.theta[index] - self.scale * width < 0


class LinTS(_Linear):
    """Linear Thompson sampling (Agrawal and Goyal, 2013) on the relevant rules' coefficients."""

    name = "LinTS"

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        index = self.shown_index(rules)
        cov = self.scale**2 * self.a_inv[np.ix_(index, index)]
        draw = self.rng.multivariate_normal(self.theta[index], cov, method="cholesky")
        return draw < 0


class FTS(Policy):
    """Footprint Thompson sampling (``footprint.py``)."""

    name = "FTS"

    def __init__(
        self,
        regime: Regime,
        world: World,
        rng: np.random.Generator,
        localize: bool = True,
        labels: bool = True,
    ) -> None:
        super().__init__(regime, world, rng)
        self.localize = localize
        self.labels = labels
        self.stats = [fp.empty_stats() for _ in range(world.rules)]
        self.priors: dict[tuple[int, int], tuple[float, float]] = {}

    def prior(self, rule: int) -> tuple[float, float]:
        return self.priors.get(
            (int(self.world.stage[rule]), int(self.world.scope[rule])),
            self.priors.get((int(self.world.stage[rule]), -1), (fp.PRIOR_MEAN, fp.PRIOR_SD)),
        )

    def decide(self, draft: Draft, rules: np.ndarray) -> np.ndarray:
        draws = self.rng.random(len(rules))
        return np.array(
            [
                draws[index] < fp.prob_helps(self.stats[rule], self.prior(rule))
                for index, rule in enumerate(rules.tolist())
            ],
            dtype=bool,
        )

    def learn(self, feedback: Feedback) -> None:
        for index, rule in enumerate(feedback.rules.tolist()):
            local = float(feedback.local[index]) if self.localize else feedback.total
            fp.add_draft(
                self.stats[rule], bool(feedback.shown[index]), local, feedback.total - local
            )
        if self.labels and feedback.blame is not None:
            fp.add_label(self.stats[int(feedback.rules[feedback.blame])], blame=True)
        if self.labels and feedback.credit is not None:
            fp.add_label(self.stats[int(feedback.rules[feedback.credit])], blame=False)

    def refresh(self) -> None:
        """Recompute leakage flags and the empirical-Bayes priors by stage and scope."""
        for stats in self.stats:
            if self.localize and not stats["leaky"]:
                stats["leaky"] = fp.leaky(stats)
        priors: dict[tuple[int, int], tuple[float, float]] = {}
        for stage in range(self.regime.stages):
            members = np.flatnonzero(self.world.stage == stage)
            stage_level = fp.stage_prior(self.stats[rule] for rule in members)
            priors[(stage, -1)] = stage_level
            for scope in range(3):
                inside = members[self.world.scope[members] == scope]
                priors[(stage, scope)] = fp.stage_prior(
                    (self.stats[rule] for rule in inside), default=stage_level
                )
        self.priors = priors

    def retire(self) -> list[int]:
        self.refresh()
        newly = []
        for rule in np.flatnonzero(~self.retired).tolist():
            stats = self.stats[rule]
            if min(stats["show"]["n"], stats["hold"]["n"]) < MIN_OBSERVED:
                continue
            # Reason: retirement is permanent, so it uses the rule's own evidence only.
            harm = fp.prob_harm(stats)
            if harm is not None and harm >= RETIRE_CONFIDENCE:
                newly.append(rule)
        self.retired[newly] = True
        return newly


class FTSGlobal(FTS):
    """Ablation: FTS on the whole draft cost (no footprints)."""

    name = "FTS whole cost"

    def __init__(self, regime: Regime, world: World, rng: np.random.Generator) -> None:
        super().__init__(regime, world, rng, localize=False)


class FTSNoLabels(FTS):
    """Ablation: FTS without rating-reason labels."""

    name = "FTS no labels"

    def __init__(self, regime: Regime, world: World, rng: np.random.Generator) -> None:
        super().__init__(regime, world, rng, labels=False)


POLICIES: dict[str, Callable[[Regime, World, np.random.Generator], Policy]] = {
    policy.name: policy
    for policy in (
        FTS,
        FTSGlobal,
        FTSNoLabels,
        CurrentTS,
        UCB1,
        LinUCB,
        LinTS,
        EXP3,
        EpsilonGreedy,
    )
}


# ------------------------------------------------------------------ running


_NOISE: dict[str, float] = {}


def regime_noise(regime: Regime) -> float:
    """Standard deviation of a draft's cost with every rule shown at random (half the time).

    Given to the linear baselines as their noise scale, which is generous: they would
    otherwise have to guess it.
    """
    key = repr(replace(regime, horizon=2000))
    if key not in _NOISE:
        rng = np.random.default_rng(12345)
        world = make_world(regime, rng)
        coin = np.random.default_rng(54321)
        costs = []
        for draft in make_drafts(replace(regime, horizon=2000), world, rng):
            shown = coin.random(len(draft.relevant)) < 0.5
            total, *_ = outcome(regime, world, draft, shown, np.ones(len(shown), dtype=bool))
            costs.append(total)
        _NOISE[key] = float(np.std(costs))
    return _NOISE[key]


def profile(regime: Regime, seed: int = 0, show_share: float = 0.5) -> dict[str, float]:
    """Distribution of reviewed-draft costs when each rule is shown with ``show_share``:
    for checking a regime against the real data it was fitted to."""
    rng = np.random.default_rng(seed)
    world = make_world(regime, rng)
    coin = np.random.default_rng([seed, 9])
    costs, relevant = [], []
    for draft in make_drafts(regime, world, rng):
        shown = coin.random(len(draft.relevant)) < show_share
        total, *_ = outcome(regime, world, draft, shown, np.ones(len(shown), dtype=bool))
        if draft.observed:
            costs.append(total)
        relevant.append(len(draft.relevant))
    values = np.array(costs)
    harmful = world.delta > HARM_MARGIN
    return {
        "reviewed": float(len(values)),
        "mean": float(values.mean()),
        "sd": float(values.std()),
        "zero_share": float(np.mean(values == 0)),
        "above_one": float(np.mean(values > 1)),
        "relevant_mean": float(np.mean(relevant)),
        "helpful_share": float(np.mean(world.delta < 0)),
        "harmful_share": float(np.mean(harmful)),
        "effect_sd": float(world.delta.std()),
    }


def run(regime: Regime, policy_name: str, seed: int, checkpoints: int = 20) -> dict[str, Any]:
    """One policy on one seed's world and drafts.

    Returns:
        Cumulative regret (final and at checkpoints), mean cost, retirement
        timings, and decision time.
    """
    world_rng = np.random.default_rng([seed, 1])
    world = make_world(regime, world_rng)
    drafts = make_drafts(regime, world, world_rng)
    policy = POLICIES[policy_name](regime, world, np.random.default_rng([seed, 2]))
    regret = 0.0
    cost = 0.0
    curve = []
    every = max(1, regime.horizon // checkpoints)
    relevant_count = np.zeros(world.rules, dtype=int)
    retired_at = np.full(world.rules, -1)
    decide_seconds = 0.0
    decisions = 0
    for step, draft in enumerate(drafts, start=1):
        rules = draft.relevant
        relevant_count[rules] += 1
        active = ~policy.retired[rules]
        shown = np.zeros(len(rules), dtype=bool)
        if active.any():
            started = time.perf_counter()
            shown[active] = policy.decide(draft, rules[active])
            decide_seconds += time.perf_counter() - started
            decisions += int(active.sum())
        wrong = shown != (world.delta[rules] < 0)
        regret += float(np.sum(np.abs(world.delta[rules]) * wrong))
        total, local, blame, credit = outcome(regime, world, draft, shown, active)
        cost += total
        if draft.observed and active.any():
            index = np.flatnonzero(active)
            remap = {int(old): new for new, old in enumerate(index)}
            policy.update(
                Feedback(
                    stage=draft.stage,
                    rules=rules[active],
                    shown=shown[active],
                    total=total,
                    local=local[active],
                    blame=remap.get(blame) if blame is not None else None,
                    credit=remap.get(credit) if credit is not None else None,
                )
            )
        if step % REFRESH_EVERY == 0:
            for rule in policy.retire():
                retired_at[rule] = relevant_count[rule]
        if step % every == 0:
            curve.append(regret)
    harmful = world.delta > HARM_MARGIN
    retired = retired_at >= 0
    return {
        "regime": regime.name,
        "policy": policy_name,
        "seed": seed,
        "regret": regret,
        "curve": curve,
        "mean_cost": cost / regime.horizon,
        "harmful": int(harmful.sum()),
        "harmful_retired": int((harmful & retired).sum()),
        "time_to_retire": [int(value) for value in retired_at[harmful & retired]],
        "relevant_harmful": [int(value) for value in relevant_count[harmful]],
        "false_retired": int((retired & (world.delta <= 0)).sum()),
        "helpful_retired": int((retired & (world.delta < 0)).sum()),
        "helpful_retired_cost": float(np.sum(-world.delta[retired & (world.delta < 0)])),
        "decide_us_per_rule": 1e6 * decide_seconds / max(decisions, 1),
        "decide_us_per_draft": 1e6 * decide_seconds / regime.horizon,
    }


def regimes(horizon: int = 4000) -> dict[str, Regime]:
    """The regimes of the study.

    ``today`` is fitted to every reviewed draft so far (mostly downloads kept as
    they were: 89% cost nothing, mean 0.026, standard deviation 0.088; a nonzero
    cost averages 0.24, hence the magnitude Beta(1.95, 6.2)); ``active`` to reviewed
    questionnaire drafts (mean cost 0.15, standard deviation 0.13). No rule was
    shown on any stored draft, so both are fitted with every rule held back
    (``profile(regime, show_share=0)``). The rest vary one assumption of ``active``
    each.
    """
    active = Regime("active", "Active use (questionnaire-like costs)", horizon=horizon)
    return {
        "today": replace(
            active,
            name="today",
            label="Today's mix (89% of drafts cost nothing)",
            miss_mean=0.01,
            background_hazard=0.065,
            magnitude=(1.95, 6.2),
            harm_range=(0.03, 0.15),
        ),
        "active": active,
        "overlap": replace(
            active,
            name="overlap",
            label="Crowded footprints (3 regions per stage)",
            regions_per_stage=3,
        ),
        "leakage": replace(
            active,
            name="leakage",
            label="Leakage (20% of rules harm outside their footprint)",
            side_effect_share=0.2,
        ),
        "ratings": replace(
            active,
            name="ratings",
            label="Rule question on ratings (30% of reviews)",
            rating_rate=0.3,
        ),
        "noisy_labels": replace(
            active,
            name="noisy_labels",
            label="Ratings at 30%, half naming the wrong rule",
            rating_rate=0.3,
            misattribution=0.5,
        ),
        "flat_scope": replace(
            active,
            name="flat_scope",
            label="Scope says nothing about quality",
            scope_informative=False,
        ),
    }


def summarize(values: list[float]) -> dict[str, float]:
    """Mean and 95% t-interval half-width over seeds."""
    from scipy.stats import t

    data = np.asarray(values, dtype=float)
    if len(data) < 2:
        return {"mean": float(data.mean()) if len(data) else math.nan, "ci": math.nan}
    half = float(t.ppf(0.975, len(data) - 1) * data.std(ddof=1) / math.sqrt(len(data)))
    return {"mean": float(data.mean()), "ci": half}
