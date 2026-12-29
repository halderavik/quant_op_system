"""Live respondent runner: answering Decipher pages, reading endings, judging checks."""

import asyncio
import contextlib
import random
from typing import Any

from app.engines.decipher import compile_decipher
from app.engines.request_check import Survey, labels_for
from app.schemas.programming_request import (
    CheckResult,
    Expectation,
    OpenText,
    ProgrammingRequest,
    RequestCheck,
    ScriptedAnswer,
)
from app.schemas.questionnaire import LoopSpec, Option, ProgrammingSpec, Question, Questionnaire
from app.services import live_respondent as live
from app.services.programming_requests import _status


def _options(*pairs: tuple[int, str]) -> list[Option]:
    return [Option(code=code, label=label) for code, label in pairs]


def _document() -> Questionnaire:
    brands = _options((1, "Alpha"), (2, "Beta")) + [Option(code=98, label="Other", open_text=True)]
    return Questionnaire(
        id="live",
        title="Live",
        questions=[
            Question(
                id="S1",
                type="single_select",
                text="Gender?",
                options=_options((1, "Man"), (2, "Woman"))
                + [Option(code=3, label="Prefer not to say", terminate=True)],
            ),
            Question(
                id="S2",
                type="numeric",
                text="Age?",
                programming=ProgrammingSpec(min_value=18, max_value=99),
            ),
            Question(id="Q1", type="multi_select", text="Brands?", options=brands),
            Question(
                id="Q2",
                type="grid",
                text="Rate",
                options=_options((1, "Poor"), (2, "Good")),
                matrix_items=["Alpha", "Beta"],
            ),
            Question(
                id="Q3",
                type="allocation",
                text="Split 100",
                options=_options((1, "Alpha"), (2, "Beta")),
                programming=ProgrammingSpec(total=100),
            ),
            Question(
                id="L1",
                type="single_select",
                text="How often do you buy [BRAND]?",
                options=_options((1, "Often"), (2, "Rarely")),
                programming=ProgrammingSpec(loop=LoopSpec(source="Q1", placeholder="[BRAND]")),
            ),
        ],
    )


def _build() -> tuple[Survey, Any]:
    document = _document()
    program = compile_decipher(document)
    return Survey(program.xml), labels_for(document, program)


def _inputs(prefix: int, cells: list[tuple[int, int, str]]) -> list[dict[str, Any]]:
    return [
        {
            "id": f"ans{prefix}.{col}.{row}",
            "name": f"ans{prefix}.{col}.{row}",
            "tag": "input",
            "type": kind,
            "value": "",
            "cell": "",
            "options": [],
        }
        for col, row, kind in cells
    ]


def test_radio_takes_the_scripted_code_and_avoids_screen_outs_by_default() -> None:
    survey, labels = _build()
    question = survey.questions["S1"]
    inputs = _inputs(1, [(0, row, "radio") for row in range(3)])
    rows = labels.rows["S1"]
    scripted = live.plan_answer(
        question, "S1", inputs, ScriptedAnswer(question="S1", codes=["3"]), rows, {}, None, set()
    )
    assert [op.id for op in scripted.ops] == ["ans1.0.2"]
    assert scripted.recorded.codes == [rows["3"]]
    avoid = live.avoid_rows(survey)
    assert rows["3"] in avoid["S1"]
    default = live.plan_answer(question, "S1", inputs, None, rows, {}, None, avoid["S1"])
    assert default.ops[0].id == "ans1.0.0"
    shuffled = [
        live.plan_answer(question, "S1", inputs, None, rows, {}, random.Random(seed), avoid["S1"])
        .ops[0]
        .id
        for seed in range(20)
    ]
    assert "ans1.0.2" not in shuffled


