"""Experimental designs for MaxDiff and choice-based conjoint, generated or read from Excel.

MaxDiff: each task shows ``per_task`` of the items. Within a version every item is
shown as evenly as the numbers allow, and across versions the pairs of items shown
together, and the places on screen each item takes, are spread as evenly as a short
random search finds. The survey shows a task's items in the design's order.

Conjoint: each task shows ``per_task`` concepts, each a level of every attribute.
Within a version every level of an attribute is shown as evenly as possible, a task
repeats a level of an attribute only when the attribute has fewer levels than there
are concepts, and no task shows two identical concepts.

The design file layout (``Design`` sheet, plus ``Items`` or ``Attributes``) is the
one ``design_workbook`` writes and ``read_design`` reads, so a downloaded design can
be edited and uploaded again.
"""

import io
import random
from collections import Counter
from itertools import combinations

from app.errors import AppError
from app.schemas.choice import ChoiceAttribute, ChoiceDesign, DesignStats

_TRIES = 40


# ------------------------------------------------------------------ generating


def generate_maxdiff(
    question_id: str,
    codes: list[int | str],
    labels: list[str],
    per_task: int,
    tasks: int,
    versions: int,
    seed: int | None = None,
) -> ChoiceDesign:
    """A MaxDiff design: ``versions`` sets of ``tasks`` tasks of ``per_task`` items.

    Args:
        question_id: Question the design belongs to.
        codes: Item codes (the question's option codes).
        labels: Item labels, in the same order.
        per_task: Items per task.
        tasks: Tasks per respondent.
        versions: Design versions.
        seed: Random seed, so a design can be made again.

    Returns:
        The design with its balance statistics.

    Raises:
        AppError: The numbers do not make a design.
    """
    if len(codes) < 3:
        raise AppError("A MaxDiff exercise needs at least 3 items.", "invalid_request", 422)
    if not 2 <= per_task < len(codes):
        raise AppError(
            f"Items per task must be between 2 and {len(codes) - 1} for {len(codes)} items.",
            "invalid_request",
            422,
        )
    _check_size(tasks, versions)
    seed = seed if seed is not None else random.SystemRandom().randrange(1, 2**31)
    rng = random.Random(seed)
    items = list(range(len(codes)))
    shown: Counter[int] = Counter()
    pairs: Counter[tuple[int, int]] = Counter()
    places: Counter[tuple[int, int]] = Counter()
    rows: list[list[int | str]] = []
    for version in range(1, versions + 1):
        local: Counter[int] = Counter()
        local_pairs: Counter[tuple[int, int]] = Counter()
        for task in range(1, tasks + 1):
            best: list[int] = []
            best_score = float("inf")
            for _ in range(_TRIES):
                # Reason: the least-shown items come first, so frequency stays balanced;
                # the noise lets the search try different pairings among equals.
                order = sorted(items, key=lambda i: (local[i] + rng.random(), shown[i]))
                chosen = order[:per_task]
                together = list(combinations(sorted(chosen), 2))
                score = 4 * sum(local_pairs[p] for p in together) + sum(pairs[p] for p in together)
                if score < best_score:
                    best, best_score = chosen, score
            best = _placed(best, places, rng)
            for index in best:
                local[index] += 1
                shown[index] += 1
            for pair in combinations(sorted(best), 2):
                local_pairs[pair] += 1
                pairs[pair] += 1
            rows.append([version, task, *(codes[index] for index in best)])
    design = ChoiceDesign(
        question_id=question_id,
        kind="maxdiff",
        item_codes=list(codes),
        item_labels=list(labels),
        per_task=per_task,
        tasks=tasks,
        versions=versions,
        rows=rows,
        source="generated",
        seed=seed,
    )
    return design.model_copy(update={"stats": design_stats(design)})


