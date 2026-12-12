"""Programming requests: custom code written into the survey, and checks run against the build."""

import random

from app.engines.decipher import compile_decipher
from app.engines.decipher_custom import code_problems
from app.engines.decipher_exec import Interpreter, Persistent, lint
from app.engines.request_check import labels_for, run_checks
from app.schemas.programming_request import (
    Attribute,
    Cell,
    CustomCode,
    Expectation,
    ProgrammingRequest,
    RequestCheck,
    ScriptedAnswer,
)
from app.schemas.questionnaire import (
    Option,
    ProgrammingSpec,
    Question,
    Questionnaire,
    RowCondition,
)

BRANDS = [
    Option(code=code, label=label)
    for code, label in [
        (1, "Alpha"),
        (2, "Beta"),
        (3, "Gamma"),
        (4, "Delta"),
        (5, "Epsilon"),
        (98, "Other"),
    ]
]


def _document(requests: list[ProgrammingRequest] | None = None) -> Questionnaire:
    return Questionnaire(
        id="r",
        title="Request Study",
        questions=[
            Question(
                id="S1",
                type="numeric",
                text="How old are you?",
                programming=ProgrammingSpec(min_value=1, max_value=99),
            ),
            Question(
                id="Q12", type="multi_select", text="Which brands have you bought?", options=BRANDS
            ),
            Question(
                id="Q13",
                type="single_select",
                text="Which of these is your favourite?",
                options=BRANDS,
                randomize_options=True,
                programming=ProgrammingSpec(row_condition=RowCondition(source="Q12")),
            ),
            Question(id="Q14", type="text", text="Why do you like it?"),
        ],
        requests=requests or [],
    )


def _request(custom: list[CustomCode], checks: list[RequestCheck]) -> ProgrammingRequest:
    return ProgrammingRequest(
        id="R1",
        text="special case",
        questions=["Q12"],
        custom=custom,
        checks=checks,
        status="passed",
    )


def _run(document: Questionnaire) -> list:
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
    custom = {item.code.strip() for request in document.requests for item in request.custom}
    checks = [check for request in document.requests for check in request.checks]
    return run_checks(program.xml, checks, labels_for(document, program), custom)


ADULT = ScriptedAnswer(question="S1", value="30")
LIMIT = CustomCode(
    kind="validate",
    target="Q12",
    code=(
        "chosen = len([row for row in Q12.rows if row])\n"
        "if chosen > 3 and not Q12.r98:\n"
        '    error("Please pick up to 3 brands")\n'
    ),
)
LIMIT_CHECKS = [
    RequestCheck(
        name="Four brands without Other",
        answers=[ADULT, ScriptedAnswer(question="Q12", codes=["1", "2", "3", "4"])],
        expect=[Expectation(kind="error", question="Q12", value="up to 3")],
    ),
    RequestCheck(
        name="Four brands with Other",
        answers=[ADULT, ScriptedAnswer(question="Q12", codes=["1", "2", "3", "98"])],
        expect=[
            Expectation(kind="no_error", question="Q12"),
            Expectation(kind="asked", question="Q13"),
            Expectation(kind="rows_shown", question="Q13", codes=["1", "2", "3", "98"]),
            Expectation(kind="rows_hidden", question="Q13", codes=["4", "5"]),
        ],
    ),
]


def test_custom_validate_is_written_and_passes_its_checks() -> None:
    document = _document([_request([LIMIT], LIMIT_CHECKS)])
    program = compile_decipher(document)
    assert "CUSTOM (R1)" in program.xml and "Please pick up to 3 brands" in program.xml
    results = _run(document)
    assert [result.status for result in results] == ["passed", "passed"], results


def test_checks_fail_without_the_custom_code() -> None:
    results = _run(_document([_request([], LIMIT_CHECKS)]))
    assert results[0].status == "failed" and "No error was shown at Q12" in results[0].detail
    assert results[1].status == "passed", results[1]


def test_builtin_checks_count_as_errors() -> None:
    check = RequestCheck(
        name="Age out of range",
        answers=[ScriptedAnswer(question="S1", value="120")],
        expect=[Expectation(kind="error", question="S1")],
    )
    assert _run(_document([_request([], [check])]))[0].status == "passed"


