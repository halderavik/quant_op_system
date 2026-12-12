"""Questionnaire layouts and reference files seen in hand-programmed benchmark surveys."""

from app.engines.decipher import compile_decipher
from app.engines.decipher_compare import _parse, compare_surveys
from app.engines.docx_questionnaire import _label_numbered_questions, question_ids
from app.engines.logic_qa import derived_value
from app.schemas.questionnaire import (
    Computation,
    DerivedVariable,
    Option,
    Question,
    Questionnaire,
)


def test_q_name_rows_and_one_cell_ids_are_question_ids() -> None:
    """ "| Q Name | SURVLANG_CA |" and an id alone in a one-cell row ("| qAGE |") are found."""
    text = "\n".join(
        [
            "[TABLE]",
            "| SURVEY LANGUAGE |",
            "| Q Name | SURVLANG_CA |",
            "| In which language would you prefer to complete this survey? |",
            "[/TABLE]",
            "[TABLE]",
            "| qAGE |",
            "| What is your age? |",
            "| GENDER |",
            "[/TABLE]",
        ]
    )
    assert question_ids(text) == ["SURVLANG_CA", "qAGE"]


def test_numbered_questions_follow_the_count_and_restart_under_a_heading() -> None:
    """Plain 1, 2, 3 questions get Q ids, also without a question mark; a restart takes the heading's letter."""
    lines = [
        "1. Please enter your zip code",
        "2. How old are you?",
        "18-24",
        "3. What is your gender?",
        "4. What is your marital status?",
        "5. Which best describes where you live?",
        "Classification",
        "1. What level of education did you complete?",
        "High school",
        "2. Do you own or rent your current home?",
    ]
    out = _label_numbered_questions(lines)
    assert question_ids("\n".join(out)) == ["Q1", "Q2", "Q3", "Q4", "Q5", "C1", "C2"]
    assert out[0] == "Q1. Please enter your zip code"


def test_option_lists_numbered_from_one_are_not_questions() -> None:
    """Answer codes that restart at 1 with no heading in between are left alone."""
    lines = [f"{n}. Question number {n} with enough words?" for n in range(1, 6)]
    lines[2:2] = ["1. Yes", "2. No"]
    out = _label_numbered_questions(lines)
    assert "1. Yes" in out and "2. No" in out


def test_reference_fragment_without_survey_root_is_read() -> None:
    """A survey body copied out of Decipher, with digit prefixes and shared lists, compares."""
    reference = """<suspend/>
<define label="brands"><row label="r1">A</row><row label="r2">B</row></define>
<checkbox label="Q1" atm1d:viewMode="tiled"><title>Which?</title>
  <insert source="brands" strip="value"/><row label="r99" exclusive="1">None</row></checkbox>"""
    generated = """<survey><checkbox label="Q1"><title>Which?</title>
  <row label="r1">A</row><row label="r2">B</row><row label="r99" exclusive="1">None</row>
</checkbox></survey>"""
    root = _parse(reference)
    rows = [row.get("label") for row in root.find("checkbox") if row.tag == "row"]
    assert rows == ["r1", "r2", "r99"]
    score = compare_surveys(generated, reference)
    assert score.questions[0].failed == {}


def test_age_copied_from_whichever_question_was_asked() -> None:
    """A derived number taken from the first answered of S1 or T1 is programmed and simulated."""
    document = Questionnaire(
        id="t",
        title="t",
        questions=[
            Question(id="S1", type="numeric", text="Your age?"),
            Question(id="T1", type="numeric", text="Your teen's age?"),
            Question(
                id="D3",
                type="single_select",
                text="Marital status?",
                options=[Option(code=1, label="Single"), Option(code=2, label="Married")],
            ),
        ],
        derived_variables=[
            DerivedVariable(
                id="C1",
                label="Age",
                definition="CODE AGE BASED ON S1 OR T1",
                compute=Computation(kind="first", sources=["S1", "T1"]),
                after="T1",
            )
        ],
    )
    program = compile_decipher(document)
    assert "for answer in [S1.val, T1.val]:" in program.xml
    variable = document.derived_variables[0]
    assert derived_value(variable, {"T1": 15}, document) == 15
    assert derived_value(variable, {}, document) is None


