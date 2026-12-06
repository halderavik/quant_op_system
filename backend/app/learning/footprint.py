"""Footprint Thompson sampling: rule choice from the part of a draft each rule is about.

An alternative to the Beta Thompson sampling in ``bandits.py``, designed for how
Quant OS feedback is shaped. It is not used by the app yet; the maths paper
(``docs/learning/learning_maths.tex``, "Footprint Thompson sampling") gives the
derivation, the theorems, and the simulation that compares it with other methods.

The current bandit credits a draft's whole correction cost to every rule shown on
it. The cost of a draft is a sum over its fields (``reward.edit_share``), and a
rule is about some fields only: a rule on answer lists changes answer lists. This
module keeps three things per rule:

* **Footprint.** Path templates of the fields the rule changes, such as
  ``questions[].options[]*``. A rule's *local cost* on a draft is the part of the
  edit share that falls in its footprint; the rest is its *outside cost*. Corrections
  to other fields, made because of other rules or for no rule at all, no longer
  blur the rule's record. The footprint is fixed per rule, so it does not depend
  on whether the rule was shown.
* **Effect posterior.** The effect of showing a rule is ``delta`` = mean local
  cost when shown minus when held back (negative helps). Its posterior is normal:
  a prior from the rules of the same stage and scope (empirical Bayes) combined
  with the observed difference, whose variance uses the measured spread of local
  costs rather than the Bernoulli worst case.
* **Labels from rating reasons.** A reason that blames or credits a rule shown on
  that draft is a noisy sign of ``delta``, right with probability ``accuracy``.

A rule is shown with probability ``P(delta < 0 | data)``: Thompson sampling for
the choice "show or hold back", computed in closed form. It needs one error
function and one uniform draw per rule, against two Beta draws today, and the
probability of harm is a closed form instead of a 2000-bin integral.

If the outside cost differs between shown and held-back drafts, the rule changes
fields outside its footprint (leakage). Once that is clear, the rule is judged on
its whole cost instead, so the estimate stays unbiased.
"""

import math
import random
import re
from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase
from typing import Any

from app.learning.reward import _leaf_change, _unset, flatten

# Prior on a rule's effect before its stage has enough measured rules: a slight
# benefit of the doubt (people asked for the rule), five points of spread.
PRIOR_MEAN = -0.005
PRIOR_SD = 0.05
MIN_PRIOR_SD = 0.005
# Spread of a local cost before any is measured, worth ``VARIANCE_DRAFTS`` drafts.
PRIOR_VARIANCE = 0.02
VARIANCE_DRAFTS = 5.0
# How often a rating reason that names a shown rule is right about its sign.
LABEL_ACCURACY = 0.75
# Leakage: judge a rule on its whole cost once its outside cost differs by this many
# standard errors between shown and held-back drafts, with this many drafts each side.
LEAK_Z = 3.0
LEAK_MIN = 10
# Empirical Bayes needs this many measured rules, each measured this often per side.
# Reason: rules held back often are the ones that looked bad, so the measured rules
# are a biased sample; a floor on the prior's spread keeps a stage's average from
# overriding a rule's own evidence.
EB_MIN_RULES = 10
EB_MIN_DRAFTS = 3
EB_MIN_SD = 0.02
HARM_MARGIN = 0.05
_PATH_INDEX = re.compile(r"\[[^\]]*\]")
_SQRT2 = math.sqrt(2.0)

ARMS = ("show", "hold")
FIELDS = ("n", "local", "local_sq", "outside", "outside_sq", "total_sq")


# ------------------------------------------------------------------ footprints


def template(path: str) -> str:
    """A leaf path without its list keys: ``questions[id=Q1].options[code=2].text`` becomes
    ``questions[].options[].text``."""
    return _PATH_INDEX.sub("[]", path)


def in_footprint(path: str, patterns: Iterable[str]) -> bool:
    """Whether a leaf path falls in a footprint given as ``fnmatch`` patterns over templates."""
    shape = template(path)
    return any(fnmatchcase(shape, pattern) for pattern in patterns)


def local_costs(
    before: dict[str, Any],
    after: dict[str, Any],
    footprints: Mapping[str, Iterable[str]],
    extra_cost: float = 0.0,
) -> dict[str, tuple[float, float]]:
    """Each rule's local and outside cost on one reviewed draft.

    Uses the leaf changes and normaliser of ``reward.edit_share``, so a rule's local
    and outside cost add up to the draft's edit share plus ``extra_cost`` (the
    follow-up and rating parts of the correction cost, which no footprint covers).

    Args:
        before: The agent's draft.
        after: The version people finally left.
        footprints: Footprint patterns by rule id.
        extra_cost: Correction cost that is not an edit (follow-ups, ratings).

    Returns:
        ``(local, outside)`` by rule id.
    """
    old = {path: value for path, value in flatten(before).items() if not _unset(value)}
    new = {path: value for path, value in flatten(after).items() if not _unset(value)}
    scale = max(len(old), len(new), 1)
    changes = {
        path: _leaf_change(old.get(path), new.get(path)) / scale for path in old.keys() | new.keys()
    }
    total = sum(changes.values()) + extra_cost
    result = {}
    for rule_id, patterns in footprints.items():
        patterns = list(patterns)
        local = sum(change for path, change in changes.items() if in_footprint(path, patterns))
        result[rule_id] = (local, total - local)
    return result


