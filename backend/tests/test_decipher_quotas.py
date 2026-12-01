"""Quotas: the plan, quota.xls, where the survey checks it, to-dos, the logic test, upload."""

import asyncio
import xml.etree.ElementTree as ET

import httpx
import pytest
from fastapi.testclient import TestClient

from app.engines.decipher import compile_decipher
from app.engines.decipher_quota import quota_workbook
from app.engines.logic_qa import run_logic_qa
from app.main import create_app
from app.schemas.expression import BoolExpr, Comparison
from app.schemas.questionnaire import (
    DerivedValue,
    DerivedVariable,
    Option,
    ProgrammingSpec,
    Question,
    Questionnaire,
    QuotaCell,
    QuotaMarker,
    QuotaPlan,
    QuotaTable,
)
from app.services import programmer_todos, quota_plan
from app.services.quota_plan import QuotaAnswer, finish_quotas, quota_notes
from tests.conftest import create_project
from tests.test_decipher_launch import _API_KEY, _BASE, _patch_transport, _settings


def _gender(code: int) -> Comparison:
    return Comparison(op="eq", ref="S1", value=code)


def _plan(**overrides) -> QuotaPlan:
    values = {
        "total": 400,
        "markers": [
            QuotaMarker(id="Male", when=_gender(1)),
            QuotaMarker(id="Female", when=_gender(2)),
            QuotaMarker(id="Young", label="18-34", when=Comparison(op="lte", ref="S2", value=34)),
            QuotaMarker(id="Older", label="35+", when=Comparison(op="gte", ref="S2", value=35)),
        ],
        "tables": [
            QuotaTable(
                id="Gender",
                cells=[
                    QuotaCell(markers=["Male"], percent=50),
                    QuotaCell(markers=["Female"], percent=50),
                ],
            ),
            QuotaTable(
                id="Age_Gender",
                title="Age x Gender",
                cells=[
                    QuotaCell(markers=[gender, age], limit=100)
                    for gender in ("Male", "Female")
                    for age in ("Young", "Older")
                ],
            ),
        ],
    }
    values.update(overrides)
    return QuotaPlan(**values)


def _document(quotas: QuotaPlan | None = None, **overrides) -> Questionnaire:
    values = {
        "id": "q",
        "title": "Quota study",
        "sample_notes": ["N=400 adults, 50/50 men and women, age nested within gender."],
        "questions": [
            Question(
                id="S1",
                type="single_select",
                text="Are you...",
                options=[
                    Option(code=1, label="Male"),
                    Option(code=2, label="Female"),
                    Option(code=3, label="Prefer not to say", terminate=True),
                ],
            ),
            Question(
                id="S2",
                type="numeric",
                text="How old are you?",
                programming=ProgrammingSpec(min_value=18, max_value=99),
            ),
            Question(
                id="Q1",
                type="single_select",
                text="Do you drink coffee?",
                options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
            ),
        ],
        "terminate_after": "S2",
        "quotas": quotas if quotas is not None else _plan(),
    }
    values.update(overrides)
    return Questionnaire(**values)


def _sheet(program, name: str) -> list[list]:
    return next(sheet.rows for sheet in program.quota_sheets if sheet.name == name)


def test_quotas_are_written_to_quota_xls_and_checked_after_the_screener() -> None:
    program = compile_decipher(_document())

    assert program.validation_status == "passed", program.warnings
    assert _sheet(program, "defines") == [
        ["qual", "plus", "Qualified"],
        ["Male", "S1.r1", None],
        ["Female", "S1.r2", None],
        ["Young", "S2.ival <= 34", "18-34"],
        ["Older", "S2.ival >= 35", "35+"],
    ]
    # Reason: both tables use screener answers, so one sheet is called at the screener's end,
    # with the overall count last; a nested parent is written once per group.
    assert _sheet(program, "Screener") == [
        ["# 400 = Gender"],
        ["Male", "50%"],
        ["Female", "50%"],
        [],
        ["# = Age x Gender", "#"],
        ["Male", "Young", 100],
        [None, "Older", 100],
        ["Female", "Young", 100],
        [None, "Older", 100],
        [],
        ["# = Total"],
        ["qual", 400],
    ]
    root = ET.fromstring(program.xml)
    order = [child.get("label") for child in root if child.get("label")]
    # Reason: after the screener's held screen-outs, so nobody screened out is counted.
    assert order == ["S1", "S2", "Term_S1_r3", "quota_Screener", "Q1"]
    assert root.find("quota").attrib == {"label": "quota_Screener", "sheet": "Screener"}
    assert program.quota_calls[0].tables == ["Gender", "Age_Gender", "Total"]