def test_order_rules_hold_for_every_shuffle() -> None:
    together = CustomCode(
        kind="exec",
        target="Q13",
        code=(
            "order = [row.index for row in Q13.rows.order]\n"
            "order.remove(Q13.r2.index)\n"
            "order.insert(order.index(Q13.r1.index) + 1, Q13.r2.index)\n"
            "Q13.rows.order = order\n"
        ),
    )
    check = RequestCheck(
        name="Beta always follows Alpha",
        answers=[ADULT, ScriptedAnswer(question="Q12", codes=["1", "2", "3", "4", "5"])],
        expect=[Expectation(kind="order_together", question="Q13", codes=["1", "2"])],
    )
    assert _run(_document([_request([], [check])]))[0].status == "failed"
    result = _run(_document([_request([together], [check])]))[0]
    assert result.status == "passed", result


def test_piped_text_is_checked() -> None:
    pipe = CustomCode(
        kind="exec",
        target="Q14",
        position="before",
        code="p.fav = Q13.selected.text if Q13.selected else 'it'\n",
    )
    check = RequestCheck(
        name="Favourite is piped",
        answers=[
            ADULT,
            ScriptedAnswer(question="Q12", codes=["1", "2"]),
            ScriptedAnswer(question="Q13", codes=["2"]),
        ],
        expect=[Expectation(kind="text", question="Q14", value="Beta")],
    )
    document = _document([_request([pipe], [check])])
    document.questions[3].text = "Why do you like ${p.fav}?"
    result = _run(document)[0]
    assert result.status == "passed", result


def test_unknown_names_keep_code_out_of_the_survey() -> None:
    odd = CustomCode(kind="exec", target="Q13", code="Q13.r1.disabled = gvx.flag\n")
    program = compile_decipher(_document([_request([odd], [])]))
    assert "left out" in " ".join(program.warnings)
    assert "gvx" not in program.xml


def test_code_outside_the_simulated_part_is_reported_not_guessed() -> None:
    odd = CustomCode(kind="exec", target="Q13", code="Q13.r1.disabled = Q12.r1.weird\n")
    check = RequestCheck(
        name="Row hidden",
        answers=[ADULT, ScriptedAnswer(question="Q12", codes=["1", "2"])],
        expect=[Expectation(kind="rows_hidden", question="Q13", codes=["1"])],
    )
    result = _run(_document([_request([odd], [check])]))[0]
    assert result.status == "not_simulated", result


def test_survey_helpers_may_be_called_not_redefined() -> None:
    helpers = {"group_rows"}
    assert not lint("group_rows(Q1, ['r1', 'r2'])", {"Q1"}, helpers)
    problems = lint("def group_rows(q, labels):\n    pass", {"Q1"}, helpers)
    assert any("already defined" in problem for problem in problems)
    assert any("already defined" in problem for problem in lint("Q1 = 3", {"Q1"}))


def test_slice_assignment_is_simulated() -> None:
    interpreter = Interpreter(lambda name: None, rng=random.Random(1), persistent=Persistent())
    interpreter.run("order = [1, 2, 3, 4]\norder[1:1] = [9, 8]\norder[0:2] = [7]", keep=True)
    assert interpreter.expression("order") == [7, 8, 2, 3, 4]


def test_lint_refuses_unsafe_code() -> None:
    known = {"Q1"}
    assert lint("import os\nos.system('x')", known)
    assert lint("open('/etc/passwd')", known)
    assert lint("x = Q1.__class__", known)
    assert lint("x = f'{Q1.val}'", known)
    assert lint("eval('1')", known)
    assert not lint("if Q1.val > 2:\n    error('Too many')", known)
    assert "Q9 is not a question or variable in this survey." in lint("x = Q9.val", known)


def test_style_and_attribute_rules() -> None:
    css = CustomCode(kind="style", code="body { background: url(https://evil.example/x.png) }")
    assert code_problems(css, set(), {"Q1"})
    good = CustomCode(kind="style", code=".survey-header { background: #0055A4; }")
    assert not code_problems(good, set(), {"Q1"})
    locked = CustomCode(kind="attrs", target="Q1", attrs=[Attribute(name="label", value="X")])
    assert code_problems(locked, set(), {"Q1"})
    cards = CustomCode(
        kind="attrs", target="Q1", attrs=[Attribute(name="ss:listDisplay", value="cards")]
    )
    assert not code_problems(cards, set(), {"Q1"})
    script = CustomCode(kind="script", target="Q1", code="fetch('https://x.example')")
    assert code_problems(script, set(), {"Q1"})


