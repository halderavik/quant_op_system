"""Loops, autopunch kinds, text checks, decimals, rank positions, and straight-lining flags."""

import re

from app.engines.decipher import compile_decipher
from app.engines.decipher_preview import _flatten
from app.engines.decipher_questions import rank_limit
from app.engines.logic_qa import run_logic_qa
from app.engines.synthetic_survey import parse_survey
from app.schemas.questionnaire import (
    AutoFill,
    Computation,
    DerivedVariable,
    LoopSpec,
    Option,
    ProgrammingSpec,
    Question,
    Questionnaire,
)
from app.services.programming_spec import settle, spec_issues


def _brands() -> list[Option]:
    return [
        Option(code=1, label="Alpha"),
        Option(code=2, label="Beta"),
        Option(code=99, label="None of these", exclusive=True),
    ]


def _doc(*questions: Question, derived: list[DerivedVariable] | None = None) -> Questionnaire:
    return Questionnaire(
        id="t", title="Gaps", questions=list(questions), derived_variables=derived or []
    )


def _xml(document: Questionnaire) -> str:
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
    return program.xml


def test_a_fixed_loop_holds_its_questions_and_replaces_the_placeholder() -> None:
    q5 = Question(
        id="Q5",
        type="single_select",
        text="How often do you buy [INSERT CATEGORY]?",
        options=[Option(code=1, label="Weekly"), Option(code=2, label="Less often")],
        programming=ProgrammingSpec(
            loop=LoopSpec(
                questions=["Q6"],
                items=[Option(code=1, label="Coffee"), Option(code=2, label="Tea")],
                placeholder="[INSERT CATEGORY]",
                randomize=True,
            )
        ),
    )
    q6 = Question(
        id="Q6",
        type="multi_select",
        text="Which [INSERT CATEGORY] brands do you know?",
        options=_brands(),
    )
    q7 = Question(id="Q7", type="single_select", text="After the loop", options=_brands()[:2])
    xml = _xml(_doc(q5, q6, q7))
    loop = re.search(r'<loop label="L_Q5"[^>]*>.*?</loop>', xml, re.S).group(0)
    assert 'vars="item"' in loop and 'randomizeChildren="1"' in loop
    # Decipher copies the body once per item, so looped labels carry the item (Q5_1, Q5_2).
    assert 'label="Q5_[loopvar: label]"' in loop and 'label="Q6_[loopvar: label]"' in loop
    assert 'label="Q7"' not in loop and 'label="Q7"' in xml
    assert "How often do you buy <b>[loopvar: item]</b>?" in loop
    assert re.findall(r'<looprow label="(\d)">\s*<loopvar name="item">(\w+)</loopvar>', loop) == [
        ("1", "Coffee"),
        ("2", "Tea"),
    ]
    assert xml.count('label="Q6_[loopvar: label]"') == 1 and 'label="Q6"' not in xml


def test_a_loop_over_chosen_answers_skips_the_extras() -> None:
    q3 = Question(id="Q3", type="multi_select", text="Which brands do you buy?", options=_brands())
    q4 = Question(
        id="Q4",
        type="single_select",
        text="How satisfied are you with [BRAND]?",
        options=[Option(code=1, label="Very"), Option(code=2, label="Not")],
        programming=ProgrammingSpec(loop=LoopSpec(source="Q3", placeholder="[BRAND]")),
    )
    xml = _xml(_doc(q3, q4))
    rows = re.findall(r'<looprow label="(\w+)" cond="([^"]+)">', xml)
    assert rows == [("1", "Q3.r1"), ("2", "Q3.r2")]