def test_a_quota_on_a_later_question_waits_for_that_answer() -> None:
    plan = QuotaPlan(
        markers=[
            QuotaMarker(id="Drinkers", when=Comparison(op="eq", ref="Q1", value=1)),
            QuotaMarker(id="Non_drinkers", when=Comparison(op="eq", ref="Q1", value=2)),
        ],
        tables=[
            QuotaTable(
                id="Coffee",
                cells=[
                    QuotaCell(markers=["Drinkers"], limit=200),
                    QuotaCell(markers=["Non_drinkers"]),
                ],
            )
        ],
    )
    program = compile_decipher(_document(plan))

    root = ET.fromstring(program.xml)
    order = [child.get("label") for child in root if child.get("label")]
    assert order.index("quota_Coffee") == order.index("Q1") + 1
    assert _sheet(program, "Coffee") == [["# = Coffee"], ["Drinkers", 200], ["Non_drinkers", "inf"]]


def test_a_quota_on_a_derived_variable_follows_that_variable() -> None:
    derived = DerivedVariable(
        id="HV_AGE",
        label="Age group",
        definition="Young or older",
        after="Q1",
        values=[
            DerivedValue(code=1, label="Young", when=Comparison(op="lte", ref="S2", value=34)),
            DerivedValue(code=2, label="Older", when=Comparison(op="gte", ref="S2", value=35)),
        ],
    )
    plan = QuotaPlan(
        markers=[
            QuotaMarker(id="Young", when=Comparison(op="eq", ref="HV_AGE", value=1)),
            QuotaMarker(id="Older", when=Comparison(op="eq", ref="HV_AGE", value=2)),
        ],
        tables=[
            QuotaTable(id="Age", cells=[QuotaCell(markers=["Young"]), QuotaCell(markers=["Older"])])
        ],
    )
    program = compile_decipher(_document(plan, derived_variables=[derived]))

    root = ET.fromstring(program.xml)
    order = [child.get("label") for child in root if child.get("label")]
    assert order.index("HV_AGE") < order.index("quota_Age")
    assert order.index("quota_Age") == order.index("HV_AGE") + 1


def test_an_unprogrammable_table_is_left_out_with_a_warning() -> None:
    plan = _plan(
        total=None,
        tables=[
            QuotaTable(
                id="Gender", cells=[QuotaCell(markers=["Male"]), QuotaCell(markers=["Nobody"])]
            ),
            QuotaTable(
                id="Share",
                cells=[
                    QuotaCell(markers=["Young"], percent=60),
                    QuotaCell(markers=["Older"], percent=40),
                ],
            ),
            QuotaTable(
                id="Age", cells=[QuotaCell(markers=["Young"]), QuotaCell(markers=["Older"])]
            ),
        ],
    )
    program = compile_decipher(_document(plan))

    assert program.validation_status == "passed_with_warnings"
    assert "Quota Gender is not programmed: marker Nobody is not defined." in program.warnings
    assert (
        "Quota Share is not programmed: its limits are percentages, but there is no total to "
        "take them of." in program.warnings
    )
    assert [call.tables for call in program.quota_calls] == [["Age"]]


def test_answers_no_cell_covers_are_warned_about() -> None:
    document = _document()
    document.questions[0].options[2].terminate = False
    program = compile_decipher(document)

    assert (
        "Quota Gender: respondents who answer Prefer not to say (3) at S1 fit no cell and "
        "would be screened out." in program.warnings
    )


def test_limits_that_do_not_add_up_are_warned_about() -> None:
    plan = _plan(
        tables=[
            QuotaTable(
                id="Gender",
                cells=[
                    QuotaCell(markers=["Male"], limit=150),
                    QuotaCell(markers=["Female"], limit=150),
                ],
            )
        ]
    )
    program = compile_decipher(_document(plan))

    assert (
        "Quota Gender: the cells allow 300 completes, fewer than the 400 wanted overall."
        in program.warnings
    )


def test_a_total_alone_caps_completes_at_the_screener() -> None:
    program = compile_decipher(_document(QuotaPlan(total=250)))

    assert _sheet(program, "Total") == [["# = Total"], ["qual", 250]]
    assert program.quota_calls[0].after == "S2"


