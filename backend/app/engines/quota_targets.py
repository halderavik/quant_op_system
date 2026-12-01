"""Turn the programmed quota plan into the synthetic generator's quota cells.

The generator fills quotas one question at a time: each cell is an answer code
(or a number range) of one question with a share of the completes. A quota plan
table maps onto that when each of its dimensions reads one question:

* a marker ``S1 = 1`` is code cell 1; ``S1 in (3, 4)`` splits its share over 3 and 4;
* a marker ``S2 >= 18 and S2 <= 34`` is the range 18-34;
* percentages are shares as they stand, and counts become shares of their sum;
* a cell with no limit gets what the total leaves after the capped cells;
* a nested table (Age x Gender) is matched on each question's totals, not cell by
  cell, because the generator draws each question's quota on its own.

The first table that covers a question sets its shares. A table that reads a
derived variable, several questions in one dimension, or anything else the
generator cannot force is left to the model's own reading, with a note.
"""

from dataclasses import dataclass

from app.schemas.expression import BoolExpr, Comparison, Expr
from app.schemas.questionnaire import QuotaMarker, QuotaPlan, QuotaTable
from app.schemas.synthetic import QuotaTarget


@dataclass
class _Group:
    """Who one marker counts, as one question's codes or number range."""

    question: str
    codes: list[str] | None = None
    lower: float | None = None
    upper: float | None = None


def targets_from_plan(
    plan: QuotaPlan, label_of: dict[str, str], numeric: set[str]
) -> tuple[list[QuotaTarget], list[str]]:
    """Quota cells for the synthetic generator, from the programmed quota plan.

    Args:
        plan: The questionnaire's quota plan.
        label_of: Question id to its Decipher label.
        numeric: Ids of number questions, where a marker may be a range.

    Returns:
        Quota cells keyed by Decipher label, and notes on tables left out or matched
        on totals only.
    """
    markers = {marker.id: marker for marker in plan.markers}
    targets: list[QuotaTarget] = []
    notes: list[str] = []
    covered: set[str] = set()
    for table in plan.tables:
        name = table.title or table.id
        weights = _weights(table, plan)
        if weights is None:
            notes.append(f"Quota {name} has no limits to share out, so it is not applied.")
            continue
        depth = len(table.cells[0].markers) if table.cells else 0
        added = 0
        for dimension in range(depth):
            groups = _dimension(table, dimension, markers, numeric)
            if groups is None:
                notes.append(
                    f"Quota {name} is not applied to synthetic data: its groups are not "
                    "answers to one question."
                )
                break
            question = groups[0][1].question
            if question not in label_of:
                notes.append(
                    f"Quota {name} is not applied to synthetic data: it counts {question}, "
                    "which is not an answer the generator draws."
                )
                continue
            if question in covered:
                continue
            covered.add(question)
            added += 1
            shares: dict[str, float] = {}
            for (marker_id, _), weight in zip(groups, weights, strict=True):
                shares[marker_id] = shares.get(marker_id, 0.0) + weight
            seen: set[str] = set()
            for marker_id, group in groups:
                if marker_id in seen or shares[marker_id] <= 0:
                    continue
                seen.add(marker_id)
                targets.extend(
                    _cells(markers[marker_id], group, shares[marker_id], label_of[question])
                )
        if added and depth > 1:
            notes.append(
                f"Quota {name} is nested; synthetic data matches each question's totals, "
                "not every combined cell."
            )
    totals: dict[str, float] = {}
    for target in targets:
        totals[target.question] = totals.get(target.question, 0.0) + target.share
    shared = [
        target.model_copy(update={"share": target.share / totals[target.question]})
        for target in targets
    ]
    return shared, notes


def _weights(table: QuotaTable, plan: QuotaPlan) -> list[float] | None:
    """Each cell's share of the table, with open cells taking what the total leaves."""
    if not table.cells:
        return None
    if all(cell.percent is not None for cell in table.cells):
        return [float(cell.percent or 0) for cell in table.cells]
    known = [float(cell.limit) for cell in table.cells if cell.limit is not None]
    open_cells = len(table.cells) - len(known)
    if open_cells == 0:
        return known if sum(known) > 0 else None
    total = table.total or plan.total
    left = (total - sum(known)) if total else 0
    if left <= 0:
        return None if not known else [float(cell.limit or 0) for cell in table.cells]
    share = left / open_cells
    return [float(cell.limit) if cell.limit is not None else share for cell in table.cells]


def _dimension(
    table: QuotaTable, dimension: int, markers: dict[str, QuotaMarker], numeric: set[str]
) -> list[tuple[str, _Group]] | None:
    """The marker of every cell at one dimension, as answers to one question, or None."""
    groups: list[tuple[str, _Group]] = []
    for cell in table.cells:
        marker = markers.get(cell.markers[dimension])
        group = _group(marker.when, numeric) if marker else None
        if group is None:
            return None
        groups.append((marker.id, group))
    questions = {group.question for _, group in groups}
    kinds = {group.codes is None for _, group in groups}
    return groups if len(questions) == 1 and len(kinds) == 1 else None


def _group(when: Expr | None, numeric: set[str]) -> _Group | None:
    """Read a marker condition as codes or a range of one question."""
    if isinstance(when, Comparison) and when.row is None and when.aggregate is None:
        if when.value_ref:
            return None
        if when.op == "eq" and not isinstance(when.value, list):
            return _Group(when.ref, codes=[str(when.value)])
        if when.op == "in" and isinstance(when.value, list) and when.value:
            return _Group(when.ref, codes=[str(value) for value in when.value])
        if when.ref in numeric:
            return _bound(when)
        return None
    if isinstance(when, BoolExpr) and when.op == "and" and len(when.args) == 2:
        parts = [_group(arg, numeric) for arg in when.args]
        if any(part is None or part.codes is not None for part in parts):
            return None
        low, high = parts  # type: ignore[misc]
        if low.question != high.question:
            return None
        lower = _pick(low.lower, high.lower, max)
        upper = _pick(low.upper, high.upper, min)
        return _Group(low.question, lower=lower, upper=upper)
    return None


def _bound(when: Comparison) -> _Group | None:
    """One side of a number range: 35+ is a lower bound, under 35 an upper bound."""
    value = when.value
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    step = 1 if isinstance(value, int) else 0
    if when.op == "gte":
        return _Group(when.ref, lower=float(value))
    if when.op == "gt":
        return _Group(when.ref, lower=float(value + step))
    if when.op == "lte":
        return _Group(when.ref, upper=float(value))
    if when.op == "lt":
        return _Group(when.ref, upper=float(value - step))
    return None


def _pick(first: float | None, second: float | None, choose) -> float | None:
    values = [value for value in (first, second) if value is not None]
    return choose(values) if values else None


def _cells(marker: QuotaMarker, group: _Group, share: float, label: str) -> list[QuotaTarget]:
    """The generator's cells for one marker: one per code (sharing its share), or a range."""
    name = marker.label or marker.id
    if group.codes is None:
        return [
            QuotaTarget(
                question=label, label=name, lower=group.lower, upper=group.upper, share=share
            )
        ]
    part = share / len(group.codes)
    return [QuotaTarget(question=label, label=name, code=code, share=part) for code in group.codes]