def test_scale_laid_out_across_one_table_row_is_programmed_as_columns() -> None:
    """ "| 1=Very unlikely TERMINATE | ... | 5=Very likely |" becomes c1..c5, and its terminate uses c1."""
    labels = ["Very unlikely", "Somewhat unlikely", "Neutral", "Somewhat likely", "Very likely"]
    scale = Question(
        id="S19",
        type="single_select",
        text="How likely are you to consider ETFs?",
        options=[
            Option(code=n, label=label, terminate=n == 1) for n, label in enumerate(labels, 1)
        ],
        source_excerpt=(
            "S19. How likely are you to consider ETFs?\n"
            "| 1=Very unlikely // TERMINATE | 2=Somewhat unlikely | 3=Neutral | "
            "4=Somewhat likely | 5=Very likely |"
        ),
    )
    listed = scale.model_copy(update={"id": "S20", "source_excerpt": "S20. ...\n1 Very unlikely"})
    program = compile_decipher(Questionnaire(id="t", title="t", questions=[scale, listed]))
    root = _parse(program.xml)
    s19 = root.find(".//radio[@label='S19']")
    assert [c.get("label") for c in s19.findall("col")] == ["c1", "c2", "c3", "c4", "c5"]
    assert s19.findall("row") == []
    assert any("S19.c1" in (term.get("cond") or "") for term in root.iter("term"))
    assert root.find(".//radio[@label='S20']").findall("col") == []


def test_unreadable_answer_for_a_long_section_is_read_in_halves(monkeypatch) -> None:
    """A section whose model answer is not valid JSON is split at a question and read again."""
    import asyncio

    from app.errors import AppError
    from app.services import questionnaire_import as qi

    class ModelBehaviorError(Exception):
        pass

    calls: list[list[str]] = []

    async def once(settings, header, body, session_id, problems=None, lessons=None):
        ids = question_ids(body)
        calls.append(ids)
        if len(ids) > 2:
            raise AppError("bad", "model_error", 502) from ModelBehaviorError("Invalid JSON")
        return qi.SectionImport(
            modules=[qi.SectionModule(title="", questions=[_q(i) for i in ids])]
        )

    def _q(qid: str) -> Question:
        return Question(id=qid, type="text", text=f"Question {qid}?")

    monkeypatch.setattr(qi, "_section_once", once)
    body = "\n".join(f"S{n}. Question number {n} about something?" for n in range(1, 5))
    result = asyncio.run(qi._section(None, "", body, "s"))
    assert calls[0] == ["S1", "S2", "S3", "S4"]
    assert [q.id for m in result.modules for q in m.questions] == ["S1", "S2", "S3", "S4"]


def test_a_section_that_times_out_is_read_in_halves(monkeypatch) -> None:
    """P#16126 lost two long sections to timeouts; half a section answers sooner."""
    import asyncio

    from app.errors import AppError
    from app.services import questionnaire_import as qi

    calls: list[list[str]] = []

    async def once(settings, header, body, session_id, problems=None, lessons=None):
        ids = question_ids(body)
        calls.append(ids)
        if len(ids) > 2:
            raise AppError("slow", "model_timeout", 504)
        return qi.SectionImport(
            modules=[
                qi.SectionModule(
                    title="", questions=[Question(id=i, type="text", text=f"{i}?") for i in ids]
                )
            ]
        )

    monkeypatch.setattr(qi, "_section_once", once)
    body = "\n".join(f"S{n}. Question number {n} about something?" for n in range(1, 5))
    result = asyncio.run(qi._section(None, "", body, "s"))
    assert calls[0] == ["S1", "S2", "S3", "S4"] and all(len(ids) <= 2 for ids in calls[1:])
    assert [q.id for m in result.modules for q in m.questions] == ["S1", "S2", "S3", "S4"]


