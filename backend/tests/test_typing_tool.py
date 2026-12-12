"""Segment typing tools programmed into the survey, scored offline exactly as the survey does."""

import random
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd

from app.engines.decipher import compile_decipher
from app.engines.plan_tests import plan_checks, run_plan_tests
from app.engines.request_check import Survey, labels_for, walk
from app.engines.segmentation import classify, compare_solutions
from app.engines.typing_tool import (
    from_segmentation,
    from_weights,
    match_inputs,
    read_weights,
    score,
    typed_segment,
)
from app.schemas.decipher import QuotaSheet
from app.schemas.programming_request import Cell, ScriptedAnswer
from app.schemas.questionnaire import (
    DerivedValue,
    Option,
    Question,
    Questionnaire,
    TypingInput,
    TypingTool,
)

AGREE = [Option(code=code, label=f"Point {code}") for code in range(1, 6)]
GRID = Question(
    id="Q5",
    type="grid",
    text="How much do you agree?",
    options=AGREE,
    matrix_items=["I plan ahead", "I like new brands", "Price matters most"],
)
SINGLE = Question(id="Q6", type="single_select", text="How often?", options=AGREE[::-1])
MULTI = Question(
    id="Q7",
    type="multi_select",
    text="Which do you use?",
    options=[Option(code=c, label=f"Brand {c}") for c in (1, 2, 3)],
)
NUMBER = Question(id="Q8", type="numeric", text="How many trips?")
QUESTIONS = [GRID, SINGLE, MULTI, NUMBER]
INPUTS = [
    TypingInput(name="Q5r1", question="Q5", row="1"),
    TypingInput(name="Q5r3", question="Q5", row="3"),
    TypingInput(name="Q6", question="Q6"),
    TypingInput(name="Q7r2", question="Q7", row="2"),
    TypingInput(name="Q8", question="Q8"),
]
TOOL = TypingTool(
    id="hSEG",
    label="Segment",
    inputs=INPUTS,
    values=[
        DerivedValue(code=1, label="Planners"),
        DerivedValue(code=2, label="Explorers"),
        DerivedValue(code=3, label="Bargain hunters"),
    ],
    intercepts={"1": 0.0, "2": 0.4, "3": -0.25},
    weights={
        "1": {"Q5r1": 1.2, "Q5r3": -0.3, "Q6": 0.1, "Q7r2": 0.0, "Q8": 0.02},
        "2": {"Q5r1": -0.4, "Q5r3": 0.1, "Q6": 0.6, "Q7r2": 1.5, "Q8": -0.01},
        "3": {"Q5r1": 0.1, "Q5r3": 1.1, "Q6": -0.2, "Q7r2": -0.5, "Q8": 0.05},
    },
)


def _program(tool: TypingTool = TOOL):
    document = Questionnaire(
        id="t", title="T", use_resources=False, questions=QUESTIONS, typing_tools=[tool]
    )
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
    return document, program


def _respondent(rng: random.Random) -> tuple[list[ScriptedAnswer], dict, list[float]]:
    """Random answers, as scripted answers, as the logic test keeps them, and as numbers."""
    grid = {str(row): rng.randint(1, 5) for row in (1, 2, 3)}
    single = rng.randint(1, 5)
    ticked = sorted(rng.sample([1, 2, 3], rng.randint(1, 3)))
    trips = rng.randint(0, 40)
    scripted = [
        ScriptedAnswer(question="Q5", cells=[Cell(row=r, value=str(v)) for r, v in grid.items()]),
        ScriptedAnswer(question="Q6", codes=[str(single)]),
        ScriptedAnswer(question="Q7", codes=[str(c) for c in ticked]),
        ScriptedAnswer(question="Q8", value=str(trips)),
    ]
    kept = {"Q5": grid, "Q6": single, "Q7": ticked, "Q8": trips}
    numbers = [grid["1"], grid["3"], single, 1.0 if 2 in ticked else 0.0, trips]
    return scripted, kept, [float(n) for n in numbers]