def test_a_loop_keeps_other_when_the_plan_lists_it() -> None:
    brands = [*_brands()[:2], Option(code=98, label="Other brand", open_text=True), _brands()[2]]
    q3 = Question(id="Q3", type="multi_select", text="Which brands do you buy?", options=brands)
    items = [*brands[:2], Option(code=98, label="the other brand you had in mind")]
    q4 = Question(
        id="Q4",
        type="single_select",
        text="How satisfied are you with [BRAND]?",
        options=[Option(code=1, label="Very"), Option(code=2, label="Not")],
        programming=ProgrammingSpec(loop=LoopSpec(source="Q3", items=items, placeholder="[BRAND]")),
    )
    xml = _xml(_doc(q3, q4))
    rows = re.findall(r'<looprow label="(\w+)" cond="([^"]+)">\s*<loopvar name="item">([^<]+)', xml)
    assert [row[:2] for row in rows] == [("1", "Q3.r1"), ("2", "Q3.r2"), ("98", "Q3.r98")]
    assert rows[2][2] == "the other brand you had in mind"
    assert "Q3.r99" not in re.search(r"<loop .*?</loop>", xml, re.S).group(0)


def test_a_loop_header_question_uses_its_own_list() -> None:
    header = Question(
        id="L1",
        type="loop",
        text="For each category",
        options=[Option(code=1, label="Coffee"), Option(code=2, label="Tea")],
        programming=ProgrammingSpec(loop=LoopSpec(questions=["Q8"], placeholder="[CAT]")),
    )
    q8 = Question(id="Q8", type="text", text="Why do you buy [CAT]?")
    program = compile_decipher(_doc(header, q8))
    assert program.validation_status != "failed", program.issues
    assert '<loop label="L1"' in program.xml and "[loopvar: item]" in program.xml
    loop_item = next(item for item in program.items if item.question_id == "L1")
    assert loop_item.element == "loop" and loop_item.status == "programmed"


def test_autopunch_kinds_copy_from_another_question() -> None:
    source = Question(id="CAT2", type="multi_select", text="Which do you buy?", options=_brands())
    single = Question(
        id="CAT3",
        type="single_select",
        text="Which do you buy most?",
        options=_brands()[:2],
        programming=ProgrammingSpec(autofill=AutoFill(mode="only_selected", source="CAT2")),
    )
    amounts = Question(
        id="SPEND",
        type="numeric",
        text="How much on each?",
        options=_brands()[:2],
        programming=ProgrammingSpec(autofill=AutoFill(mode="zero_unselected", source="CAT2")),
    )
    rank = Question(
        id="RANK",
        type="rank",
        text="Rank them",
        options=_brands()[:2],
        programming=ProgrammingSpec(autofill=AutoFill(mode="rank_one", source="CAT2")),
    )
    xml = _xml(_doc(source, single, amounts, rank))
    assert "if CAT2.count == 1 and CAT2.r1:\n    CAT3.val = CAT3.r1.index" in xml
    assert "if not CAT2.r2:\n    SPEND.r2.val = 0" in xml
    assert "if CAT2.count == 1 and CAT2.r1:\n    RANK.r1.val = RANK.ch1.index" in xml


def test_text_checks_and_decimals() -> None:
    zip_code = Question(
        id="ZIP",
        type="text",
        text="What is your ZIP code?",
        options=[Option(code=99, label="Prefer not to answer")],
        programming=ProgrammingSpec(single_line=True, text_format="zip5", noanswer_codes=[99]),
    )
    essay = Question(
        id="WHY", type="text", text="Why?", programming=ProgrammingSpec(min_chars=10, max_chars=400)
    )
    days = Question(
        id="DAYS",
        type="numeric",
        text="Days a week?",
        programming=ProgrammingSpec(min_value=0, max_value=7, decimals=1),
    )
    document = _doc(zip_code, essay, days)
    xml = _xml(document)
    assert "if len(answer) != 5 or not answer.isdigit():" in xml
    assert "if len(answer) gt 400:" in xml and "if len(answer) lt 10:" in xml
    assert '<float label="DAYS"' in xml
    program = compile_decipher(document)
    specs = parse_survey(xml, [item.model_dump() for item in program.items])
    assert next(spec for spec in specs if spec.label == "DAYS").kind == "number"


def test_rank_positions() -> None:
    rank = Question(
        id="R",
        type="rank",
        text="Rank your favourites",
        options=[Option(code=i, label=f"Brand {i}") for i in range(1, 7)],
        programming=ProgrammingSpec(rank_positions=3),
    )
    xml = _xml(_doc(rank))
    assert 'minRanks="3"' in xml and xml.count('<choice label="ch') == 3
    listed = Question(
        id="R2", type="rank", text="Brands", programmer_notes=["RANK 1,2,3"], options=rank.options
    )
    assert rank_limit(listed) == 3
    assert rank_limit(listed.model_copy(update={"programmer_notes": ["rank 1-4 only"]})) == 4


