"""Program MaxDiff and choice-based conjoint exercises as Decipher loops over their design.

Each exercise gets three parts, checked on a live Decipher survey:

* ``<exec when="init">`` holds the design as Python data, and a function that puts a
  MaxDiff task's items in the design's order or writes a conjoint concept's levels;
* a hidden ``v<label>`` question gives each respondent one design version at random,
  followed by a page break so later conditions can read it;
* a ``<loop>`` with one pass per task. MaxDiff asks a grid with a Most and a Least
  column (one answer per column, never the same item twice), showing only the rows the
  version puts in that task, in the design's order (``rows.order`` set after the
  shuffle, as ``first_row`` does). Conjoint asks a single choice between the task's
  concepts, each written from the design, plus "None of these" when the question
  offers it.

Data: ``v<label>`` (version, 1-based) and ``<label>_<task>``: MaxDiff per column the
chosen item's code (whole-number codes; other codes store the row's position),
conjoint the chosen concept (99 for none). With the design file, that is what the
analysis needs.
"""

import xml.etree.ElementTree as ET

from app.engines.decipher_expr import safe_label
from app.engines.decipher_markup import (
    SurveyBuild,
    _condition,
    _item,
    _notes,
    _titles,
    _warn,
    add_element,
    spec_of,
)
from app.schemas.choice import ChoiceDesign
from app.schemas.decipher import CoverageItem, Punch
from app.schemas.questionnaire import Question

NONE_VALUE = 99