def test_look_and_feel_code_lands_in_the_xml() -> None:
    style = CustomCode(kind="style", code=".survey-buttons .btn { background: #0055A4; }")
    attrs = CustomCode(
        kind="attrs",
        target="Q13",
        attrs=[Attribute(name="ss:questionClassNames", value="cards")],
    )
    program = compile_decipher(_document([_request([style, attrs], [])]))
    assert program.validation_status != "failed", program.issues
    assert 'name="respview.client.css"' in program.xml and "#0055A4" in program.xml
    assert 'ss:questionClassNames="cards"' in program.xml


def test_grid_cells_answer_by_code() -> None:
    grid = Question(
        id="G1",
        type="grid",
        text="Rate each",
        matrix_items=["Taste", "Price"],
        options=[Option(code=1, label="Bad"), Option(code=2, label="Good")],
    )
    document = _document()
    document.questions.append(grid)
    differ = CustomCode(
        kind="validate",
        target="G1",
        code="if G1.r1.val == G1.r2.val:\n    error('Pick different ratings')\n",
    )
    check = RequestCheck(
        name="Same rating",
        answers=[
            ScriptedAnswer(
                question="G1", cells=[Cell(row="1", value="2"), Cell(row="2", value="2")]
            )
        ],
        expect=[Expectation(kind="error", question="G1", value="different")],
    )
    document.requests = [_request([differ], [check])]
    result = _run(document)[0]
    assert result.status == "passed", result


# The service and API, with the model calls faked.


def _project(client) -> str:
    from tests.conftest import create_project

    project = create_project(client)
    saved = client.post(
        f"/api/projects/{project['id']}/questionnaires",
        json=_document().model_dump(mode="json"),
    )
    assert saved.status_code == 200, saved.text
    built = client.post(f"/api/projects/{project['id']}/questionnaires/decipher")
    assert built.status_code == 200, built.text
    return project["id"]


def _fake_models(monkeypatch, client, builds: list) -> list[str]:
    from app.services import programming_requests, programming_spec
    from app.services.programming_requests import BuildPlan, CheckPlan
    from app.services.programming_spec import PlanBatch

    calls: list[str] = []

    async def fake_ask(settings, name, instructions, prompt, output_type, role, session_id):
        calls.append(name)
        if output_type is CheckPlan:
            return CheckPlan(questions=["Q12"], checks=LIMIT_CHECKS, summary="Limit Q12 to 3.")
        assert "WHAT FAILED" in prompt if len(calls) > 2 else True
        return builds.pop(0) if builds else BuildPlan()

    async def fake_plan_batch(settings, document, group, problems, session_id, limit, lessons):
        calls.append("planner")
        return PlanBatch()

    monkeypatch.setattr(programming_requests, "_ask", fake_ask)
    monkeypatch.setattr(programming_spec, "_plan_batch", fake_plan_batch)
    monkeypatch.setattr(type(client.app.state.settings), "llm_configured", property(lambda _: True))
    return calls