def generate_conjoint(
    question_id: str,
    attributes: list[ChoiceAttribute],
    per_task: int,
    tasks: int,
    versions: int,
    none_option: bool = False,
    seed: int | None = None,
) -> ChoiceDesign:
    """A conjoint design: ``versions`` sets of ``tasks`` tasks of ``per_task`` concepts.

    Args:
        question_id: Question the design belongs to.
        attributes: Attributes with their levels.
        per_task: Concepts per task.
        tasks: Tasks per respondent.
        versions: Design versions.
        none_option: Whether each task also offers "None of these".
        seed: Random seed, so a design can be made again.

    Returns:
        The design with its balance statistics.

    Raises:
        AppError: The attributes or numbers do not make a design.
    """
    if not attributes or any(len(attribute.levels) < 2 for attribute in attributes):
        raise AppError(
            "A conjoint exercise needs at least one attribute, each with 2 or more levels.",
            "invalid_request",
            422,
        )
    if not 2 <= per_task <= 6:
        raise AppError("Concepts per task must be between 2 and 6.", "invalid_request", 422)
    _check_size(tasks, versions)
    seed = seed if seed is not None else random.SystemRandom().randrange(1, 2**31)
    rng = random.Random(seed)
    rows: list[list[int | str]] = []
    for version in range(1, versions + 1):
        local = [Counter() for _ in attributes]
        for task in range(1, tasks + 1):
            concepts: list[list[int]] = []
            for _ in range(_TRIES):
                columns = [
                    _levels(len(attribute.levels), per_task, local[a], rng)
                    for a, attribute in enumerate(attributes)
                ]
                concepts = [[column[c] for column in columns] for c in range(per_task)]
                if len({tuple(concept) for concept in concepts}) == per_task:
                    break
            for concept in concepts:
                for a, level in enumerate(concept):
                    local[a][level] += 1
            rows.extend(
                [version, task, number, *concept] for number, concept in enumerate(concepts, 1)
            )
    design = ChoiceDesign(
        question_id=question_id,
        kind="conjoint",
        attributes=attributes,
        per_task=per_task,
        tasks=tasks,
        versions=versions,
        none_option=none_option,
        rows=rows,
        source="generated",
        seed=seed,
    )
    return design.model_copy(update={"stats": design_stats(design)})


def _placed(chosen: list[int], places: Counter[tuple[int, int]], rng: random.Random) -> list[int]:
    """A task's items in the order shown, each put where it has been least often.

    Reason: respondents favour the top of a list, so every item should take every
    place about equally often across the design.
    """
    best, best_score = list(chosen), float("inf")
    order = list(chosen)
    for _ in range(_TRIES):
        rng.shuffle(order)
        score = sum(places[(item, place)] ** 2 for place, item in enumerate(order))
        if score < best_score:
            best, best_score = list(order), score
    for place, item in enumerate(best):
        places[(item, place)] += 1
    return best


def _levels(count: int, concepts: int, used: Counter, rng: random.Random) -> list[int]:
    """Levels of one attribute for one task: the least-used first, repeating only if needed."""
    order = sorted(range(1, count + 1), key=lambda level: used[level] + rng.random())
    picked = [order[i % count] for i in range(concepts)]
    rng.shuffle(picked)
    return picked


def _check_size(tasks: int, versions: int) -> None:
    if not 1 <= tasks <= 40:
        raise AppError("Tasks per respondent must be between 1 and 40.", "invalid_request", 422)
    if not 1 <= versions <= 1000:
        raise AppError("Versions must be between 1 and 1000.", "invalid_request", 422)


