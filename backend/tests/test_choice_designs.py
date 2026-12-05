"""MaxDiff and conjoint: designs generated or uploaded, their Excel layout, the XML, and the API."""

import io
import xml.etree.ElementTree as ET
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.engines.choice_design import (
    design_workbook,
    example_workbook,
    generate_conjoint,
    generate_maxdiff,
    read_design,
    recommended_tasks,
)
from app.engines.decipher import compile_decipher
from app.engines.logic_qa import run_logic_qa
from app.errors import AppError
from app.main import create_app
from app.schemas.choice import ChoiceAttribute, ChoiceSetup
from app.schemas.questionnaire import (
    Option,
    ProgrammingSpec,
    Question,
    QuestionMedia,
    Questionnaire,
)
from tests.conftest import create_project
from tests.test_decipher_launch import _settings

ITEMS = ["Price", "Taste", "Brand", "Healthy", "Packaging", "Easy to find", "Value", "Green"]
ATTRIBUTES = [
    ChoiceAttribute(name="Brand", levels=["BrewCo", "Kaffina", "Cuppa"]),
    ChoiceAttribute(name="Price", levels=["$99", "$149", "$199", "$249"]),
    ChoiceAttribute(name="Warranty", levels=["1 year", "3 years"]),
]


def _maxdiff(**setup) -> Question:
    return Question(
        id="Q10",
        type="maxdiff",
        text="Which is most and least important?",
        options=[Option(code=i, label=label) for i, label in enumerate(ITEMS, 1)],
        programming=ProgrammingSpec(choice=ChoiceSetup(**setup)) if setup else None,
    )


def _conjoint(attributes=ATTRIBUTES, none_option: bool = True) -> Question:
    return Question(
        id="Q20",
        type="conjoint",
        text="Which would you buy?",
        programming=ProgrammingSpec(
            choice=ChoiceSetup(attributes=attributes, none_option=none_option, per_task=3)
        ),
    )


def _document(*questions: Question) -> Questionnaire:
    return Questionnaire(id="c", title="Choice study", questions=list(questions))


# ------------------------------------------------------------------ generating


def test_a_maxdiff_design_shows_every_item_equally_often() -> None:
    design = generate_maxdiff("Q10", list(range(1, 9)), ITEMS, 4, 6, 20, seed=3)

    assert len(design.rows) == 20 * 6
    assert all(len(set(row[2:])) == 4 for row in design.rows)
    assert design.stats.shown_min == design.stats.shown_max == 20 * 6 * 4 // 8
    assert design.stats.pairs_min >= 1 and design.stats.warnings == []
    assert generate_maxdiff("Q10", list(range(1, 9)), ITEMS, 4, 6, 20, seed=3).rows == design.rows
    assert recommended_tasks(8, 4) == 6


def test_a_conjoint_design_balances_levels_and_never_repeats_a_concept() -> None:
    design = generate_conjoint("Q20", ATTRIBUTES, 3, 12, 50, seed=3)

    assert len(design.rows) == 50 * 12 * 3
    assert design.stats.duplicate_concepts == 0
    assert design.stats.shown_max - design.stats.shown_min <= 2
    # Reason: brand has as many levels as concepts, so a task never repeats a brand.
    tasks: dict = {}
    for row in design.rows:
        tasks.setdefault((row[0], row[1]), []).append(row[3])
    assert all(len(set(brands)) == 3 for brands in tasks.values())


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (lambda: generate_maxdiff("Q", [1, 2], ["a", "b"], 2, 3, 1), "at least 3 items"),
        (lambda: generate_maxdiff("Q", [1, 2, 3, 4], list("abcd"), 4, 3, 1), "between 2 and 3"),
        (
            lambda: generate_conjoint("Q", [ChoiceAttribute(name="X", levels=["a"])], 3, 3, 1),
            "2 or more levels",
        ),
        (lambda: generate_conjoint("Q", ATTRIBUTES, 3, 0, 1), "between 1 and 40"),
    ],
)
def test_impossible_designs_are_refused(call, message) -> None:
    with pytest.raises(AppError) as raised:
        call()
    assert message in raised.value.message