def test_straightlining_flag() -> None:
    grid = Question(
        id="G",
        type="grid",
        text="Rate each",
        matrix_items=["Taste", "Price", "Design"],
        options=[Option(code=1, label="Poor"), Option(code=2, label="Good")],
    )
    flag = DerivedVariable(
        id="FLAG_SL",
        definition="Same answer to every attribute",
        after="G",
        compute=Computation(kind="straightline", sources=["G"]),
    )
    xml = _xml(_doc(grid, derived=[flag]))
    assert "answers = [row.val for row in G.rows]" in xml
    assert (
        "FLAG_SL.val = 1 if len(answers) gt 1 and None not in answers and len(set(answers)) == 1 else 0"
        in xml
    )


def test_broken_loops_and_autopunches_are_caught_and_set_aside() -> None:
    q1 = Question(
        id="Q1",
        type="single_select",
        text="Q1",
        options=_brands()[:2],
        programming=ProgrammingSpec(
            loop=LoopSpec(questions=["NOPE"]),
            autofill=AutoFill(mode="only_selected", source="GONE"),
        ),
    )
    document = _doc(q1)
    problems = spec_issues(document)["Q1"]
    assert any("(loop)" in p for p in problems) and any("GONE" in p for p in problems)
    settled = settle(document).questions[0].programming
    assert settled.loop is None and settled.autofill is None
    assert any("NOPE" in item for item in settled.unresolved)


def test_logic_test_checks_each_loop_pass() -> None:
    q3 = Question(id="Q3", type="multi_select", text="Brands?", options=_brands())
    q4 = Question(
        id="Q4",
        type="single_select",
        text="Rate [BRAND]",
        options=[Option(code=1, label="Good"), Option(code=2, label="Bad")],
        programming=ProgrammingSpec(loop=LoopSpec(source="Q3", placeholder="[BRAND]")),
    )
    document = _doc(q3, q4)
    program = compile_decipher(document)
    result = run_logic_qa(
        document, program.xml, [item.model_dump() for item in program.items], respondents=100
    )
    assert result["issues"] == []
    # Each pass is checked now: Q4 is asked whenever a brand was chosen at Q3.
    q4 = next(row for row in result["questions"] if row["question_id"] == "Q4")
    assert q4["xml"] == q4["expected"] > 0
    # A loop programmed over every brand, not only those chosen, is caught.
    wrong = program.xml.replace(' cond="Q3.r', ' data-cond="Q3.r')
    found = run_logic_qa(
        document, wrong, [item.model_dump() for item in program.items], respondents=100
    )
    assert any(
        issue["question_id"] == "Q4" and issue["kind"] == "xml_shows" for issue in found["issues"]
    )
    assert all(
        element.tag != "radio" or element.get("label") != "Q4"
        for element in _flatten(
            __import__("xml.etree.ElementTree", fromlist=["fromstring"]).fromstring(program.xml)
        )
    )


def test_loop_items_with_repeated_codes_are_numbered_by_position() -> None:
    q = Question(
        id="IA3",
        type="single_select",
        text="Which brand is [ITEM]?",
        options=_brands()[:2],
        programming=ProgrammingSpec(
            loop=LoopSpec(
                items=[
                    Option(code=1, label="Logo A"),
                    Option(code=2, label="Logo B"),
                    Option(code=2, label="Logo C"),
                ],
                placeholder="[ITEM]",
            )
        ),
    )
    program = compile_decipher(_doc(q))
    assert program.validation_status != "failed", program.issues
    assert re.findall(r'<looprow label="(\d)">', program.xml) == ["1", "2", "3"]
    assert any("repeat codes" in w for w in program.warnings)