def recommended_tasks(items: int, per_task: int) -> int:
    """MaxDiff tasks so each item is seen about three times by every respondent."""
    return max(1, min(40, -(-3 * items // per_task)))


# ------------------------------------------------------------------ checking


def design_stats(design: ChoiceDesign) -> DesignStats:
    """Balance of a design, and anything that would break the exercise.

    Args:
        design: Design.

    Returns:
        Statistics and warnings.
    """
    warnings: list[str] = []
    if design.kind == "maxdiff":
        shown: Counter[str] = Counter({str(code): 0 for code in design.item_codes})
        pairs: Counter[tuple[str, str]] = Counter(
            {pair: 0 for pair in combinations(sorted(str(c) for c in design.item_codes), 2)}
        )
        for row in design.rows:
            items = [str(code) for code in row[2:]]
            if len(set(items)) != len(items):
                warnings.append(f"Version {row[0]} task {row[1]} shows an item twice.")
            shown.update(items)
            pairs.update(combinations(sorted(items), 2))
        never = [code for code, count in shown.items() if count == 0]
        if never:
            warnings.append(f"Items never shown: {', '.join(never[:10])}.")
        return DesignStats(
            shown_min=min(shown.values(), default=0),
            shown_max=max(shown.values(), default=0),
            pairs_min=min(pairs.values(), default=0),
            pairs_max=max(pairs.values(), default=0),
            warnings=warnings,
        )
    shown_levels: Counter[tuple[int, int]] = Counter(
        {
            (a, level): 0
            for a, attribute in enumerate(design.attributes)
            for level in range(1, len(attribute.levels) + 1)
        }
    )
    tasks: dict[tuple[int, int], list[tuple]] = {}
    for row in design.rows:
        levels = tuple(int(level) for level in row[3:])
        tasks.setdefault((int(row[0]), int(row[1])), []).append(levels)
        shown_levels.update((a, level) for a, level in enumerate(levels))
    duplicates = sum(len(set(concepts)) != len(concepts) for concepts in tasks.values())
    if duplicates:
        warnings.append(f"{duplicates} task(s) show two identical concepts.")
    never = [
        f"{design.attributes[a].name}: {design.attributes[a].levels[level - 1]}"
        for (a, level), count in shown_levels.items()
        if count == 0
    ]
    if never:
        warnings.append(f"Levels never shown: {', '.join(never[:10])}.")
    # Reason: levels of different attributes are shown different numbers of times (two
    # levels share the concepts that four levels split), so balance is read per attribute
    # and the least even attribute is reported.
    spreads = []
    for a in range(len(design.attributes)):
        counts = [count for (owner, _), count in shown_levels.items() if owner == a]
        if counts:
            spreads.append((min(counts) / max(max(counts), 1), min(counts), max(counts)))
    _, low, high = min(spreads, default=(1.0, 0, 0))
    return DesignStats(
        shown_min=low,
        shown_max=high,
        duplicate_concepts=duplicates,
        warnings=warnings,
    )


# ------------------------------------------------------------------ Excel files


def design_workbook(design: ChoiceDesign) -> bytes:
    """The design as an Excel file in the upload layout.

    Args:
        design: Design.

    Returns:
        .xlsx bytes with a ``Design`` sheet and an ``Items`` or ``Attributes`` sheet.
    """
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Design"
    if design.kind == "maxdiff":
        sheet.append(["Version", "Task", *(f"Item {i}" for i in range(1, design.per_task + 1))])
        for row in design.rows:
            sheet.append(list(row))
        items = book.create_sheet("Items")
        items.append(["Code", "Label"])
        for code, label in zip(design.item_codes, design.item_labels, strict=False):
            items.append([code, label])
    else:
        sheet.append(["Version", "Task", "Concept", *(a.name for a in design.attributes)])
        for row in design.rows:
            sheet.append(list(row))
        attributes = book.create_sheet("Attributes")
        attributes.append(["Attribute", "Level", "Label"])
        for attribute in design.attributes:
            for number, label in enumerate(attribute.levels, start=1):
                attributes.append([attribute.name, number, label])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def example_workbook(kind: str) -> bytes:
    """A small, valid example design file for people to copy the layout from.

    Args:
        kind: ``maxdiff`` or ``conjoint``.

    Returns:
        .xlsx bytes with the design sheets and an ``Instructions`` sheet.
    """
    from openpyxl import load_workbook

    if kind == "maxdiff":
        labels = [
            "Price",
            "Taste",
            "Brand I trust",
            "Healthy ingredients",
            "Packaging",
            "Easy to find",
            "Sustainably sourced",
            "Good value",
        ]
        design = generate_maxdiff("Q10", list(range(1, 9)), labels, 4, 6, 3, seed=7)
        notes = [
            "MaxDiff design file for Quant OS.",
            "Design sheet: one row per task. Version and Task count from 1. Item 1, Item 2 ... are the item codes shown in that task, in the order shown.",
            "Every version must have the same number of tasks, and every task the same number of items.",
            "Items sheet (optional): Code and Label of every item. The codes must match the answer codes of the MaxDiff question in the questionnaire, with the same labels.",
            "Each respondent is given one version at random.",
        ]
    elif kind == "conjoint":
        attributes = [
            ChoiceAttribute(name="Brand", levels=["BrewCo", "Kaffina", "Cuppa Pro"]),
            ChoiceAttribute(name="Price", levels=["$99", "$149", "$199", "$249"]),
            ChoiceAttribute(name="Capacity", levels=["1 cup", "4 cups", "10 cups"]),
            ChoiceAttribute(name="Warranty", levels=["1 year", "3 years"]),
        ]
        design = generate_conjoint("Q20", attributes, 3, 4, 3, seed=7)
        notes = [
            "Choice-based conjoint (CBC) design file for Quant OS.",
            "Design sheet: one row per concept. Version, Task and Concept count from 1. Each attribute has its own column, named exactly as in the Attributes sheet, holding the level number shown.",
            "Every task must have the same number of concepts. A None option is not part of the design; it is set on the question.",
            "Attributes sheet: one row per level, with the attribute name, the level number (1, 2, 3 ...), and the text respondents see. When the question already lists its attributes, the sheet must give each level number the same text.",
            "Each respondent is given one version at random.",
        ]
    else:
        raise AppError("Choose maxdiff or conjoint.", "invalid_request", 422)
    book = load_workbook(io.BytesIO(design_workbook(design)))
    sheet = book.create_sheet("Instructions", 0)
    for line in notes:
        sheet.append([line])
    sheet.column_dimensions["A"].width = 120
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def read_design(
    data: bytes,
    filename: str,
    question_id: str,
    kind: str,
    item_codes: list[int | str] | None = None,
    item_labels: list[str] | None = None,
    attributes: list[ChoiceAttribute] | None = None,
    none_option: bool = False,
) -> ChoiceDesign:
    """Read and check an uploaded design file.

    Args:
        data: .xlsx bytes.
        filename: Uploaded file name.
        question_id: Question the design belongs to.
        kind: ``maxdiff`` or ``conjoint``.
        item_codes: The MaxDiff question's answer codes; the file must use only these.
        item_labels: Their labels.
        attributes: The conjoint question's attributes, when it has them; the file's
            ``Attributes`` sheet is used when it has none.
        none_option: Whether the conjoint question offers "None of these".

    Returns:
        The design with its statistics.

    Raises:
        AppError: The file is not in the design layout, or does not fit the question.
    """
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise AppError(
            "The design must be an .xlsx file with a Design sheet.", "invalid_request", 422
        ) from exc
    names = {name.strip().lower(): name for name in book.sheetnames}
    if "design" not in names:
        raise AppError("The file has no sheet called Design.", "invalid_request", 422)
    table = _table(book[names["design"]])
    if not table:
        raise AppError("The Design sheet is empty.", "invalid_request", 422)
    header = [str(cell or "").strip() for cell in table[0]]
    body = [row for row in table[1:] if any(cell not in (None, "") for cell in row)]
    if kind == "maxdiff":
        file_items = _items(book[names["items"]]) if "items" in names else {}
        return _read_maxdiff(
            header, body, filename, question_id, item_codes or [], item_labels or [], file_items
        )
    file_attributes = _attributes(book[names["attributes"]]) if "attributes" in names else []
    if attributes and file_attributes:
        # Reason: the level numbers are read with the question's text, so a file whose own
        # Attributes sheet gives them other text would be programmed with the wrong levels.
        _check_same_attributes(attributes, file_attributes)
    return _read_conjoint(
        header, body, filename, question_id, attributes or file_attributes, none_option
    )


def _read_maxdiff(
    header: list[str],
    body: list[list],
    filename: str,
    question_id: str,
    codes: list[int | str],
    labels: list[str],
    file_items: dict[str, str] | None = None,
) -> ChoiceDesign:
    if [h.lower() for h in header[:2]] != ["version", "task"] or len(header) < 4:
        raise AppError(
            "The Design sheet must start with columns Version, Task, Item 1, Item 2 ...",
            "invalid_request",
            422,
        )
    width = len([h for h in header[2:] if h])
    known = {str(code): code for code in codes}
    if known and width >= len(known):
        raise AppError(
            f"A task shows {width} items, but the question has only {len(known)}; "
            "each task must show fewer items than the question has.",
            "invalid_request",
            422,
        )
    file_items = file_items or {}
    if known and file_items:
        _check_same_items(known, dict(zip(known, labels, strict=False)), file_items)
    rows: list[list[int | str]] = []
    first_row: dict[tuple[int, int], int] = {}
    for number, raw in enumerate(body, start=2):
        version, task = _whole(raw[0], "Version", number), _whole(raw[1], "Task", number)
        if (version, task) in first_row:
            raise AppError(
                f"Row {number} repeats version {version} task {task} "
                f"(already in row {first_row[(version, task)]}).",
                "invalid_request",
                422,
            )
        first_row[(version, task)] = number
        _check_no_extra_cells(raw, 2 + width, number, "Item")
        cells = [cell for cell in raw[2 : 2 + width] if cell not in (None, "")]
        if len(cells) != width:
            raise AppError(
                f"Row {number} has {len(cells)} items; every task needs {width}.",
                "invalid_request",
                422,
            )
        items: list[int | str] = []
        for cell in cells:
            key = _code(cell)
            if known and key not in known:
                raise AppError(
                    f"Row {number} uses item code {key}, which the question does not have. "
                    f"Its codes are {', '.join(known)}.",
                    "invalid_request",
                    422,
                )
            items.append(known.get(key, key))
        if len({str(item) for item in items}) != len(items):
            raise AppError(f"Row {number} shows an item twice.", "invalid_request", 422)
        rows.append([version, task, *items])
    versions, tasks = _shape(rows)
    item_codes = list(codes) or sorted(
        {row[i] for row in rows for i in range(2, len(row))}, key=str
    )
    design = ChoiceDesign(
        question_id=question_id,
        kind="maxdiff",
        item_codes=item_codes,
        # Reason: a question without items takes their text from the file's Items sheet.
        item_labels=list(labels)
        if codes
        else [file_items.get(str(code), str(code)) for code in item_codes],
        per_task=width,
        tasks=tasks,
        versions=versions,
        rows=rows,
        source="uploaded",
        filename=filename,
    )
    return design.model_copy(update={"stats": design_stats(design)})


def _read_conjoint(
    header: list[str],
    body: list[list],
    filename: str,
    question_id: str,
    attributes: list[ChoiceAttribute],
    none_option: bool,
) -> ChoiceDesign:
    if [h.lower() for h in header[:3]] != ["version", "task", "concept"] or len(header) < 4:
        raise AppError(
            "The Design sheet must start with columns Version, Task, Concept, then one column per attribute.",
            "invalid_request",
            422,
        )
    names = [h for h in header[3:] if h]
    if not attributes:
        raise AppError(
            "Add an Attributes sheet (Attribute, Level, Label) so the levels have their text.",
            "invalid_request",
            422,
        )
    by_name = {attribute.name.strip().lower(): attribute for attribute in attributes}
    missing = [name for name in names if name.lower() not in by_name]
    if missing or len(names) != len(attributes):
        raise AppError(
            "The Design sheet's attribute columns must match the attributes: "
            + ", ".join(attribute.name for attribute in attributes)
            + (f". Not found: {', '.join(missing)}." if missing else "."),
            "invalid_request",
            422,
        )
    ordered = [by_name[name.lower()] for name in names]
    rows: list[list[int | str]] = []
    for number, raw in enumerate(body, start=2):
        version, task, concept = (
            _whole(raw[0], "Version", number),
            _whole(raw[1], "Task", number),
            _whole(raw[2], "Concept", number),
        )
        _check_no_extra_cells(raw, 3 + len(names), number, "attribute")
        levels = []
        for attribute, cell in zip(ordered, raw[3 : 3 + len(names)], strict=False):
            level = _whole(cell, attribute.name, number)
            if not 1 <= level <= len(attribute.levels):
                raise AppError(
                    f"Row {number}: {attribute.name} level {level} does not exist; it has "
                    f"levels 1 to {len(attribute.levels)}.",
                    "invalid_request",
                    422,
                )
            levels.append(level)
        if len(levels) != len(names):
            raise AppError(f"Row {number} is missing a level.", "invalid_request", 422)
        rows.append([version, task, concept, *levels])
    concepts = Counter((int(row[0]), int(row[1])) for row in rows)
    if len(set(concepts.values())) != 1:
        raise AppError("Every task must have the same number of concepts.", "invalid_request", 422)
    numbers: dict[tuple[int, int], list[int]] = {}
    for row in rows:
        numbers.setdefault((int(row[0]), int(row[1])), []).append(int(row[2]))
    for (version, task), found in numbers.items():
        # Reason: concepts are shown in concept order, so a repeated or skipped number
        # would show a different concept from the one the file puts in that place.
        if sorted(found) != list(range(1, len(found) + 1)):
            raise AppError(
                f"Version {version} task {task} has concepts {', '.join(map(str, found))}; "
                f"number them 1 to {len(found)}, once each.",
                "invalid_request",
                422,
            )
    versions, tasks = _shape(rows)
    design = ChoiceDesign(
        question_id=question_id,
        kind="conjoint",
        attributes=ordered,
        per_task=next(iter(concepts.values())),
        tasks=tasks,
        versions=versions,
        none_option=none_option,
        rows=sorted(rows, key=lambda row: (int(row[0]), int(row[1]), int(row[2]))),
        source="uploaded",
        filename=filename,
    )
    return design.model_copy(update={"stats": design_stats(design)})


def _shape(rows: list[list[int | str]]) -> tuple[int, int]:
    """Versions and tasks of a design, which must be 1..V and 1..T in every version."""
    tasks_of: dict[int, set[int]] = {}
    for row in rows:
        tasks_of.setdefault(int(row[0]), set()).add(int(row[1]))
    versions = sorted(tasks_of)
    if not versions or versions != list(range(1, len(versions) + 1)):
        raise AppError(
            "Versions must be numbered 1, 2, 3 ... with none missing.", "invalid_request", 422
        )
    counts = {len(tasks) for tasks in tasks_of.values()}
    if len(counts) != 1:
        raise AppError("Every version must have the same number of tasks.", "invalid_request", 422)
    tasks = counts.pop()
    if any(sorted(found) != list(range(1, tasks + 1)) for found in tasks_of.values()):
        raise AppError(
            "Tasks must be numbered 1, 2, 3 ... in every version.", "invalid_request", 422
        )
    return len(versions), tasks


def _attributes(sheet) -> list[ChoiceAttribute]:
    """Attributes from an ``Attributes`` sheet: Attribute, Level, Label."""
    found: dict[str, dict[int, str]] = {}
    for number, row in enumerate(_table(sheet)[1:], start=2):
        if not row or row[0] in (None, ""):
            continue
        name = str(row[0]).strip()
        level = _whole(row[1] if len(row) > 1 else None, "Level", number)
        label = str(row[2]).strip() if len(row) > 2 and row[2] not in (None, "") else str(level)
        found.setdefault(name, {})[level] = label
    attributes = []
    for name, levels in found.items():
        if sorted(levels) != list(range(1, len(levels) + 1)):
            raise AppError(f"{name}'s levels must be numbered 1, 2, 3 ...", "invalid_request", 422)
        attributes.append(ChoiceAttribute(name=name, levels=[levels[i] for i in sorted(levels)]))
    return attributes


def _items(sheet) -> dict[str, str]:
    """Item text from an ``Items`` sheet: Code, Label, keyed by the code as text."""
    found: dict[str, str] = {}
    for row in _table(sheet)[1:]:
        if not row or row[0] in (None, ""):
            continue
        label = row[1] if len(row) > 1 else None
        found[_code(row[0])] = "" if label in (None, "") else str(label).strip()
    return found


def _code(cell: object) -> str:
    """An item code from a cell, as text: 3.0 is read as 3."""
    return str(int(cell)) if isinstance(cell, float) and cell.is_integer() else str(cell).strip()


def _same_text(left: str, right: str) -> bool:
    return " ".join(str(left).split()).casefold() == " ".join(str(right).split()).casefold()


def _check_same_items(
    known: dict[str, int | str], labels: dict[str, str], file_items: dict[str, str]
) -> None:
    """The Items sheet must give each code the question's text for that code."""
    for code, text in file_items.items():
        if code not in known:
            raise AppError(
                f"The Items sheet has code {code}, which the question does not have. "
                f"Its codes are {', '.join(known)}.",
                "invalid_request",
                422,
            )
        mine = labels.get(code)
        if text and mine and not _same_text(text, mine):
            raise AppError(
                f'The Items sheet calls code {code} "{text}", but in the question code {code} '
                f'is "{mine}". Make the codes match the question, or leave the Items sheet out.',
                "invalid_request",
                422,
            )


def _check_same_attributes(mine: list[ChoiceAttribute], theirs: list[ChoiceAttribute]) -> None:
    """The file's Attributes sheet must give each level number the question's text."""
    by_name = {" ".join(a.name.split()).casefold(): a for a in mine}
    for attribute in theirs:
        own = by_name.get(" ".join(attribute.name.split()).casefold())
        if own is None:
            raise AppError(
                f"The Attributes sheet has {attribute.name}, which the question does not have. "
                f"Its attributes are {', '.join(a.name for a in mine)}.",
                "invalid_request",
                422,
            )
        if len(attribute.levels) > len(own.levels):
            raise AppError(
                f"The Attributes sheet gives {attribute.name} {len(attribute.levels)} levels; "
                f"the question has {len(own.levels)}.",
                "invalid_request",
                422,
            )
        for number, (text, wanted) in enumerate(
            zip(attribute.levels, own.levels, strict=False), start=1
        ):
            if not _same_text(text, wanted):
                raise AppError(
                    f'The Attributes sheet calls {attribute.name} level {number} "{text}", but '
                    f'in the question it is "{wanted}". Number the levels as the question does, '
                    "or leave the Attributes sheet out.",
                    "invalid_request",
                    422,
                )


def _check_no_extra_cells(raw: list, width: int, row: int, what: str) -> None:
    """A row may not hold values to the right of the header's last column."""
    if any(cell not in (None, "") for cell in raw[width:]):
        raise AppError(
            f"Row {row} has more values than the header has {what} columns; "
            "add a header for each column or remove the extra values.",
            "invalid_request",
            422,
        )


def _table(sheet) -> list[list]:
    return [list(row) for row in sheet.iter_rows(values_only=True)]


def _whole(value: object, column: str, row: int) -> int:
    """A whole number from a cell, or a plain error naming the row and column."""
    try:
        number = float(str(value).strip())
    except ValueError:
        number = float("nan")
    if number != number or not number.is_integer() or number < 1:
        raise AppError(
            f"Row {row}: {column} must be a whole number from 1 up, not {value!r}.",
            "invalid_request",
            422,
        )
    return int(number)