def test_instruction_at_the_end_of_the_wording_goes_under_the_question() -> None:
    """ "...nearby? (Please select one.)" shows the instruction as the comment, not in the title."""
    from app.engines.decipher_markup import split_instruction

    assert split_instruction("Where do you live? (Please select one.)", None) == (
        "Where do you live?",
        "Please select one.",
    )
    assert split_instruction("Which apps? Select all that apply.", None) == (
        "Which apps?",
        "Select all that apply.",
    )
    assert split_instruction("What is (roughly) your age?", None) == (
        "What is (roughly) your age?",
        None,
    )
    assert split_instruction("Where? (Please select one.)", "Pick one") == (
        "Where? (Please select one.)",
        "Pick one",
    )


def test_zip_code_number_entry_is_a_five_digit_text_box() -> None:
    """A "Numeric OE" ZIP question keeps leading zeros: text with a 5-digit check, Prefer not to answer kept."""
    from app.schemas.questionnaire import ProgrammingSpec

    zip_question = Question(
        id="GEO_US_ZIP",
        type="numeric",
        text="Where do you live? Please enter your 5-digit zip code.",
        options=[Option(code=99, label="Prefer not to answer")],
        programming=ProgrammingSpec(noanswer_codes=[99], max_value=99999),
    )
    root = _parse(compile_decipher(Questionnaire(id="t", title="t", questions=[zip_question])).xml)
    node = root.find(".//text[@label='GEO_US_ZIP']")
    assert node is not None and root.find(".//number[@label='GEO_US_ZIP']") is None
    assert "len(answer) != 5" in node.find("validate").text
    assert node.find("noanswer").get("label") == "r99"


def test_not_shown_note_on_a_table_column_does_not_hide_the_question() -> None:
    """ "Category [PN: NOT SHOWN TO RESPONDENTS]" in a table header hides the column, not the question."""
    from app.services.programming_spec import _hidden_note_is_a_column

    base = Question(
        id="Q24",
        type="grid",
        text="How much more likely would you be to buy?",
        programmer_notes=["NOT SHOWN TO RESPONDENTS"],
        source_excerpt=(
            "Q24. How much more likely would you be to buy?\n"
            "| # | Category // [PN: NOT SHOWN TO RESPONDENTS] | Messages To Be Evaluated |"
        ),
    )
    assert _hidden_note_is_a_column(base)
    hidden = base.model_copy(
        update={
            "programmer_notes": ["Hide question. Do not ask"],
            "source_excerpt": "Q24. ...\n[PN: Hide question. Do not ask]",
        }
    )
    assert not _hidden_note_is_a_column(hidden)


def test_insert_providers_aware_of_q47_copies_the_list_and_keeps_extras_visible() -> None:
    """ "[INSERT PROVIDERS AWARE OF Q.47]" copies Q47's list; Not sure and None follow it and stay shown."""
    from app.schemas.questionnaire import ProgrammingSpec, RowCondition
    from app.services.programming_spec import QuestionPlan, _apply

    aware = Question(
        id="Q47",
        type="multi_select",
        text="Which providers have you heard of?",
        options=[
            Option(code=1, label="Erickson"),
            Option(code=2, label="Atria"),
            Option(code=3, label="None of these", exclusive=True),
        ],
    )
    consider = Question(
        id="Q48",
        type="multi_select",
        text="Which would you consider?",
        programmer_notes=["[INSERT PROVIDERS AWARE OF Q.47]"],
        options=[Option(code=1, label="Not sure"), Option(code=2, label="None of these")],
        codes_from_file=False,
    )
    document = Questionnaire(id="t", title="t", questions=[aware, consider])
    plan = QuestionPlan(
        question_id="Q48",
        programming=ProgrammingSpec(row_condition=RowCondition(source="Q47")),
    )
    result = _apply(document, [plan])
    assert [(o.code, o.label) for o in result.questions[1].options] == [
        (1, "Erickson"),
        (2, "Atria"),
        (3, "Not sure"),
        (4, "None of these"),
    ]
    node = _parse(compile_decipher(result).xml).find(".//checkbox[@label='Q48']")
    assert node.get("rowCond") == "(Q47[row]) or row.label in ['r3', 'r4']"