def emit_choice(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a MaxDiff or conjoint question from its design.

    Args:
        parent: Survey or block element.
        question: MaxDiff or conjoint question.
        build: Shared build state; ``build.designs`` holds the designs by question id.

    Returns:
        Coverage for the exercise. Without a design it is a programmer note and partial.
    """
    design = build.designs.get(question.id)
    name = build.labels[question.id]
    _notes(parent, question)
    kind = "MaxDiff" if question.type == "maxdiff" else "conjoint"
    if design is None or design.kind != question.type:
        warning = (
            f"{question.id} is a {kind} exercise with no design yet. Generate one or upload a "
            "design file under Designs, then program the survey again."
        )
        add_element(parent, "html", question.text, label=name, where="survey")
        parent.append(ET.Comment(f" PROGRAMMER TODO: {warning} "))
        _warn(build, warning)
        return _item(question, build, "html", "partial", [warning], [])
    data = safe_label(f"{name}_DESIGN", build.used)
    version = safe_label(f"v{name}", build.used)
    tasks = _tasks(design)
    init = f"{data} = {tasks!r}"
    if design.kind == "maxdiff":
        writer = safe_label(f"{name}_order", build.used)
        rows = dict(_item_rows(question, design, build))
        # Reason: the rows are written in the question's order, and a task shows its items
        # in the design's order, so their place on screen is balanced as the design intends.
        init += (
            f"\n{data}_ROWS = {rows!r}\n"
            f"def {writer}(question, version, task):\n"
            f"    wanted = [{data}_ROWS[code] for code in {data}[version][task - 1]]\n"
            "    index = dict((row.label, row.index) for row in question.rows)\n"
            "    order = [index[label] for label in wanted]\n"
            "    question.rows.order = order + "
            "[row.index for row in question.rows.order if row.index not in order]"
        )
    else:
        writer = safe_label(f"{name}_concept", build.used)
        levels = [[attribute.name, attribute.levels] for attribute in design.attributes]
        init += (
            f"\n{data}_LEVELS = {levels!r}\n"
            f"def {writer}(version, task, concept):\n"
            f"    chosen = {data}[version][task - 1][concept - 1]\n"
            '    return "<br/>".join("%s: %s" % (attribute, labels[level - 1]) '
            f"for (attribute, labels), level in zip({data}_LEVELS, chosen))"
        )
    add_element(parent, "exec", init, when="init")
    hidden = add_element(
        parent,
        "radio",
        label=version,
        optional="1",
        where="execute,survey,report",
        cond=_condition(question, build),
    )
    add_element(hidden, "title", f"{question.id}: design version")
    add_element(hidden, "exec", f"{version}.val = random.randrange(len({data}))")
    for number in range(1, design.versions + 1):
        add_element(hidden, "row", f"Version {number}", label=f"v{number}", value=str(number))
    add_element(parent, "suspend")
    loop = add_element(
        parent,
        "loop",
        # Reason: the loop carries the question's label, as the coverage report expects.
        label=name,
        vars="task",
        randomizeChildren="0",
        cond=_condition(question, build),
    )
    block = add_element(loop, "block", label=safe_label(f"{name}_tasks", build.used))
    punches: list[Punch] = []
    if design.kind == "maxdiff":
        punches = _maxdiff_task(block, question, design, name, data, version, writer, build)
    else:
        punches = _conjoint_task(block, question, design, name, writer, version, build)
    add_element(block, "suspend")
    for task in range(1, design.tasks + 1):
        row = add_element(loop, "looprow", label=str(task))
        add_element(row, "loopvar", str(task), name="task")
    warnings = list(design.stats.warnings)
    stale = _stale(question, design)
    if stale:
        warnings.append(stale)
    for warning in warnings:
        _warn(build, f"{question.id} design: {warning}")
    return _item(
        question, build, "loop", "partial" if warnings else "programmed", warnings, punches
    )


def _maxdiff_task(
    block: ET.Element,
    question: Question,
    design: ChoiceDesign,
    name: str,
    data: str,
    version: str,
    order: str,
    build: SurveyBuild,
) -> list[Punch]:
    """One MaxDiff task: Most and Least columns over the items the version shows."""
    setup = spec_of(question).choice
    label = f"{name}_[loopvar: label]"
    node = add_element(
        block,
        "radio",
        label=label,
        adim="cols",
        grouping="cols",
        unique="1",
        optional="0",
        shuffle="rows",
    )
    _titles(node, question, build)
    add_element(node, "exec", f"{order}({label}, {version}.selected.index, [loopvar: task])")
    add_element(node, "col", setup.best_label if setup else "Most important", label="best")
    add_element(node, "col", setup.worst_label if setup else "Least important", label="worst")
    labels = dict(zip([str(code) for code in design.item_codes], design.item_labels, strict=False))
    codes = [str(code) for code in design.item_codes]
    # Reason: Decipher stores a row's position (1, 2, 3 ...) unless the row has a value, so
    # codes that are not 1..n in order are written as values and the data holds the codes.
    valued = all(code.lstrip("-").isdigit() for code in codes) and [
        int(code) for code in codes
    ] != list(range(1, len(codes) + 1))
    punches: list[Punch] = []
    options = {str(option.code): option.label for option in question.options}
    for code, row in _item_rows(question, design, build):
        text = options.get(str(code)) or labels.get(str(code)) or str(code)
        add_element(
            node,
            "row",
            text,
            label=row,
            value=str(int(code)) if valued else None,
            cond=f"{code!r} in {data}[{version}.selected.index][[loopvar: task] - 1]",
        )
        punches.append(Punch(code=str(code), label=text, row_label=row))
    return punches


def _item_rows(
    question: Question, design: ChoiceDesign, build: SurveyBuild
) -> list[tuple[int | str, str]]:
    """Each design item's code and row label, in the order the rows are written."""
    rows = build.rows.get(question.id, {})
    return [
        (code, rows.get(str(code), f"r{index}"))
        for index, code in enumerate(design.item_codes, start=1)
    ]


def _stale(question: Question, design: ChoiceDesign) -> str:
    """Why the design no longer fits the question, or "" when it does."""
    if design.kind == "maxdiff":
        mine = [str(option.code) for option in question.options]
        theirs = [str(code) for code in design.item_codes]
        added = [code for code in mine if code not in theirs]
        gone = [code for code in theirs if code not in mine]
        if mine and (added or gone):
            parts = []
            if added:
                parts.append(f"not in the design: {', '.join(added)}")
            if gone:
                parts.append(f"no longer in the question: {', '.join(gone)}")
            return (
                f"The design was made for other items ({'; '.join(parts)}). "
                "Generate or upload the design again."
            )
        return ""
    setup = spec_of(question).choice
    wanted = setup.attributes if setup else []

    def key(attributes: list) -> dict[str, list[str]]:
        return {
            " ".join(a.name.split()).casefold(): [
                " ".join(level.split()).casefold() for level in a.levels
            ]
            for a in attributes
        }

    if wanted and key(wanted) != key(design.attributes):
        return (
            "The design's attributes and levels differ from the question's. "
            "Generate or upload the design again."
        )
    return ""


def _conjoint_task(
    block: ET.Element,
    question: Question,
    design: ChoiceDesign,
    name: str,
    writer: str,
    version: str,
    build: SurveyBuild,
) -> list[Punch]:
    """One conjoint task: a single choice between the concepts, each written from the design."""
    setup = spec_of(question).choice
    node = add_element(block, "radio", label=f"{name}_[loopvar: label]", optional="0")
    _titles(node, question, build)
    punches: list[Punch] = []
    for concept in range(1, design.per_task + 1):
        add_element(
            node,
            "row",
            "${" + f"{writer}({version}.selected.index, [loopvar: task], {concept})" + "}",
            label=f"c{concept}",
            value=str(concept),
        )
        punches.append(
            Punch(code=str(concept), label=f"Concept {concept}", row_label=f"c{concept}")
        )
    # Reason: None is not part of the design but a setting of the question, which may have
    # changed since the design was made.
    if setup.none_option if setup else design.none_option:
        label = setup.none_label if setup else "None of these"
        add_element(node, "row", label, label="none", value=str(NONE_VALUE))
        punches.append(Punch(code=str(NONE_VALUE), label=label, row_label="none"))
    return punches


def _tasks(design: ChoiceDesign) -> list:
    """The design as nested lists: [version][task] -> item codes, or -> [concept levels]."""
    versions: list[list] = [[[] for _ in range(design.tasks)] for _ in range(design.versions)]
    for row in design.rows:
        version, task = int(row[0]) - 1, int(row[1]) - 1
        if design.kind == "maxdiff":
            versions[version][task] = list(row[2:])
        else:
            versions[version][task].append([int(level) for level in row[3:]])
    return versions