def test_checkbox_fills_the_other_box_only_when_other_is_chosen() -> None:
    survey, labels = _build()
    question = survey.questions["Q1"]
    rows = labels.rows["Q1"]
    inputs = _inputs(2, [(0, row, "checkbox") for row in range(3)]) + [
        {
            "id": "oe2.0",
            "name": "oe2.0",
            "tag": "input",
            "type": "text",
            "value": "",
            "cell": f"Q1_{rows['98']}",
            "options": [],
        }
    ]
    plan = live.plan_answer(
        question,
        "Q1",
        inputs,
        ScriptedAnswer(question="Q1", codes=["1", "98"], open=[OpenText(code="98", text="Own")]),
        rows,
        {},
        None,
        set(),
    )
    checked = {op.id for op in plan.ops if op.action == "check" and op.value}
    assert checked == {"ans2.0.0", "ans2.0.2"}
    assert any(op.id == "oe2.0" and op.value == "Own" for op in plan.ops)
    default = live.plan_answer(question, "Q1", inputs, None, rows, {}, None, set())
    assert any(op.id == "oe2.0" and op.value == "" for op in default.ops)


def test_grid_and_allocation_answers() -> None:
    survey, labels = _build()
    grid = live.plan_answer(
        survey.questions["Q2"],
        "Q2",
        _inputs(3, [(col, row, "radio") for row in range(2) for col in range(2)]),
        None,
        labels.rows["Q2"],
        labels.cols["Q2"],
        None,
        set(),
    )
    assert {op.id for op in grid.ops if op.value} == {"ans3.0.0", "ans3.0.1"}
    split = live.plan_answer(
        survey.questions["Q3"],
        "Q3",
        _inputs(4, [(0, row, "number") for row in range(2)]),
        None,
        labels.rows["Q3"],
        {},
        None,
        set(),
    )
    assert sorted(op.value for op in split.ops) == ["0", "100"]


def test_a_grid_is_answered_only_with_boxes_that_are_on_the_page() -> None:
    xml = (
        '<survey><checkbox label="Q8" grouping="cols" atleast="1"><title>Bought</title>'
        '<col label="c1">Coffee</col><col label="c2">Tea</col><row label="r1">Acme</row>'
        '<row label="r2">Bolt</row><row label="r98" open="1">Other</row>'
        '<row label="r99" exclusive="1">None</row></checkbox></survey>'
    )
    question = live.Survey(xml).questions["Q8"]
    # Coffee is not on the page; Acme is not offered for Tea.
    inputs = _inputs(8, [(1, row, "checkbox") for row in range(4)])
    inputs[0]["disabled"] = True
    for seed in range(20):
        plan = live.plan_answer(question, "Q8", inputs, None, {}, {}, random.Random(seed), set())
        assert {op.id for op in plan.ops if op.value} == {"ans8.1.1"}


def test_loop_pages_match_their_question() -> None:
    survey, _ = _build()
    templates = live.Templates(survey)
    looped = templates.find("L1_2")
    assert looped is not None and looped.in_loop
    assert templates.find("S1") is survey.questions["S1"]
    assert templates.find("Nope") is None


def test_endings_from_the_exit_message() -> None:
    complete = "Thank you for taking our survey. Your efforts are greatly appreciated!"
    assert live.ending_of(complete) == "completed"
    assert live.ending_of("Thank you for taking our survey.") == "terminated"
    assert live.ending_of(None, "Some page") == "ended"
    survey, _ = _build()
    exits = live.exit_messages(survey)
    assert live.ending_of(exits["completed"], exits=exits) == "completed"
    assert live.ending_of(exits["terminated"], exits=exits) == "terminated"
    spanish = {"completed": "¡Gracias!", "terminated": "Gracias."}
    assert live.ending_of("¡Gracias!", exits=spanish) == "completed"
    assert live.ending_of("Gracias.", exits=spanish) == "terminated"


class FakePage:
    """A survey of fixed pages; Continue moves to the next one or shows an error."""

    def __init__(self, pages: list[dict[str, Any]], error_when: Any = None) -> None:
        self.pages = pages
        self.index = 0
        self.applied: list[dict[str, Any]] = []
        self.error_when = error_when
        self.error = ""

    async def evaluate(self, script: str, arg: Any = None) -> Any:
        if script == live.READ_PAGE:
            page = dict(self.pages[self.index])
            if self.error:
                page["questions"] = [
                    {**item, "error": self.error} for item in page.get("questions", [])
                ]
            return page
        if script == live.APPLY:
            self.applied = arg
            return []
        if script == live.SUBMIT:
            message = self.error_when(self.index, self.applied) if self.error_when else ""
            if message:
                self.error = message
            else:
                self.error = ""
                self.index += 1
            return True
        raise AssertionError("unexpected script")

    @contextlib.asynccontextmanager
    async def expect_navigation(self, **_: Any) -> Any:
        yield