def test_grid_row_written_into_the_reference_is_read_as_a_row() -> None:
    """ "SHOW IF Q2.2=3" names question Q2, row 2; unsafe references are still refused."""
    import pytest

    from app.schemas.expression import Comparison

    assert Comparison(op="eq", ref="Q2.2", value=3).model_dump(include={"ref", "row"}) == {
        "ref": "Q2",
        "row": 2,
    }
    assert Comparison(op="eq", ref="Q2.r5", value=1).row == 5
    with pytest.raises(ValueError):
        Comparison(op="eq", ref="Q2.__class__", value=1)


def test_flag_written_with_a_leading_underscore_keeps_its_name() -> None:
    """ "_HID_FEE_CARD_HOLDER" is programmed as HID_FEE_CARD_HOLDER, and conditions follow it."""
    from app.schemas.expression import Comparison
    from app.services import questionnaire_import as qi

    flag = DerivedVariable(id="_HID_FEE", label="Fee card holder", definition="Create _HID_FEE")
    asked = Question(
        id="Q2",
        type="single_select",
        text="How likely?",
        options=[Option(code=1, label="Likely"), Option(code=2, label="Unlikely")],
        display_if=Comparison(op="eq", ref="_HID_FEE", value=0),
    )
    part = qi.SectionImport(
        modules=[qi.SectionModule(title="", questions=[asked])], derived_variables=[flag]
    )
    document = qi.merge(qi.QuestionnaireFrame(title="t"), [part], "t.docx")
    assert document.derived_variables[0].id == "HID_FEE"
    assert document.questions[0].display_if.ref == "HID_FEE"
    from app.engines.decipher_expr import safe_label

    assert safe_label("_HID_FEE", set()) == "HID_FEE"
    assert safe_label("3D", set()) == "Q_3D"


def test_condition_on_a_later_question_does_not_hide_the_question() -> None:
    """ "ASK IF D8=1" on S15, with D8 asked later, asks S15 and leaves a to-do instead of hiding it."""
    from app.schemas.expression import Comparison

    options = [Option(code=1, label="Yes"), Option(code=2, label="No")]
    s15 = Question(
        id="S15",
        type="single_select",
        text="Your role?",
        options=options,
        display_if=Comparison(op="eq", ref="D8", value=1),
    )
    s16 = Question(
        id="S16",
        type="single_select",
        text="Your firm?",
        options=options,
        display_if=Comparison(op="eq", ref="S15", value=1),
    )
    d8 = Question(id="D8", type="single_select", text="Your title?", options=options)
    program = compile_decipher(Questionnaire(id="t", title="t", questions=[s15, s16, d8]))
    root = _parse(program.xml)
    assert root.find(".//radio[@label='S15']").get("cond") is None
    assert root.find(".//radio[@label='S16']").get("cond") == "S15.r1"
    assert "D8 is answered, but it comes later" in program.xml


def test_reference_text_kept_in_a_resource_file_is_not_scored() -> None:
    """A row whose reference text is only ${res.Q1c7M} is not counted as a wording miss."""
    reference = """<radio label="Q1"><title>Trust?</title>
  <row label="r7" value="7">${res.Q1c7M}</row><row label="r6" value="6">6</row></radio>"""
    generated = """<survey><radio label="Q1"><title>Trust?</title>
  <row label="r7" value="7">7 - Trust completely</row><row label="r6" value="6">6</row>
</radio></survey>"""
    score = compare_surveys(generated, reference)
    assert score.questions[0].failed == {}