def test_a_request_is_built_tested_and_kept(client, monkeypatch) -> None:
    from app.services.programming_requests import BuildPlan

    project_id = _project(client)
    calls = _fake_models(monkeypatch, client, [BuildPlan(custom=[LIMIT], summary="Validate Q12.")])
    response = client.post(
        f"/api/projects/{project_id}/decipher/requests",
        json={"text": "No more than 3 brands at Q12 unless they pick Other."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["request"]["status"] == "passed", body["request"]
    assert [result["status"] for result in body["request"]["results"]] == ["passed", "passed"]
    assert calls == ["Decipher request tester", "planner", "Decipher custom programmer"]
    xml = _latest_xml(client, project_id)
    assert "Please pick up to 3 brands" in xml
    listed = client.get(f"/api/projects/{project_id}/decipher/requests").json()
    assert listed["counts"] == {"passed": 1}
    # A later save that leaves the requests out keeps them, and the rebuild keeps the code.
    again = client.post(f"/api/projects/{project_id}/questionnaires/decipher")
    assert again.status_code == 200
    assert "Please pick up to 3 brands" in _latest_xml(client, project_id)

    removed = client.delete(
        f"/api/projects/{project_id}/decipher/requests/{body['request']['id']}"
    ).json()
    assert removed["requests"] == []
    assert "Please pick up to 3 brands" not in _latest_xml(client, project_id)


def test_failing_code_is_retried_then_left_out(client, monkeypatch) -> None:
    from app.services.programming_requests import BuildPlan

    project_id = _project(client)
    wrong = CustomCode(kind="validate", target="Q12", code="if Q12.count > 5:\n    error('x')\n")
    unsafe = CustomCode(kind="exec", target="Q12", code="import os\n")
    calls = _fake_models(
        monkeypatch,
        client,
        [BuildPlan(custom=[unsafe]), BuildPlan(custom=[wrong]), BuildPlan(custom=[wrong])],
    )
    body = client.post(
        f"/api/projects/{project_id}/decipher/requests",
        json={"text": "No more than 3 brands at Q12 unless they pick Other."},
    ).json()
    assert body["request"]["status"] == "failed"
    assert body["request"]["custom"] == []
    assert calls.count("Decipher custom programmer") == 3
    assert "import os" not in _latest_xml(client, project_id)
    assert "error('x')" not in _latest_xml(client, project_id)


def test_a_request_can_wait_for_input(client, monkeypatch) -> None:
    from app.services import programming_requests
    from app.services.programming_requests import CheckPlan

    project_id = _project(client)
    _fake_models(monkeypatch, client, [])

    async def needs(settings, name, instructions, prompt, output_type, role, session_id):
        return CheckPlan(needs=["The attribute spreadsheet."])

    monkeypatch.setattr(programming_requests, "_ask", needs)
    body = client.post(
        f"/api/projects/{project_id}/decipher/requests",
        json={"text": "Show the SEM attributes from the spreadsheet."},
    ).json()
    assert body["request"]["status"] == "needs_input"
    assert "spreadsheet" in body["summary"]


def test_requests_need_a_model(client) -> None:
    project_id = _project(client)
    response = client.post(
        f"/api/projects/{project_id}/decipher/requests", json={"text": "Anything"}
    )
    assert response.status_code == 400


def _latest_xml(client, project_id: str) -> str:
    artifacts = client.get(f"/api/projects/{project_id}/artifacts").json()
    survey = next(a for a in artifacts if a["type"] == "decipher_survey")
    return survey["latest"]["content"]["xml"]


def test_style_values_are_compared_like_a_browser_reports_them() -> None:
    from app.services.live_style_check import expected_matches, page_url

    assert expected_matches("background-color", "#0055A4", "rgb(0, 85, 164)")
    assert expected_matches("color", "#fff", "rgb(255, 255, 255)")
    assert not expected_matches("color", "#000000", "rgb(255, 255, 255)")
    assert expected_matches("font-family", "Arial", '"Arial", sans-serif')
    assert page_url("https://x.example/survey/selfserve/1/2", "Q5").endswith("?start-at=Q5")


def test_chat_special_cases_are_told_apart() -> None:
    from app.agents.questionnaire_route import is_programming_request

    assert is_programming_request("On Q12 show an error if they pick more than 3 brands")
    assert is_programming_request("Make the survey buttons dark blue and use Arial")
    assert is_programming_request("Always show Beta right after Alpha at Q13 in the survey")
    assert not is_programming_request("Change Q5 text to How likely are you to return?")
    assert not is_programming_request("upload it")
    assert not is_programming_request("Program the survey in Decipher")
    assert not is_programming_request("What did people say about price?")


def test_random_choice_takes_a_questions_rows() -> None:
    """random.choice(Q.rows) once crashed the simulator ('PartList' object is not iterable)."""
    from app.engines.request_check import Labels, Survey, walk

    xml = """<survey name="t">
  <radio label="hPICK" optional="1" where="execute,survey,report">
    <title>Pick</title>
    <row label="r1">A</row><row label="r2">B</row>
  </radio>
  <exec>hPICK.val = random.choice(hPICK.rows).index</exec>
  <suspend/>
</survey>"""
    run = walk(Survey(xml), {}, Labels({}, {}, {}), 1, set())
    assert run.completed and not run.unsimulated and not run.failures
    assert run.state["hPICK"].single in {"r1", "r2"}