def test_no_quotas_means_no_quota_file() -> None:
    program = compile_decipher(_document(QuotaPlan()))

    assert program.quota_sheets == []
    assert "<quota" not in program.xml


def test_quota_xls_is_an_excel_97_workbook() -> None:
    data = quota_workbook(compile_decipher(_document()).quota_sheets)

    # Reason: Decipher reads quota.xls as an OLE2 compound document (Excel 97).
    assert data[:8] == bytes.fromhex("d0cf11e0a1b11ae1")
    assert "defines".encode("utf-16-le") in data or b"defines" in data


def test_quota_notes_are_found_in_the_sample_and_question_notes() -> None:
    document = _document(sample_notes=["Adults in the US.", "Quotas: 50/50 gender."])
    document.questions[1].programmer_notes = ["Track age (natural fallout)."]
    document.questions[2].programmer_notes = ["N=100 coffee drinkers minimum."]

    notes = quota_notes(document)

    assert notes == [
        "(sample) Adults in the US.",
        "(sample) Quotas: 50/50 gender.",
        "Q1: N=100 coffee drinkers minimum.",
    ]
    assert quota_notes(_document(sample_notes=["Adults in the US."])) == []


def _answers(monkeypatch, answers: list[QuotaAnswer]) -> list[str]:
    prompts: list[str] = []

    async def fake_run(settings, prompt, session_id):
        prompts.append(prompt)
        return answers.pop(0)

    monkeypatch.setattr(quota_plan, "_run", fake_run)
    return prompts


def _finish(document: Questionnaire, answer: QuotaAnswer | None) -> Questionnaire:
    return asyncio.run(finish_quotas(None, document, answer, "s", asyncio.Semaphore(2)))


def test_a_plan_with_an_unknown_code_is_corrected_once(monkeypatch) -> None:
    bad = QuotaAnswer(
        total=400,
        markers=[
            QuotaMarker(id="Male", when=_gender(7)),
            QuotaMarker(id="Female", when=_gender(2)),
        ],
        tables=[
            QuotaTable(
                id="Gender", cells=[QuotaCell(markers=["Male"]), QuotaCell(markers=["Female"])]
            )
        ],
    )
    good = bad.model_copy(
        update={"markers": [QuotaMarker(id="Male", when=_gender(1)), bad.markers[1]]}
    )
    prompts = _answers(monkeypatch, [good])

    document = _finish(_document(quotas=QuotaPlan()), bad)

    assert len(prompts) == 1 and "It had these problems" in prompts[0]
    assert document.quotas is not None
    assert document.quotas.markers[0].when == _gender(1)
    assert document.quotas.unresolved == []


def test_a_table_that_still_fails_becomes_a_to_do(monkeypatch) -> None:
    bad = QuotaAnswer(
        markers=[QuotaMarker(id="Region", when=Comparison(op="eq", ref="REGION", value=1))],
        tables=[
            QuotaTable(
                id="Region", note="Region: natural fallout", cells=[QuotaCell(markers=["Region"])]
            )
        ],
    )
    _answers(monkeypatch, [bad])

    document = _finish(_document(quotas=QuotaPlan()), bad)

    assert document.quotas.tables == [] and document.quotas.markers == []
    assert document.quotas.unresolved[0].startswith(
        "Quota Region is not programmed (Region: natural fallout):"
    )
    assert "REGION" in document.quotas.unresolved[0]


def test_nothing_about_quotas_clears_the_plan() -> None:
    assert _finish(_document(), None).quotas is None


def test_quota_to_dos_are_listed_and_written_into_the_xml() -> None:
    plan = _plan(unresolved=["Assign concepts by least fill."])
    document = _document(plan)

    rows = [row for row in programmer_todos.todo_rows(document) if row["owner_kind"] == "quota"]
    program = compile_decipher(document)

    assert rows[0]["owner"] == "QUOTAS" and rows[0]["text"] == "Assign concepts by least fill."
    assert rows[0]["fixable"] is False
    assert "PROGRAMMER TODO: quota: Assign concepts by least fill." in program.xml
    assert "Quota to-do: Assign concepts by least fill." in program.warnings