# ------------------------------------------------------------------ the Excel layout


def test_a_downloaded_design_can_be_uploaded_again() -> None:
    maxdiff = generate_maxdiff("Q10", list(range(1, 9)), ITEMS, 4, 6, 5, seed=1)
    conjoint = generate_conjoint("Q20", ATTRIBUTES, 3, 4, 5, none_option=True, seed=1)

    again_md = read_design(design_workbook(maxdiff), "md.xlsx", "Q10", "maxdiff", list(range(1, 9)))
    again_cbc = read_design(
        design_workbook(conjoint), "cbc.xlsx", "Q20", "conjoint", none_option=True
    )

    assert again_md.rows == maxdiff.rows and again_md.source == "uploaded"
    assert again_cbc.rows == conjoint.rows
    assert [a.model_dump() for a in again_cbc.attributes] == [a.model_dump() for a in ATTRIBUTES]


def test_the_example_files_are_valid_designs() -> None:
    for kind, sheets in (
        ("maxdiff", ["Instructions", "Design", "Items"]),
        ("conjoint", ["Instructions", "Design", "Attributes"]),
    ):
        data = example_workbook(kind)
        assert load_workbook(io.BytesIO(data)).sheetnames == sheets
        design = read_design(data, "example.xlsx", "Q", kind)
        assert design.versions == 3 and design.stats.warnings == []


