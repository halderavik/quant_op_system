"""Survey code the offline walker now models: word operators, no-answer boxes, link values."""

from app.engines.decipher import compile_decipher
from app.engines.decipher_exec import decipher_operators
from app.engines.plan_tests import plan_checks, run_plan_tests
from app.engines.request_check import Labels, Survey, walk
from app.schemas.programming_request import ScriptedAnswer
from app.schemas.questionnaire import (
    DerivedValue,
    DerivedVariable,
    Option,
    Question,
    Questionnaire,
)

SURVEY = """<survey name="t" alt="t" compat="153">
<samplesources default="0">
  <samplesource list="0"><title>Open</title></samplesource>
  <samplesource list="8"><title>Panel</title><var name="country"/></samplesource>
</samplesources>
<number label="S3" optional="0" size="3" verify="range(1,120)"><title>Age?</title>
  <noanswer label="r99">Prefer not to answer</noanswer></number>
<term label="T_S3" cond="S3.r99">No age</term>
<exec>flag = 1 if (S3.val or 0) gt 64 else 0
if flag ge 1:
    p.senior = 1</exec>
<radio label="hMKT" optional="1" where="execute,survey,report"><title>Market</title>
  <exec>hMKT.val = 1 if str(country or '').upper() == 'US' else 0</exec>
  <row label="r1" value="1">Other</row><row label="r2" value="2">US</row></radio>
<radio label="hSRC" optional="1" where="execute,survey,report"><title>Source</title>
  <exec>hSRC.val = 1 if list == '8' else 0</exec>
  <row label="r1" value="0">Open</row><row label="r2" value="8">Panel</row></radio>
<radio label="Q1" optional="0"><title>Q1</title>
  <row label="r1">A</row><row label="r2">B</row></radio>
</survey>"""
LABELS = Labels({"S3": "S3", "Q1": "Q1", "hMKT": "hMKT", "hSRC": "hSRC"}, {"S3": {"99": "r99"}}, {})


def _walk(answers: dict, **link: str):
    return walk(Survey(SURVEY), answers, LABELS, 1, set(), link=link or None)


def test_word_operators_are_python_operators_outside_strings() -> None:
    code = decipher_operators('if a gt 1 and b le 2:\n    x = "gt lt"\n    y.gt = 1\n')
    assert ">" in code and "<=" in code and '"gt lt"' in code and ".gt" in code
    run = _walk({"S3": ScriptedAnswer(question="S3", value="70")})
    assert run.completed and not run.unsimulated, run.unsimulated


def test_a_no_answer_box_counts_as_answered_and_drives_conditions() -> None:
    run = _walk({"S3": ScriptedAnswer(question="S3", codes=["99"])})
    assert run.terminated and not run.unsimulated, run.unsimulated
    run = _walk({"S3": ScriptedAnswer(question="S3", value="30")})
    assert run.completed and not run.terminated


def test_link_values_reach_the_survey_code() -> None:
    plain = _walk({"S3": ScriptedAnswer(question="S3", value="30")})
    assert plain.completed and not plain.unsimulated, plain.unsimulated
    assert plain.state["hMKT"].single == "r1" and plain.state["hSRC"].single == "r1"
    panel = _walk({"S3": ScriptedAnswer(question="S3", value="30")}, list="8", country="us")
    assert panel.state["hMKT"].single == "r2" and panel.state["hSRC"].single == "r2"


def test_link_variables_get_a_generated_check_per_value_and_pass() -> None:
    market = DerivedVariable(
        id="hMARKET",
        label="Market",
        definition="From the link.",
        link_variable="country",
        values=[
            DerivedValue(code=1, label="US", link_values=["US"]),
            DerivedValue(code=2, label="Germany", link_values=["DE", "AT"]),
        ],
    )
    document = Questionnaire(
        id="t",
        title="T",
        use_resources=False,
        questions=[
            Question(id="Q1", type="single_select", text="Q1?", options=[Option(code=1, label="A")])
        ],
        derived_variables=[market],
    )
    checks = [c for c in plan_checks(document) if c.name.startswith("hMARKET")]
    assert [c.link for c in checks] == [{"country": "US"}, {"country": "DE"}]
    program = compile_decipher(document)
    report = run_plan_tests(document, program, respondents=8)
    statuses = [c["status"] for c in report["checks"] if c["name"].startswith("hMARKET")]
    assert statuses == ["passed", "passed"], report["checks"]
    assert not report["coverage"]["unsimulated"], report["coverage"]["unsimulated"]


def test_first_answered_copies_the_chosen_rows_value() -> None:
    from app.schemas.questionnaire import Computation

    age = DerivedVariable(
        id="hAGE",
        label="Age",
        definition="Age from S1 or T1.",
        after="T1",
        compute=Computation(kind="first", sources=["S1", "T1"]),
    )
    bands = [Option(code=c, label=f"Band {c}") for c in (21, 35, 50)]
    document = Questionnaire(
        id="t",
        title="T",
        use_resources=False,
        questions=[
            Question(id="S1", type="single_select", text="Band?", options=bands),
            Question(id="T1", type="single_select", text="Band again?", options=bands),
        ],
        derived_variables=[age],
    )
    program = compile_decipher(document)
    survey = Survey(program.xml)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    answers = {
        "S1": ScriptedAnswer(question="S1", codes=["35"]),
        "T1": ScriptedAnswer(question="T1", codes=["21"]),
    }
    run = walk(survey, answers, labels, 1, set())
    assert not run.unsimulated, run.unsimulated
    assert run.state["hAGE"].value == 35