def test_the_survey_types_every_respondent_as_the_weights_do() -> None:
    document, program = _program()
    root = ET.fromstring(program.xml.split("?>", 1)[1])
    node = next(e for e in root.iter() if e.get("label") == "hSEG")
    assert node.tag == "radio" and "execute" in node.get("where")
    code = "\n".join(e.text or "" for e in root.iter("exec"))
    # Answers are read by which answer is ticked, never by position.
    assert "Q5.r1.c1" in code and "Q6.r" in code and "(1 if Q7.r2 else 0)" in code
    survey = Survey(program.xml, program.data_files)
    labels = labels_for(document, program)
    rows = {row.label: index for index, row in enumerate(survey.questions["hSEG"].rows)}
    questions = {q.id: q for q in QUESTIONS}
    rng = random.Random(3)
    seen = set()
    for _ in range(60):
        scripted, kept, numbers = _respondent(rng)
        run = walk(survey, {a.question: a for a in scripted}, labels, 1, set())
        assert run.completed and not run.unsimulated, (run.unsimulated, run.failures)
        expected = score(TOOL, numbers)
        assert typed_segment(TOOL, kept, questions) == expected
        got = run.state["hSEG"].single
        assert rows[got] == [v.code for v in TOOL.values].index(expected)
        seen.add(expected)
    assert seen == {1, 2, 3}


def test_a_skipped_input_leaves_the_segment_blank() -> None:
    document, program = _program()
    survey = Survey(program.xml, program.data_files)
    labels = labels_for(document, program)
    scripted, *_ = _respondent(random.Random(1))
    answers = {a.question: a for a in scripted if a.question != "Q8"}
    answers["Q8"] = ScriptedAnswer(question="Q8")
    run = walk(survey, answers, labels, 1, set())
    assert run.state.get("hSEG") is None or run.state["hSEG"].single is None
    assert score(TOOL, [1, 1, 1, 0, None]) is None


def test_generated_checks_put_one_respondent_in_each_segment_and_pass() -> None:
    document, program = _program()
    checks = plan_checks(document)
    typed = [check for check in checks if check.name.startswith("hSEG")]
    assert len(typed) == 3
    for check in typed:
        grid = next(a for a in check.answers if a.question == "Q5")
        # Every grid row is answered and something is ticked, or the live survey stops them.
        assert [cell.row for cell in grid.cells] == ["1", "2", "3"]
        assert next(a for a in check.answers if a.question == "Q7").codes
    report = run_plan_tests(document, program, respondents=10)
    statuses = {c["name"]: c["status"] for c in report["checks"] if c["name"].startswith("hSEG")}
    assert set(statuses.values()) == {"passed"}, report["checks"]


def test_a_segment_no_answers_reach_is_a_warning() -> None:
    weights = {key: dict(value) for key, value in TOOL.weights.items()}
    hopeless = TOOL.model_copy(
        update={"intercepts": {**TOOL.intercepts, "3": -1000.0}, "weights": weights}
    )
    _, program = _program(hopeless)
    assert any("no answers put a respondent in Bargain hunters" in w for w in program.warnings)


def test_a_tool_that_reads_a_missing_row_is_a_warning_not_code() -> None:
    wrong = TOOL.model_copy(
        update={"inputs": [*INPUTS[:-1], TypingInput(name="Q8", question="Q9")]}
    )
    _, program = _program(wrong)
    assert any("Q9, which is not in the questionnaire" in w for w in program.warnings)
    assert "typing_hSEG" not in program.xml


def test_data_columns_and_sheet_rows_find_their_questions() -> None:
    document = Questionnaire(id="t", title="T", questions=QUESTIONS)
    found, unmatched = match_inputs(["Q5r2", "q5_3", "Q6", "Q7_r3", "Q8", "AGE"], document)
    assert [(i.question, i.row) for i in found] == [
        ("Q5", "2"),
        ("Q5", "3"),
        ("Q6", None),
        ("Q7", "3"),
        ("Q8", None),
    ]
    assert unmatched == ["AGE"]
    mapped, unmatched = match_inputs(["AGE"], document, {"AGE": "Q8"})
    assert mapped[0].question == "Q8" and not unmatched