# ------------------------------------------------------------------ statistics


def empty_stats() -> dict[str, Any]:
    """Sufficient statistics of one rule: sums per arm, and rating-reason labels."""
    stats: dict[str, Any] = {arm: dict.fromkeys(FIELDS, 0.0) for arm in ARMS}
    stats.update(blame=0, credit=0, leaky=False)
    return stats


def add_draft(stats: dict[str, Any], shown: bool, local: float, outside: float) -> None:
    """Add one reviewed draft on which the rule was relevant (shown or held back)."""
    arm = stats["show" if shown else "hold"]
    arm["n"] += 1
    arm["local"] += local
    arm["local_sq"] += local * local
    arm["outside"] += outside
    arm["outside_sq"] += outside * outside
    arm["total_sq"] += (local + outside) ** 2


def add_label(stats: dict[str, Any], blame: bool) -> None:
    """Add a rating reason that blamed (or credited) the rule on a draft it was shown on."""
    stats["blame" if blame else "credit"] += 1


def _moments(arm: Mapping[str, float], whole: bool) -> tuple[float, float, float]:
    """Count, sum, and sum of squares of the local (or whole) cost on one arm."""
    if whole:
        return arm["n"], arm["local"] + arm["outside"], arm["total_sq"]
    return arm["n"], arm["local"], arm["local_sq"]


def variance_and_freedom(
    stats: Mapping[str, Any], whole: bool = False, prior_variance: float = PRIOR_VARIANCE
) -> tuple[float, float]:
    """Spread of one draft's cost around its arm's mean, shrunk towards ``prior_variance``,
    and its degrees of freedom (prior drafts plus n - 1 per arm)."""
    squares, freedom = VARIANCE_DRAFTS * prior_variance, VARIANCE_DRAFTS
    for name in ARMS:
        n, total, square = _moments(stats[name], whole)
        if n > 1:
            squares += max(0.0, square - total * total / n)
            freedom += n - 1
    return squares / freedom, freedom


def pooled_variance(
    stats: Mapping[str, Any], whole: bool = False, prior_variance: float = PRIOR_VARIANCE
) -> float:
    """Spread of one draft's cost around its arm's mean (see ``variance_and_freedom``)."""
    return variance_and_freedom(stats, whole, prior_variance)[0]


def leaky(stats: Mapping[str, Any]) -> bool:
    """Whether the rule's outside cost clearly differs between shown and held-back drafts."""
    show, hold = stats["show"], stats["hold"]
    if min(show["n"], hold["n"]) < LEAK_MIN:
        return False
    squares = freedom = 0.0
    for arm in (show, hold):
        squares += max(0.0, arm["outside_sq"] - arm["outside"] ** 2 / arm["n"])
        freedom += arm["n"] - 1
    variance = max(squares / max(freedom, 1.0), 1e-9)
    gap = show["outside"] / show["n"] - hold["outside"] / hold["n"]
    error = math.sqrt(variance * (1 / show["n"] + 1 / hold["n"]))
    return abs(gap) >= LEAK_Z * error


def effect_posterior(
    stats: Mapping[str, Any],
    prior: tuple[float, float] = (PRIOR_MEAN, PRIOR_SD),
    prior_variance: float = PRIOR_VARIANCE,
    whole: bool | None = None,
) -> tuple[float, float]:
    """Normal posterior of a rule's effect on cost (negative helps): mean and variance.

    Args:
        stats: The rule's sufficient statistics.
        prior: Mean and standard deviation of the effect before data (its stage's).
        prior_variance: Prior spread of one draft's cost.
        whole: Judge the whole cost instead of the local one; by default only when the
            rule is marked leaky.
    """
    whole = bool(stats.get("leaky")) if whole is None else whole
    mean, sd = prior
    precision = 1.0 / max(sd, MIN_PRIOR_SD) ** 2
    weighted = mean * precision
    n_show, sum_show, _ = _moments(stats["show"], whole)
    n_hold, sum_hold, _ = _moments(stats["hold"], whole)
    if n_show and n_hold:
        variance = pooled_variance(stats, whole, prior_variance)
        data_precision = 1.0 / (variance * (1 / n_show + 1 / n_hold))
        precision += data_precision
        weighted += data_precision * (sum_show / n_show - sum_hold / n_hold)
    return weighted / precision, 1.0 / precision


def _phi(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / _SQRT2))


def label_log_odds(stats: Mapping[str, Any], accuracy: float = LABEL_ACCURACY) -> float:
    """Log likelihood ratio of "harmful" against "helpful" from rating-reason labels."""
    accuracy = min(0.99, max(0.5, accuracy))
    return (stats.get("blame", 0) - stats.get("credit", 0)) * math.log(accuracy / (1 - accuracy))