def test_conditions_inside_a_loop_use_the_looped_label() -> None:
    from app.schemas.expression import Comparison

    q5 = Question(
        id="Q5",
        type="single_select",
        text="Do you buy [CAT]?",
        options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
        programming=ProgrammingSpec(
            loop=LoopSpec(
                questions=["Q6"],
                items=[Option(code=1, label="Coffee"), Option(code=2, label="Tea")],
                placeholder="[CAT]",
            )
        ),
    )
    q6 = Question(
        id="Q6",
        type="text",
        text="Why do you buy [CAT]?",
        display_if=Comparison(op="eq", ref="Q5", value=1),
    )
    program = compile_decipher(_doc(q5, q6))
    assert program.validation_status != "failed", program.issues
    assert 'cond="Q5_[loopvar: label].r1"' in program.xml
    labels = {item.question_id: item.label for item in program.items}
    assert labels["Q6"] == "Q6_[loopvar: label]"


def test_the_xml_check_catches_a_plain_label_inside_a_loop() -> None:
    from app.engines.decipher import _xml_issues

    xml = (
        '<survey><loop label="L1" vars="item"><block label="B1">'
        '<radio label="Q6"><title>x</title><row label="r1">a</row></radio></block>'
        '<looprow label="1"><loopvar name="item">A</loopvar></looprow></loop></survey>'
    )
    assert any("Q6 is inside loop L1" in issue for issue in _xml_issues(xml, []))


def test_a_dont_know_column_beside_a_numbered_scale_gives_every_column_a_value() -> None:
    from app.engines.decipher_expr import col_labels

    scale = [Option(code=i, label=str(i)) for i in range(1, 6)] + [
        Option(code=99, label="Don't know")
    ]
    labels = col_labels(scale)
    assert (
        labels["1"] == ("c1", "1") and labels["5"] == ("c5", "5") and labels["99"] == ("c99", "99")
    )
    plain = col_labels([Option(code=i, label=str(i)) for i in range(1, 6)])
    assert all(value is None for _, value in plain.values())  # house style: c1..c5 need no value


def test_the_xml_check_catches_rows_with_only_some_values() -> None:
    from app.engines.decipher import _xml_issues

    xml = (
        '<survey><radio label="Q1"><title>x</title><col label="c1">a</col>'
        '<col label="c99" value="99">b</col><row label="r1">r</row></radio></survey>'
    )
    assert any("some cols have a value" in issue for issue in _xml_issues(xml, []))


def test_a_grid_row_named_by_a_code_in_its_wording_gets_its_position_label() -> None:
    trips = Question(
        id="Q6",
        type="matrix",
        text="Trips to the US each holiday season",
        matrix_items=["2024 holiday season", "2025 holiday season", "2026 holiday season"],
        options=[Option(code=0, label="No trips"), Option(code=1, label="1 trip")],
    )
    bought = Question.model_validate(
        {
            "id": "Q7",
            "type": "single_select",
            "text": "Did you buy alcohol there?",
            "options": [{"code": 1, "label": "Yes"}, {"code": 2, "label": "No"}],
            "display_if": {
                "kind": "bool",
                "op": "or",
                "args": [
                    {"kind": "cmp", "op": "eq", "ref": "Q6", "value": 1, "row": 2024},
                    {"kind": "cmp", "op": "eq", "ref": "Q6", "value": 1, "row": 2},
                ],
            },
        }
    )
    xml = _xml(_doc(trips, bought))
    # Reason: the questionnaire named the 2024 row by its year; the grid's rows are r1..r3.
    assert "Q6.r1.c1 or Q6.r2.c1" in xml
    assert "r2024" not in xml


def test_the_xml_check_catches_a_condition_on_a_row_that_does_not_exist() -> None:
    from app.engines.decipher import _xml_issues

    xml = (
        '<survey><radio label="Q6"><title>x</title><col label="c1">a</col>'
        '<row label="r1">2024</row><row label="r2">2025</row></radio>'
        '<radio label="Q7" cond="Q6.r2024.c1 or Q6.r2.c1"><title>y</title>'
        '<row label="r1">Yes</row></radio>'
        "<exec>if Q6.r1.c9: pass</exec></survey>"
    )
    issues = _xml_issues(xml, [])
    assert any("Q6.r2024" in issue for issue in issues)
    assert any("Q6.c9" in issue for issue in issues)
    assert not any("Q6.r2 " in issue or "Q6.r1 " in issue for issue in issues)
