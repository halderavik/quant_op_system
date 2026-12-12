"""Tests written from the plan: assignment eligibility, screen-outs, lookups, coverage."""

from fastapi.testclient import TestClient

from app.engines.decipher import compile_decipher
from app.engines.plan_tests import plan_checks, run_plan_tests
from app.main import create_app
from app.schemas.questionnaire import DerivedValue, LookupTable
from tests.conftest import create_project
from tests.test_decipher import _programmed
from tests.test_decipher_launch import _save_questionnaire, _settings
from tests.test_quota_patterns import _CATEGORY, _survey


def test_checks_come_from_assignments_screen_outs_and_lookups() -> None:
    document = _survey(_CATEGORY)
    questions = [
        *document.questions,
        document.questions[1].model_copy(update={"id": "QZIP", "text": "Your ZIP code?"}),
    ]
    region = LookupTable(
        id="hREGION",
        question="QZIP",
        values=[
            DerivedValue(code=1, label="Mainland"),
            DerivedValue(code=2, label="PR", terminate=True),
        ],
        table={"10001": "1", "00901": "2"},
    )
    document = document.model_copy(update={"questions": questions, "lookups": [region]})
    names = [check.name for check in plan_checks(document)]
    assert names == [
        "hCAT: only Coffee open, so Coffee is chosen",
        "hCAT: only Tea open, so Tea is chosen",
        "hCAT: only Juice open, so Juice is chosen",
        "QZIP = 00901 (hREGION PR): screened out",
    ]
    names = [check.name for check in plan_checks(_programmed())]
    assert names == ["S1 = 1 (No): screened out"]


def test_the_report_runs_the_checks_and_covers_every_assigned_value() -> None:
    document = _survey(_CATEGORY)
    report = run_plan_tests(document, compile_decipher(document), respondents=60)
    assert [item["status"] for item in report["checks"]] == ["passed"] * 3
    coverage = report["coverage"]
    assert coverage["completed"] == 60 and not coverage["failures"]
    assert set(coverage["assigned"]["hCAT"]) == {"Coffee", "Tea", "Juice"}
    assert coverage["never"] == {}
    assert "reset the survey's data" in report["reminder"]
    assert report["summary"].startswith("3 of 3 generated checks passed")


def test_a_value_no_one_can_get_is_reported() -> None:
    """A least-fill value whose condition no answer meets is a branch never taken."""
    from app.schemas.expression import Comparison

    stuck = _CATEGORY.model_copy(
        update={
            "values": [
                *_CATEGORY.values[:2],
                DerivedValue(code=3, label="Juice", when=Comparison(op="eq", ref="Q1", value=7)),
            ]
        }
    )
    report = run_plan_tests(_survey(stuck), compile_decipher(_survey(stuck)), respondents=40)
    assert report["coverage"]["never"] == {"hCAT": ["Juice"]}