def test_the_logic_test_counts_completes_that_fit_no_cell() -> None:
    document = _document()
    document.questions[0].options[2].terminate = False
    program = compile_decipher(document)

    result = run_logic_qa(document, program.xml, [item.model_dump() for item in program.items], 200)

    gaps = [issue for issue in result["issues"] if issue["kind"] == "quota_gap"]
    assert {gap["question_id"] for gap in gaps} == {"Gender", "Age_Gender"}
    assert all(example["S1"] == "3" for gap in gaps for example in gap["examples"])
    assert result["agreement"] == 100.0


def test_saving_without_the_quota_plan_keeps_it(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project = create_project(client)
        saved = client.post(
            f"/api/projects/{project['id']}/questionnaires",
            json=_document().model_dump(mode="json"),
        )
        assert saved.status_code == 200, saved.text
        edited = _document().model_dump(mode="json")
        edited.pop("quotas")
        edited["title"] = "Quota study, edited"
        again = client.post(f"/api/projects/{project['id']}/questionnaires", json=edited)
        assert again.status_code == 200, again.text
        artifacts = client.get(f"/api/projects/{project['id']}/artifacts").json()
        latest = next(a for a in artifacts if a["type"] == "questionnaire")["latest"]["content"]
    assert latest["title"] == "Quota study, edited"
    assert latest["quotas"]["total"] == 400


def test_quota_xls_is_uploaded_before_survey_xml(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.method == "POST":
            return httpx.Response(200, json={"path": "selfserve/9/100"})
        if request.url.path.endswith("quota.xls"):
            assert b"application/vnd.ms-excel" in request.content
            assert bytes.fromhex("d0cf11e0a1b11ae1") in request.content
        return httpx.Response(200, json={})

    _patch_transport(monkeypatch, handler)
    settings = _settings(tmp_path, decipher_api_key=_API_KEY, decipher_api_base=_BASE)
    with TestClient(create_app(settings)) as client:
        project = create_project(client)
        saved = client.post(
            f"/api/projects/{project['id']}/questionnaires",
            json=_document().model_dump(mode="json"),
        )
        assert saved.status_code == 200, saved.text
        prepared = client.post(f"/api/projects/{project['id']}/questionnaires/decipher")
        assert prepared.status_code == 200, prepared.text
        assert "Quotas are programmed in quota.xls (3 tables" in prepared.json()["summary"]
        uploaded = client.post(f"/api/projects/{project['id']}/decipher/upload")
        assert uploaded.status_code == 200, uploaded.text
        artifacts = client.get(f"/api/projects/{project['id']}/artifacts").json()
        survey = next(a for a in artifacts if a["type"] == "decipher_survey")["latest"]["content"]
    assert calls == [
        "POST /api/v1/rh/companies/self/surveys",
        "PUT /api/v1/surveys/selfserve/9/100/files/quota.xls",
        "PUT /api/v1/surveys/selfserve/9/100/files/survey.xml",
    ]
    assert survey["quota_file_id"] and survey["launch"] == "uploaded"


def test_a_rejected_quota_file_is_named(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"path": "selfserve/9/100"})
        return httpx.Response(400, json={"errors": ["Bad marker condition"]})

    _patch_transport(monkeypatch, handler)
    settings = _settings(tmp_path, decipher_api_key=_API_KEY, decipher_api_base=_BASE)
    with TestClient(create_app(settings)) as client:
        project = create_project(client)
        client.post(
            f"/api/projects/{project['id']}/questionnaires",
            json=_document().model_dump(mode="json"),
        )
        client.post(f"/api/projects/{project['id']}/questionnaires/decipher")
        uploaded = client.post(f"/api/projects/{project['id']}/decipher/upload")
    assert "Decipher rejected quota.xls." in uploaded.json()["summary"]


def test_an_and_condition_becomes_one_decipher_condition() -> None:
    plan = QuotaPlan(
        markers=[
            QuotaMarker(
                id="Young_men",
                when=BoolExpr(
                    op="and", args=[_gender(1), Comparison(op="lte", ref="S2", value=34)]
                ),
            ),
            QuotaMarker(id="Rest"),
        ],
        tables=[
            QuotaTable(
                id="Focus",
                cells=[QuotaCell(markers=["Young_men"], limit=50), QuotaCell(markers=["Rest"])],
            )
        ],
    )
    program = compile_decipher(_document(plan))

    assert _sheet(program, "defines") == [
        ["Young_men", "(S1.r1 and S2.ival <= 34)", None],
        ["Rest", "plus", None],
    ]