def _page(label: str, inputs: list[dict[str, Any]], title: str = "") -> dict[str, Any]:
    return {
        "questions": [{"label": label, "title": title or label, "error": "", "inputs": inputs}],
        "exit": None,
        "error": "",
        "next": True,
        "text": "",
    }


_END = {
    "questions": [],
    "exit": "Thank you for taking our survey.",
    "error": "",
    "next": False,
    "text": "",
}
_DONE = {**_END, "exit": _END["exit"] + " Your efforts are greatly appreciated!"}


def test_take_survey_records_a_screen_out_and_judges_checks() -> None:
    survey, labels = _build()
    page = FakePage([_page("S1", _inputs(1, [(0, row, "radio") for row in range(3)])), _END])
    answers = {labels.questions["S1"]: ScriptedAnswer(question="S1", codes=["3"])}
    run = asyncio.run(live.take_survey(page, survey, answers, labels))
    assert run.ending == "terminated" and run.run.terminated_after == "S1"
    check = RequestCheck(
        name="screen-out", answers=[], expect=[Expectation(kind="terminated", question="S1")]
    )
    assert live.judge(survey, check, run, labels).status == "passed"
    wrong = RequestCheck(name="done", answers=[], expect=[Expectation(kind="completed")])
    assert live.judge(survey, wrong, run, labels).status == "failed"


def test_take_survey_stops_at_an_error_and_follows_loops() -> None:
    survey, labels = _build()

    def refuse_young(index: int, applied: list[dict[str, Any]]) -> str:
        return (
            "Please enter a number from 18 to 99"
            if index == 0 and applied[0]["value"] == "10"
            else ""
        )

    age = _page("S2", _inputs(5, [(0, 0, "number")]))
    page = FakePage([age, _DONE], refuse_young)
    run = asyncio.run(
        live.take_survey(page, survey, {"S2": ScriptedAnswer(question="S2", value="10")}, labels)
    )
    assert "18" in run.run.errors["S2"]
    loop_page = _page(
        "L1_1", _inputs(6, [(0, 0, "radio"), (0, 1, "radio")]), "How often do you buy Beta?"
    )
    looped = asyncio.run(live.take_survey(FakePage([loop_page, _DONE]), survey, {}, labels))
    assert looped.ending == "completed"
    template = labels.questions["L1"]
    assert template in looped.run.asked and "L1_1" in looped.run.asked
    check = RequestCheck(
        name="loop", answers=[], expect=[Expectation(kind="text", question="L1", value="Beta")]
    )
    assert live.judge(survey, check, looped, labels).status == "passed"


def test_a_page_the_xml_does_not_know_is_reported_not_guessed() -> None:
    survey, labels = _build()
    run = asyncio.run(live.take_survey(FakePage([_page("ZZ", []), _DONE]), survey, {}, labels))
    assert "ZZ" in run.problem
    check = RequestCheck(name="any", answers=[], expect=[Expectation(kind="completed")])
    assert live.judge(survey, check, run, labels).status == "not_simulated"


def test_live_runs_settle_unsimulated_checks_and_live_failures_count() -> None:
    request = ProgrammingRequest(id="R1", text="x", custom=[], checks=[])
    offline = [
        CheckResult(name="a", status="not_simulated"),
        CheckResult(name="b", status="passed"),
    ]
    assert _status(request, offline) == "check_live"
    settled = request.model_copy(update={"live_checks": [CheckResult(name="a", status="passed")]})
    assert _status(settled, offline) == "passed"
    broken = request.model_copy(update={"live_checks": [CheckResult(name="b", status="failed")]})
    assert _status(broken, offline) == "failed"


def test_live_respondents_need_an_uploaded_survey(client: Any) -> None:
    project = client.post("/api/projects", json={"name": "Live"}).json()
    response = client.post(f"/api/projects/{project['id']}/decipher/live-respondents", json={})
    assert response.status_code == 400