def test_a_client_weights_sheet_either_way_round() -> None:
    document = Questionnaire(id="t", title="T", questions=QUESTIONS)
    columns = QuotaSheet(
        name="Weights",
        rows=[
            ["Classification function", None, None],
            ["Variable", "Seg A", "Seg B"],
            ["Q5r1", "0.5", "-0.5"],
            ["Q6", "1.25", "0.75"],
            ["(Constant)", "-2", "1"],
        ],
    )
    rows = QuotaSheet(
        name="Weights",
        rows=[
            ["Segment", "Constant", "Q5r1", "Q6"],
            ["Seg A", "-2", "0.5", "1.25"],
            ["Seg B", "1", "-0.5", "0.75"],
        ],
    )
    for sheet in (columns, rows):
        names, segments, constants, weights = read_weights([sheet])
        assert names == ["Q5r1", "Q6"] and segments == ["Seg A", "Seg B"]
        assert constants == {"1": -2.0, "2": 1.0} and weights["1"]["Q6"] == 1.25
    tool = from_weights([columns], document, name="hSEG", label="Segment")
    assert [v.label for v in tool.values] == ["Seg A", "Seg B"]
    assert score(tool, [5, 5]) == 1 and score(tool, [1, 1]) == 2


def test_segmentation_weights_type_the_same_in_the_survey_as_in_excel() -> None:
    rng = np.random.default_rng(4)
    centres = np.array([[5, 1, 4], [1, 5, 2], [3, 3, 5]])
    rows = []
    for centre in centres:
        for _ in range(60):
            rows.append(np.clip(np.round(centre + rng.normal(0, 0.7, 3)), 1, 5))
    frame = pd.DataFrame(rows, columns=["Q5r1", "Q5r2", "Q5r3"])
    content = compare_solutions(frame, ["Q5r1", "Q5r2", "Q5r3"], [3])
    content["chosen"] = 3
    content["solutions"][0]["profiles"][0]["name"] = "Planners"
    document = Questionnaire(id="t", title="T", use_resources=False, questions=[GRID])
    tool = from_segmentation(content, document, name="hSEG", label="Segment")
    assert tool.values[0].label == "Planners" and tool.source == "Segments: 3-segment solution"
    typing = content["solutions"][0]["typing"]
    document = document.model_copy(update={"typing_tools": [tool]})
    program = compile_decipher(document)
    survey = Survey(program.xml, program.data_files)
    labels = labels_for(document, program)
    order = [v.code for v in tool.values]
    hseg = survey.questions["hSEG"].rows
    for answers in rng.integers(1, 6, size=(40, 3)):
        values = dict(zip(["1", "2", "3"], (int(a) for a in answers), strict=True))
        expected = classify(typing, {f"Q5r{r}": v for r, v in values.items()})
        scripted = ScriptedAnswer(
            question="Q5", cells=[Cell(row=r, value=str(v)) for r, v in values.items()]
        )
        run = walk(survey, {"Q5": scripted}, labels, 1, set())
        got = run.state["hSEG"].single
        assert order[[row.label for row in hseg].index(got)] == expected


def test_typing_tools_through_the_routes(client) -> None:
    from tests.conftest import create_project
    from tests.test_decipher_launch import _decipher_content

    document = Questionnaire(id="t", title="T", use_resources=False, questions=QUESTIONS)
    pid = create_project(client)["id"]
    client.post(f"/api/projects/{pid}/questionnaires", json=document.model_dump(mode="json"))
    client.post(f"/api/projects/{pid}/questionnaires/decipher")
    sheet = "Variable,Seg A,Seg B\nQ5r1,0.5,-0.5\nTRIPS,0.1,0.2\nConstant,-2,1\n"
    unmatched = client.post(
        f"/api/projects/{pid}/decipher/typing-tools/from-weights",
        data={"name": "hSEG", "label": "Segment"},
        files={"file": ("weights.csv", sheet.encode(), "text/csv")},
    )
    assert unmatched.status_code == 400 and "TRIPS" in unmatched.json()["error"]["message"]
    added = client.post(
        f"/api/projects/{pid}/decipher/typing-tools/from-weights",
        data={"name": "hSEG", "label": "Segment", "mapping": '{"TRIPS": "Q8"}'},
        files={"file": ("weights.csv", sheet.encode(), "text/csv")},
    )
    assert added.status_code == 200, added.text
    [tool] = added.json()["typing_tools"]
    assert tool["segments"] == ["Seg A", "Seg B"] and tool["after"] == "Q8"
    assert "typing_hSEG" in _decipher_content(client, pid)["xml"]
    removed = client.delete(f"/api/projects/{pid}/decipher/typing-tools/hSEG")
    assert removed.status_code == 200 and removed.json()["typing_tools"] == []
