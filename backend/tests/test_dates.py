"""Date questions: real dates, ranges relative to today, month/year answers, date conditions."""

import datetime

import pytest

from app.engines import decipher_exec
from app.engines.decipher import compile_decipher
from app.engines.decipher_dates import FORMATS, parse_bound, show_bound
from app.engines.request_check import Survey, labels_for, walk
from app.schemas.expression import Comparison
from app.schemas.programming_request import ScriptedAnswer
from app.schemas.questionnaire import Option, ProgrammingSpec, Question, Questionnaire


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decipher_exec._Datetime, "today", datetime.date(2026, 12, 12))


def _doc() -> Questionnaire:
    bought = Question(
        id="D1",
        type="date",
        text="When did you last buy it?",
        programming=ProgrammingSpec(date_min="-12m", date_max="today"),
    )
    born = Question(
        id="D2",
        type="date",
        text="Month and year you moved in?",
        programming=ProgrammingSpec(date_format="MM/YYYY", date_max="today"),
    )
    visit = Question(
        id="D3",
        type="date",
        text="Date of visit?",
        programming=ProgrammingSpec(date_format="DD/MM/YYYY", date_min="2026-01-01"),
    )
    recent = Question(
        id="Q5",
        type="single_select",
        text="Was it recent enough to remember?",
        options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
        display_if=Comparison(ref="D1", op="gte", value="-3m"),
    )
    return Questionnaire(
        id="d", title="D", use_resources=False, questions=[bought, born, visit, recent]
    )


def _run(d1: str, d2: str = "05/2020", d3: str = "15/03/2026"):
    document = _doc()
    program = compile_decipher(document)
    survey = Survey(program.xml)
    answers = {
        "D1": ScriptedAnswer(question="D1", value=d1),
        "D2": ScriptedAnswer(question="D2", value=d2),
        "D3": ScriptedAnswer(question="D3", value=d3),
    }
    return walk(survey, answers, labels_for(document, program), 1, set())


def test_real_dates_pass_and_impossible_dates_are_stopped() -> None:
    run = _run("2026-11-30")
    assert not run.errors and not run.unsimulated, (run.errors, run.unsimulated)
    assert _run("2026-02-31").errors == {"D1": "Please enter a real date as YYYY-MM-DD"}
    assert _run("2026-2-3").errors == {"D1": "Please enter a real date as YYYY-MM-DD"}
    assert not _run("2026-11-30", d3="29/02/2028").errors  # a leap day
    assert _run("2026-11-30", d3="29/02/2026").errors == {
        "D3": "Please enter a real date as DD/MM/YYYY"
    }


def test_ranges_relative_to_today_and_fixed() -> None:
    assert _run("2025-12-11").errors == {"D1": "Please enter a date no earlier than 1 year ago"}
    assert not _run("2025-12-12").errors
    assert _run("2026-12-13").errors == {"D1": "Please enter a date no later than today"}
    assert _run("2026-11-30", d3="31/12/2025").errors == {
        "D3": "Please enter a date no earlier than 01/01/2026"
    }


def test_month_and_year_answers_compare_by_month() -> None:
    assert not _run("2026-11-30", d2="12/2026").errors
    assert _run("2026-11-30", d2="01/2027").errors == {
        "D2": "Please enter a date no later than today"
    }
    assert _run("2026-11-30", d2="13/2020").errors == {"D2": "Please enter a real date as MM/YYYY"}


def test_a_condition_on_a_date_reads_it_as_a_date() -> None:
    assert "Q5" in _run("2026-10-01").asked
    assert "Q5" not in _run("2026-08-01").asked


def test_bounds_read_and_shown() -> None:
    assert parse_bound("-12m") == ("months", -12)
    assert parse_bound("-2y") == ("months", -24)
    assert parse_bound("2026-02-30") is None
    assert parse_bound("last spring") is None
    assert show_bound(("months", -3), FORMATS["MM/YYYY"]) == "3 months ago"
    program = compile_decipher(
        Questionnaire(
            id="d",
            title="D",
            use_resources=False,
            questions=[
                Question(
                    id="D9",
                    type="date",
                    text="When?",
                    programming=ProgrammingSpec(date_min="last spring"),
                )
            ],
        )
    )
    assert any("not a date" in warning for warning in program.warnings)


def test_the_walker_sees_typed_text_escaped_as_decipher_does() -> None:
    """Decipher hands survey code "05&#47;2020" for a typed "05/2020" (checked live)."""
    document = _doc()
    program = compile_decipher(document)
    unfixed = Survey(program.xml.replace('.replace("&amp;#47;", "/")', ""))
    answers = {
        "D1": ScriptedAnswer(question="D1", value="2026-11-30"),
        "D2": ScriptedAnswer(question="D2", value="05/2020"),
    }
    run = walk(unfixed, answers, labels_for(document, program), 1, set())
    assert run.errors == {"D2": "Please enter a real date as MM/YYYY"}


def test_the_logic_test_reads_date_conditions_as_dates() -> None:
    from app.engines.logic_qa import holds

    document = _doc()
    questions = {question.id: question for question in document.questions}
    condition = questions["Q5"].display_if
    today = datetime.date.today()
    recent = (today - datetime.timedelta(days=20)).isoformat()
    old = (today - datetime.timedelta(days=200)).isoformat()
    assert holds(condition, {"D1": recent}, questions)
    assert not holds(condition, {"D1": old}, questions)
    assert not holds(condition, {"D1": "not a date"}, questions)