def _workbook(
    rows: list[list], attributes: list[list] | None = None, items: list[list] | None = None
) -> bytes:
    book = Workbook()
    book.active.title = "Design"
    for row in rows:
        book.active.append(row)
    for name, extra in (("Attributes", attributes), ("Items", items)):
        if extra is not None:
            sheet = book.create_sheet(name)
            for row in extra:
                sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("rows", "kind", "message"),
    [
        ([["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 9]], "maxdiff", "item code 9"),
        ([["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 1]], "maxdiff", "shows an item twice"),
        (
            [["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 2], [2, 1, 1, 2], [2, 2, 2, 3]],
            "maxdiff",
            "same number of tasks",
        ),
        ([["Version", "Task", "Item 1", "Item 2"], [2, 1, 1, 2]], "maxdiff", "numbered 1, 2, 3"),
        ([["Ver", "Task", "Item 1"], [1, 1, 1]], "maxdiff", "start with columns Version, Task"),
        (
            [["Version", "Task", "Concept", "Brand", "Price", "Warranty"], [1, 1, 1, 4, 1, 1]],
            "conjoint",
            "Brand level 4 does not exist",
        ),
        (
            [["Version", "Task", "Concept", "Brand", "Colour"], [1, 1, 1, 1, 1]],
            "conjoint",
            "Not found: Colour",
        ),
        (
            [["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 2], [1, 1, 3, 4], [1, 2, 5, 6]],
            "maxdiff",
            "Row 3 repeats version 1 task 1",
        ),
        (
            [["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 2, 3]],
            "maxdiff",
            "more values than the header has Item columns",
        ),
        (
            [["Version", "Task", *(f"Item {i}" for i in range(1, 9))], [1, 1, *range(1, 9)]],
            "maxdiff",
            "must show fewer items than the question has",
        ),
        (
            [
                ["Version", "Task", "Concept", "Brand", "Price", "Warranty"],
                [1, 1, 1, 1, 1, 1],
                [1, 1, 1, 2, 2, 2],
            ],
            "conjoint",
            "has concepts 1, 1; number them 1 to 2",
        ),
        (
            [
                ["Version", "Task", "Concept", "Brand", "Price", "Warranty"],
                [1, 1, 1, 1, 1, 1],
                [1, 1, 3, 2, 2, 2],
            ],
            "conjoint",
            "has concepts 1, 3",
        ),
        (
            [["Version", "Task", "Concept", "Brand", "Price", "Warranty"], [1, 1, 1, 1, 1, 1, 2]],
            "conjoint",
            "more values than the header has attribute columns",
        ),
    ],
)
def test_bad_design_files_are_explained(rows, kind, message) -> None:
    with pytest.raises(AppError) as raised:
        read_design(
            _workbook(rows),
            "bad.xlsx",
            "Q",
            kind,
            item_codes=list(range(1, 9)),
            attributes=ATTRIBUTES,
        )
    assert message in raised.value.message


def test_a_conjoint_file_brings_its_own_attributes() -> None:
    rows = [["Version", "Task", "Concept", "Size"], [1, 1, 1, 1], [1, 1, 2, 2]]
    design = read_design(
        _workbook(
            rows, [["Attribute", "Level", "Label"], ["Size", 1, "Small"], ["Size", 2, "Large"]]
        ),
        "cbc.xlsx",
        "Q20",
        "conjoint",
    )

    assert design.attributes[0].levels == ["Small", "Large"] and design.per_task == 2


def test_a_file_whose_own_text_contradicts_the_question_is_refused() -> None:
    maxdiff = [["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 2]]
    conjoint = [["Version", "Task", "Concept", "Brand", "Price", "Warranty"], [1, 1, 1, 1, 1, 1]]
    reversed_levels = [["Attribute", "Level", "Label"]] + [
        [a.name, number, label]
        for a in ATTRIBUTES
        for number, label in enumerate(reversed(a.levels), 1)
    ]

    with pytest.raises(AppError) as items:
        read_design(
            _workbook(maxdiff, items=[["Code", "Label"], [1, "Taste"], [2, "Price"]]),
            "md.xlsx",
            "Q10",
            "maxdiff",
            list(range(1, 9)),
            ITEMS,
        )
    with pytest.raises(AppError) as levels:
        read_design(
            _workbook(conjoint, attributes=reversed_levels),
            "cbc.xlsx",
            "Q20",
            "conjoint",
            attributes=ATTRIBUTES,
        )
    same = read_design(
        _workbook(maxdiff, items=[["Code", "Label"], [1, " price "], [2, "Taste"]]),
        "md.xlsx",
        "Q10",
        "maxdiff",
        list(range(1, 9)),
        ITEMS,
    )
    own_items = read_design(
        _workbook(
            [["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 2], [1, 2, 2, 3]],
            items=[["Code", "Label"], [1, "Red"], [2, "Green"], [3, "Blue"]],
        ),
        "md.xlsx",
        "Q10",
        "maxdiff",
    )

    assert 'calls code 1 "Taste", but in the question code 1 is "Price"' in items.value.message
    assert 'calls Brand level 1 "Cuppa", but in the question it is "BrewCo"' in (
        levels.value.message
    )
    assert same.rows == [[1, 1, 1, 2]]
    assert own_items.item_labels == ["Red", "Green", "Blue"]


def test_a_generated_maxdiff_puts_each_item_in_each_place_about_equally() -> None:
    design = generate_maxdiff("Q10", list(range(1, 9)), ITEMS, 4, 6, 10, seed=3)

    places = Counter((code, place) for row in design.rows for place, code in enumerate(row[2:]))

    # Reason: each item is shown 30 times over 4 places, so 7 or 8 times in each.
    assert {places[(code, place)] for code in range(1, 9) for place in range(4)} <= {7, 8}


# ------------------------------------------------------------------ the XML


class _Row:
    def __init__(self, label: str, index: int) -> None:
        self.label, self.index = label, index


class _Rows(list):
    order: list


class _Question:
    """Enough of a Decipher question for the exec that orders a MaxDiff task's rows."""

    def __init__(self, labels: list[str]) -> None:
        self.rows = _Rows(_Row(label, index) for index, label in enumerate(labels))
        # Reason: shuffle="rows" runs before the exec, so the exec must not rely on the order.
        self.rows.order = list(reversed(self.rows))


def _shown(root: ET.Element, label: str, version: int, task: int) -> list:
    """What a respondent with this version sees in this task, in order, as the XML runs."""
    names: dict = {}
    for node in root.iter("exec"):
        if node.get("when") == "init" and node.text.startswith(f"{label}_DESIGN"):
            exec(node.text, names)  # noqa: S102 - the init exec the survey runs
    radio = next(loop for loop in root.iter("loop") if loop.get("label") == label).find(
        "block/radio"
    )
    rows = radio.findall("row")

    class Version:
        class selected:  # noqa: N801 - Decipher's attribute name
            index = version - 1

    names[f"v{label}"] = Version
    if label.startswith("Q20"):
        return [
            names[f"{label}_concept"](version - 1, task, number)
            for number in range(1, len(rows) + 1)
            if rows[number - 1].get("label") != "none"
        ]
    question = _Question([row.get("label") for row in rows])
    names["current"] = question
    statement = radio.find("exec").text.replace("[loopvar: task]", str(task))
    exec(statement.replace(f"{label}_[loopvar: label]", "current"), names)  # noqa: S102
    visible = [
        row
        for row in rows
        if eval(  # noqa: S307 - the row's own condition, as Decipher evaluates it
            row.get("cond").replace("[loopvar: task]", str(task)), names
        )
    ]
    return [
        row.get("value") or row.get("label")
        for row in (rows[place.index] for place in _indexes(question.rows.order))
        if row in visible
    ]


def _indexes(order: list) -> list:
    return [_Row("", item) if isinstance(item, int) else item for item in order]


@pytest.mark.parametrize("codes", [list(range(1, 9)), [10, 20, 30, 40, 50, 60, 70, 80]])
def test_every_version_and_task_of_a_maxdiff_is_shown_as_designed(codes) -> None:
    question = _maxdiff().model_copy(
        update={
            "options": [Option(code=c, label=label) for c, label in zip(codes, ITEMS, strict=True)]
        }
    )
    generated = generate_maxdiff("Q10", codes, ITEMS, 4, 6, 3, seed=4)
    uploaded = read_design(design_workbook(generated), "md.xlsx", "Q10", "maxdiff", codes, ITEMS)

    for design in (generated, uploaded):
        root = ET.fromstring(compile_decipher(_document(question), {"Q10": design}).xml)
        radio = next(loop for loop in root.iter("loop")).find("block/radio")
        values = [row.get("value") for row in radio.findall("row")]
        for version, task, *items in design.rows:
            wanted = [str(code) if values[0] else f"r{code}" for code in items]
            assert _shown(root, "Q10", version, task) == wanted
    # Reason: Decipher stores a row's position unless it has a value; codes 1..8 are positions.
    assert values == ([None] * 8 if codes[0] == 1 else [str(code) for code in codes])
    assert radio.get("shuffle") == "rows"


def test_every_conjoint_concept_shows_the_designed_levels() -> None:
    design = generate_conjoint("Q20", ATTRIBUTES, 3, 4, 3, none_option=True, seed=4)
    root = ET.fromstring(compile_decipher(_document(_conjoint()), {"Q20": design}).xml)

    for version, task in {(row[0], row[1]) for row in design.rows}:
        wanted = [
            "<br/>".join(
                f"{a.name}: {a.levels[level - 1]}"
                for a, level in zip(ATTRIBUTES, row[3:], strict=True)
            )
            for row in design.rows
            if (row[0], row[1]) == (version, task)
        ]
        assert _shown(root, "Q20", version, task) == wanted


def test_a_design_that_no_longer_fits_its_question_is_flagged() -> None:
    maxdiff = generate_maxdiff("Q10", list(range(1, 7)), ITEMS[:6], 3, 4, 2, seed=1)
    conjoint = generate_conjoint("Q20", ATTRIBUTES[:2], 3, 4, 2, none_option=True, seed=1)

    program = compile_decipher(
        _document(_maxdiff(), _conjoint(attributes=ATTRIBUTES[:2], none_option=False)),
        {"Q10": maxdiff, "Q20": conjoint},
    )
    loop = next(
        node for node in ET.fromstring(program.xml).iter("loop") if node.get("label") == "Q20"
    )

    assert program.validation_status == "passed_with_warnings"
    assert any("not in the design: 7, 8" in warning for warning in program.warnings)
    # Reason: None is a setting of the question, so turning it off drops it from the survey.
    assert [row.get("label") for row in loop.find("block/radio").findall("row")] == [
        "c1",
        "c2",
        "c3",
    ]
    changed = compile_decipher(_document(_conjoint()), {"Q20": conjoint})
    assert any("attributes and levels differ" in warning for warning in changed.warnings)


def test_exercises_are_programmed_as_loops_over_their_design() -> None:
    document = _document(_maxdiff(per_task=4, tasks=6), _conjoint())
    designs = {
        "Q10": generate_maxdiff("Q10", list(range(1, 9)), ITEMS, 4, 6, 3, seed=1),
        "Q20": generate_conjoint("Q20", ATTRIBUTES, 3, 5, 2, none_option=True, seed=1),
    }

    program = compile_decipher(document, designs)
    root = ET.fromstring(program.xml)

    assert program.validation_status == "passed", program.issues
    init = [node.text for node in root.iter("exec") if node.get("when") == "init"]
    assert init[0].startswith("Q10_DESIGN = [[[") and "def Q20_concept(" in init[1]
    loops = {loop.get("label"): loop for loop in root.iter("loop")}
    assert [len(loops[label].findall("looprow")) for label in ("Q10", "Q20")] == [6, 5]
    task = loops["Q10"].find("block/radio")
    assert task.get("label") == "Q10_[loopvar: label]" and task.get("unique") == "1"
    assert [col.text for col in task.findall("col")] == ["Most important", "Least important"]
    assert (
        task.find("row").get("cond") == "1 in Q10_DESIGN[vQ10.selected.index][[loopvar: task] - 1]"
    )
    concepts = loops["Q20"].find("block/radio").findall("row")
    assert concepts[0].text == "${Q20_concept(vQ20.selected.index, [loopvar: task], 1)}"
    assert concepts[-1].get("value") == "99"
    version = next(node for node in root.iter("radio") if node.get("label") == "vQ10")
    assert len(version.findall("row")) == 3
    result = run_logic_qa(document, program.xml, [item.model_dump() for item in program.items], 50)
    assert result["agreement"] == 100.0


def test_an_exercise_without_a_design_is_a_to_do() -> None:
    program = compile_decipher(_document(_maxdiff()))

    assert program.validation_status == "passed_with_warnings"
    assert "PROGRAMMER TODO: Q10 is a MaxDiff exercise with no design yet" in program.xml


# ------------------------------------------------------------------ the API


def _project(client: TestClient, *questions: Question) -> str:
    project = create_project(client)
    saved = client.post(
        f"/api/projects/{project['id']}/questionnaires",
        json=_document(*questions).model_dump(mode="json"),
    )
    assert saved.status_code == 200, saved.text
    return project["id"]


def test_generating_designs_and_rebuilding_the_survey(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = _project(client, _maxdiff(), _conjoint())
        listed = client.get(f"/api/projects/{project_id}/choice-designs").json()
        client.post(f"/api/projects/{project_id}/questionnaires/decipher")
        made = client.post(
            f"/api/projects/{project_id}/choice-designs/Q10/generate",
            json={"versions": 4, "seed": 2},
        )
        client.post(f"/api/projects/{project_id}/choice-designs/Q20/generate", json={"tasks": 6})
        artifacts = client.get(f"/api/projects/{project_id}/artifacts").json()
    assert [e["question_id"] for e in listed["exercises"]] == ["Q10", "Q20"]
    assert (
        listed["exercises"][0]["setup"]["tasks"] == recommended_tasks(8, 2)
        or listed["exercises"][0]["design"] is None
    )
    assert made.status_code == 200, made.text
    body = made.json()
    assert body["summary"].startswith("Generated a 4-version design for Q10")
    assert "The XML is rebuilt with it" in body["summary"] and body["artifact_id"]
    assert body["exercises"][0]["design"]["file_id"]
    survey = next(a for a in artifacts if a["type"] == "decipher_survey")["latest"]["content"]
    assert "Q10_DESIGN" in survey["xml"] and "Q20_DESIGN" in survey["xml"]
    assert sum(a["type"] == "choice_design" for a in artifacts) == 2


def test_uploading_a_design_and_the_example_downloads(tmp_path) -> None:
    rows = [
        ["Version", "Task", "Item 1", "Item 2", "Item 3"],
        [1, 1, 1, 2, 3],
        [1, 2, 4, 5, 6],
        [1, 3, 7, 8, 1],
    ]
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = _project(client, _maxdiff())
        uploaded = client.post(
            f"/api/projects/{project_id}/choice-designs/Q10/upload",
            files={"file": ("mine.xlsx", _workbook(rows), "application/octet-stream")},
        )
        wrong = client.post(
            f"/api/projects/{project_id}/choice-designs/Q10/upload",
            files={
                "file": (
                    "mine.xlsx",
                    _workbook([["Version", "Task", "Item 1", "Item 2"], [1, 1, 1, 99]]),
                    "x",
                )
            },
        )
        not_xlsx = client.post(
            f"/api/projects/{project_id}/choice-designs/Q10/upload",
            files={"file": ("mine.csv", b"Version,Task", "text/csv")},
        )
        example = client.get("/api/choice-designs/example/conjoint")
        missing = client.get("/api/choice-designs/example/other")
    assert uploaded.status_code == 200, uploaded.text
    design = uploaded.json()["exercises"][0]["design"]
    assert (
        design["source"] == "uploaded"
        and design["filename"] == "mine.xlsx"
        and design["tasks"] == 3
    )
    assert "Program the survey to put it in the XML." in uploaded.json()["summary"]
    assert wrong.status_code == 422 and "item code 99" in wrong.text
    assert not_xlsx.status_code == 422
    assert (
        example.status_code == 200
        and "cbc-design-example.xlsx" in example.headers["content-disposition"]
    )
    assert missing.status_code == 404


def test_a_conjoint_without_attributes_asks_for_them(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = _project(client, _conjoint(attributes=[]))
        refused = client.post(f"/api/projects/{project_id}/choice-designs/Q20/generate", json={})
    assert refused.status_code != 200 and "no attributes and levels yet" in refused.text


def test_media_go_on_the_question_each_exercise_task_asks() -> None:
    media = [
        QuestionMedia(
            id="m1",
            question_id="Q10",
            file_id="f1",
            filename="pack1.png",
            kind="image",
            place="answer",
            code="1",
        ),
        QuestionMedia(id="m2", question_id="Q10", file_id="f2", filename="top.png", kind="image"),
        QuestionMedia(
            id="m3", question_id="Q20", file_id="f3", filename="machine.png", kind="image"
        ),
    ]
    document = _document(_maxdiff(), _conjoint()).model_copy(update={"media": media})
    designs = {
        "Q10": generate_maxdiff("Q10", list(range(1, 9)), ITEMS, 4, 6, 2, seed=1),
        "Q20": generate_conjoint("Q20", ATTRIBUTES, 3, 4, 2, none_option=True, seed=1),
    }

    program = compile_decipher(document, designs)
    root = ET.fromstring(program.xml)
    tasks = {
        loop.get("label"): loop.find("block/radio")
        for loop in root.iter("loop")
        if loop.get("label") in {"Q10", "Q20"}
    }

    # Reason: checked live, the images load beside each MaxDiff item and under the wording.
    assert not [warning for warning in program.warnings if "media not placed" in warning]
    item = next(row for row in tasks["Q10"].findall("row") if row.get("label") == "r1")
    assert item.find("img").get("src") == "[rel pack1.png]"
    assert tasks["Q10"].find("title/img").get("src") == "[rel top.png]"
    assert tasks["Q20"].find("title/img").get("src") == "[rel machine.png]"