def prob_above(
    threshold: float,
    mean: float,
    variance: float,
    log_odds: float = 0.0,
    freedom: float | None = None,
) -> float:
    """``P(delta > threshold)`` for ``threshold >= 0`` under the posterior tilted by labels.

    Labels multiply the density by ``exp(log_odds)`` on ``delta > 0``, so the posterior
    is two truncated pieces and every probability is a ratio of CDFs. The CDF is the
    normal one, or Student's t with ``freedom`` degrees of freedom when the cost
    variance was estimated (used for retirement, which must not trust a variance
    measured on a handful of drafts).
    """
    sd = math.sqrt(max(variance, 1e-12))
    if freedom is None:
        cdf = _phi
    else:
        from scipy.special import stdtr

        def cdf(value: float) -> float:
            return float(stdtr(freedom, value))

    above = cdf((mean - threshold) / sd)
    positive, negative = cdf(mean / sd), cdf(-mean / sd)
    if log_odds == 0.0:
        return above
    tilt = math.exp(max(-50.0, min(50.0, log_odds)))
    return above * tilt / (positive * tilt + negative)


def prob_helps(
    stats: Mapping[str, Any] | None,
    prior: tuple[float, float] = (PRIOR_MEAN, PRIOR_SD),
    prior_variance: float = PRIOR_VARIANCE,
    accuracy: float = LABEL_ACCURACY,
    whole: bool | None = None,
) -> float:
    """``P(delta < 0 | data)``: how often Thompson sampling shows the rule."""
    stats = stats or empty_stats()
    mean, variance = effect_posterior(stats, prior, prior_variance, whole)
    return 1.0 - prob_above(0.0, mean, variance, label_log_odds(stats, accuracy))


def keep_rule(
    stats: Mapping[str, Any] | None,
    prior: tuple[float, float] = (PRIOR_MEAN, PRIOR_SD),
    rng: random.Random | None = None,
    **options: Any,
) -> bool:
    """Show the rule on this call? A Thompson draw of the sign of its effect."""
    return (rng or random).random() < prob_helps(stats, prior, **options)


def prob_harm(
    stats: Mapping[str, Any] | None,
    prior: tuple[float, float] = (PRIOR_MEAN, PRIOR_SD),
    margin: float = HARM_MARGIN,
    prior_variance: float = PRIOR_VARIANCE,
    accuracy: float = LABEL_ACCURACY,
    whole: bool | None = None,
) -> float | None:
    """Posterior probability that showing the rule raises cost by more than ``margin``.

    Uses Student's t for the measured part, so a variance estimated from few drafts
    does not make retirement overconfident. Callers pass the default prior, not the
    stage's: retirement is permanent and must rest on the rule's own evidence (the
    rules measured on both sides are the ones held back because they looked bad, so
    a stage prior learned from them leans towards harm).

    Returns:
        A probability, or None when either side has no reviewed drafts.
    """
    stats = stats or empty_stats()
    if not stats["show"]["n"] or not stats["hold"]["n"]:
        return None
    whole = bool(stats.get("leaky")) if whole is None else whole
    mean, variance = effect_posterior(stats, prior, prior_variance, whole)
    _, freedom = variance_and_freedom(stats, whole, prior_variance)
    return prob_above(margin, mean, variance, label_log_odds(stats, accuracy), freedom)


# ------------------------------------------------------------------ empirical Bayes


def stage_prior(
    rules: Iterable[Mapping[str, Any]],
    default: tuple[float, float] = (PRIOR_MEAN, PRIOR_SD),
    prior_variance: float = PRIOR_VARIANCE,
) -> tuple[float, float]:
    """Mean and spread of rule effects in one stage (and scope), by the method of moments.

    Each rule measured at least ``EB_MIN_DRAFTS`` times per side gives an estimate
    ``d`` with sampling variance ``v``. The prior mean is the mean of the ``d``; its
    variance is their variance minus the mean ``v`` (what sampling alone explains).

    Returns:
        ``(mean, sd)``; ``default`` until ``EB_MIN_RULES`` rules are measured.
    """
    estimates, noise = [], []
    for stats in rules:
        show, hold = stats["show"], stats["hold"]
        if min(show["n"], hold["n"]) < EB_MIN_DRAFTS:
            continue
        whole = bool(stats.get("leaky"))
        n1, s1, _ = _moments(show, whole)
        n0, s0, _ = _moments(hold, whole)
        estimates.append(s1 / n1 - s0 / n0)
        noise.append(pooled_variance(stats, whole, prior_variance) * (1 / n1 + 1 / n0))
    if len(estimates) < EB_MIN_RULES:
        return default
    mean = sum(estimates) / len(estimates)
    spread = sum((value - mean) ** 2 for value in estimates) / (len(estimates) - 1)
    variance = max(EB_MIN_SD**2, spread - sum(noise) / len(noise))
    return mean, math.sqrt(variance)
