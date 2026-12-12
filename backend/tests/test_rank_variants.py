"""Rank questions: rank values, plain drop-downs, top-N counting, and unranked items as 0."""

import xml.etree.ElementTree as ET

from app.engines.decipher import compile_decipher
from app.engines.request_check import Labels, Survey, walk
from app.schemas.programming_request import Cell, ScriptedAnswer
from app.schemas.questionnaire import AutoFill, Option, ProgrammingSpec, Question, Questionnaire

ITEMS = [
    Option(code=c, label=t) for c, t in [(1, "Price"), (2, "Taste"), (3, "Brand"), (4, "Pack")]
]


def _build(**spec: object):
    question = Question(
        id="Q2",
        type="rank",
        text="Rank your top 2.",
        options=ITEMS,
        programming=ProgrammingSpec(**spec),
    )
    program = compile_decipher(
        Questionnaire(id="r", title="R", use_resources=False, questions=[question])
    )
    root = ET.fromstring(program.xml.split("?>", 1)[1])
    return program, next(e for e in root.iter("select") if e.get("label") == "Q2")


def _walk(program, cells: dict[str, str]):
    survey = Survey(program.xml)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    answer = ScriptedAnswer(question="Q2", cells=[Cell(row=r, value=v) for r, v in cells.items()])
    return walk(survey, {"Q2": answer}, labels, 1, set())


def test_rank_choices_carry_the_rank_and_top_n_counts_ranked_rows() -> None:
    program, node = _build(rank_positions=2)
    assert node.get("uses", "").startswith("ranksort") and node.get("minRanks") == "2"
    assert [c.get("value") for c in node.findall("choice")] == ["1", "2"]
    assert "row.any" in node.find("validate").text
    assert _walk(program, {"r2": "ch1", "r4": "ch2"}).completed
    assert _walk(program, {"r2": "ch1"}).errors == {"Q2": "Please rank exactly 2 items"}


def test_dropdown_ranks_without_the_rank_sort() -> None:
    _, node = _build(rank_positions=2, dropdown=True)
    assert node.get("uses") is None and node.get("minRanks") is None
    assert node.get("unique") == "none,cols"


def test_unranked_items_are_zero_in_a_hidden_list() -> None:
    program, _ = _build(rank_positions=2, autofill=AutoFill(mode="zero_unselected", source="Q2"))
    run = _walk(program, {"r3": "ch1", "r1": "ch2"})
    assert run.completed and not run.unsimulated, run.unsimulated
    assert run.state["Q2_RANK"].cells == {"r1": 2, "r2": 0, "r3": 1, "r4": 0}


def test_the_live_runner_sets_the_scripted_rank_of_each_row() -> None:
    from app.services.live_respondent import plan_answer

    program, _ = _build(rank_positions=2)
    survey = Survey(program.xml)
    question = survey.questions["Q2"]
    inputs = [
        {"id": f"ans9.0.{row}", "tag": "select", "options": ["-1", "0", "1"]} for row in range(4)
    ] + [{"id": "clone-ans9.0.0", "tag": "select", "options": ["-1", "0", "1"]}]
    scripted = ScriptedAnswer(
        question="Q2", cells=[Cell(row="4", value="1"), Cell(row="2", value="2")]
    )
    plan = plan_answer(question, "Q2", inputs, scripted, {"2": "r2", "4": "r4"}, {}, None, set())
    assert not plan.problem
    assert [(op.id, op.value) for op in plan.ops] == [("ans9.0.3", "0"), ("ans9.0.1", "1")]
    assert [(c.row, c.value) for c in plan.recorded.cells] == [("r4", "ch1"), ("r2", "ch2")]