def test_plan_tests_route(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = create_project(client)["id"]
        _save_questionnaire(client, project_id)
        response = client.post(f"/api/projects/{project_id}/decipher/plan-tests?respondents=30")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["tested"] == "compiled questionnaire"
        assert body["checks"][0] == {
            "name": "S1 = 1 (No): screened out",
            "status": "passed",
            "detail": "",
        }
        assert body["coverage"]["respondents"] == 30


def test_the_walker_reads_a_ranking_row_by_row() -> None:
    """A drop-down per row holds each row's rank; an unranked row's val is -1, as in Decipher."""
    from app.engines.request_check import Labels, Survey, walk
    from app.schemas.programming_request import Cell, ScriptedAnswer

    xml = """<survey name="s" compat="153">
  <select label="R" optional="1" uses="ranksort.7" minRanks="2">
    <title>Rank two</title>
    <row label="r1">A</row><row label="r2">B</row><row label="r3">C</row>
    <choice label="ch1">1</choice><choice label="ch2">2</choice>
    <validate>ranked = len([row for row in R.rows if row.any])
if ranked != 2:
    error("Please rank exactly 2 items")
if R.r3.val != 0:
    error("C must be ranked first")</validate>
  </select>
</survey>"""
    survey = Survey(xml)
    labels = Labels({"R": "R"}, {}, {})
    good = ScriptedAnswer(
        question="R", cells=[Cell(row="r3", value="ch1"), Cell(row="r1", value="ch2")]
    )
    assert walk(survey, {"R": good}, labels, 1, set()).completed
    bad = ScriptedAnswer(question="R", cells=[Cell(row="r3", value="ch1")])
    assert walk(survey, {"R": bad}, labels, 1, set()).errors == {"R": "Please rank exactly 2 items"}
    # The old check counted rows whose val is not None; live, unranked rows are -1, so it
    # rejected every respondent (checked on selfserve/563/261207). The walker agrees now.
    old = Survey(xml.replace("if row.any", "if row.val is not None"))
    assert walk(old, {"R": good}, labels, 1, set()).errors == {"R": "Please rank exactly 2 items"}


def test_the_walker_takes_the_device_it_is_given() -> None:
    from app.engines.request_check import Labels, Survey, walk
    from tests.test_quota_patterns import _DEVICE

    program = compile_decipher(_survey(_DEVICE))
    survey = Survey(program.xml)
    labels = Labels({q: q for q in survey.questions}, {}, {})
    picked = {
        device: walk(survey, {}, labels, 1, set(), device=device).state["hDEVICE"].single
        for device in ("desktop", "smartphone", "tablet")
    }
    assert picked == {"desktop": "r2", "smartphone": "r1", "tablet": "r3"}


def test_coding_unranked_rows_zero_does_not_prefill_the_ranking() -> None:
    """ "Code unranked as 0" on a ranking: no exec that would rank every row first."""
    from app.schemas.questionnaire import AutoFill, Option, ProgrammingSpec, Question

    ranking = Question(
        id="Q18",
        text="Rank your top two brands.",
        type="rank",
        options=[Option(code=code, label=label) for code, label in [(1, "A"), (2, "B"), (3, "C")]],
        programming=ProgrammingSpec(autofill=AutoFill(mode="zero_unselected", source="Q18")),
    )
    document = _survey(_CATEGORY).model_copy(update={"questions": [ranking]})
    program = compile_decipher(document)
    assert ".val = 0" not in program.xml
    # Unranked items get 0 in a hidden list after the ranking, which keeps its own data.
    from app.engines.request_check import Labels, Survey, walk
    from app.schemas.programming_request import Cell, ScriptedAnswer

    assert not any("code them 0" in line for line in program.warnings)
    survey = Survey(program.xml)
    assert survey.questions["Q18_RANK"].hidden
    labels = Labels({label: label for label in survey.questions}, {}, {})
    ranked = ScriptedAnswer(
        question="Q18", cells=[Cell(row="r1", value="ch1"), Cell(row="r3", value="ch2")]
    )
    run = walk(survey, {"Q18": ranked}, labels, 1, set())
    # (The fixture keeps a quota on a question this test removed; that is all it can't run.)
    assert run.completed and "Q18_RANK" not in run.unsimulated, run.errors
    assert run.state["Q18_RANK"].cells == {"r1": 1, "r2": 0, "r3": 2}


def test_both_documents_are_built_from_the_plan_and_the_tests() -> None:
    from app.engines.package_report import accuracy_report, client_summary_pdf

    document = _survey(_CATEGORY)
    program = compile_decipher(document)
    tests = run_plan_tests(document, program, respondents=30)
    pdf = client_summary_pdf(document, program, tests)
    assert pdf.startswith(b"%PDF")
    report = accuracy_report(document, program, tests)
    assert "| hCAT: only Coffee open, so Coffee is chosen | passed |" in report
    assert "## Decipher rules this survey relies on" in report
    assert "reset the survey's data" in report
    # Without tests, the summary says so rather than failing.
    assert client_summary_pdf(document, program, None).startswith(b"%PDF")


def test_outputs_route_stores_both_files(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project_id = create_project(client)["id"]
        _save_questionnaire(client, project_id)
        response = client.post(f"/api/projects/{project_id}/package/outputs")
        assert response.status_code == 200, response.text
        body = response.json()
        pdf = client.get(f"/api/files/{body['client_summary']}/download")
        assert pdf.content.startswith(b"%PDF")
        report = client.get(f"/api/files/{body['accuracy_report']}/download").text
        assert report.startswith("# Accuracy report:")
