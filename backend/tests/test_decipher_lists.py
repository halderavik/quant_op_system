"""Lists, choices and wording a questionnaire keeps in its notes and tables.

The questionnaire here is made up; it has the shapes that P#16126 needed hand fixes for.
"""

import xml.etree.ElementTree as ET

import pytest

from app.engines.decipher import compile_decipher
from app.engines.decipher_lists import with_lists
from app.engines.review_standards import standards_findings
from app.engines.synthetic_survey import _expand_loops
from app.schemas.expression import Comparison
from app.schemas.questionnaire import (
    DerivedValue,
    DerivedVariable,
    LoopSpec,
    Option,
    ProgrammingSpec,
    Question,
    Questionnaire,
    QuotaCell,
    QuotaMarker,
    QuotaPlan,
    QuotaTable,
    RowCondition,
)

DRINKS = [Option(code=1, label="Coffee"), Option(code=2, label="Tea"), Option(code=3, label="Juice")]
BRANDS = [
    Option(code=1, label="Acme"),
    Option(code=2, label="Bolt"),
    Option(code=3, label="Crest"),
    Option(code=4, label="Dune"),
]
BOUGHT = Question(id="Q1", type="multi_select", text="Which do you buy?", options=DRINKS)
AWARE = Question(
    id="Q2",
    type="multi_select",
    text="Which brands do you know?",
    options=[*BRANDS, Option(code=99, label="None of these", exclusive=True)],
)
TABLE = """BRANDS BY DRINK
| 1=Coffee | 2=Tea | 3=Juice |
| Acme | Acme | Crest |
| Bolt | Dune | |"""


def _loop(**spec: object) -> ProgrammingSpec:
    return ProgrammingSpec(loop=LoopSpec(source="Q1", placeholder="[DRINK]"), **spec)


def _document(*questions: Question, **more: object) -> Questionnaire:
    return Questionnaire(
        id="q", title="Drinks", use_resources=False, questions=list(questions), **more
    )


def _find(document: Questionnaire, question_id: str) -> Question:
    return next(q for q in document.questions if q.id == question_id)


def _node(xml: str, label: str) -> ET.Element:
    return next(node for node in ET.fromstring(xml).iter() if node.get("label") == label)


def _picked(**update: object) -> Question:
    return Question(
        id="Q3",
        type="single_select",
        text="Which [DRINK] brand do you buy most?",
        source_excerpt=TABLE,
        programming=_loop(),
        **update,
    )


def test_each_loop_item_gets_its_own_column_of_the_table() -> None:
    document = _document(BOUGHT, AWARE, _picked())
    filled = _find(with_lists(document), "Q3")
    # Codes are those the brands already have at Q2.
    assert {o.label: o.code for o in filled.options} == {b.label: b.code for b in BRANDS}
    limits = {str(row.code): row.items for row in filled.programming.item_rows}
    assert limits == {"1": ["1", "2"], "2": ["1"], "3": ["3"], "4": ["2"]}
    # The stored questionnaire is not changed.
    assert _find(document, "Q3").options == []


def test_a_list_a_person_typed_is_kept() -> None:
    typed = [Option(code=7, label="My own brand"), Option(code=8, label="Another")]
    document = _document(BOUGHT, AWARE, _picked(options=typed))
    assert _find(with_lists(document), "Q3").options == typed


def test_the_looped_list_shows_only_that_items_brands_in_the_xml() -> None:
    program = compile_decipher(_document(BOUGHT, AWARE, _picked()))
    assert program.validation_status != "failed", program.issues
    node = _node(program.xml, "Q3_[loopvar: label]")
    conds = {row.get("label"): row.get("cond") for row in node.findall("row")}
    assert conds["r3"] == "'[loopvar: label]' in ('3',)"
    assert conds["r4"] == "'[loopvar: label]' in ('2',)"


def test_a_filled_in_loop_condition_is_read_not_shown_to_everyone() -> None:
    root = ET.fromstring(compile_decipher(_document(BOUGHT, AWARE, _picked())).xml)
    _expand_loops(root)
    first = next(node for node in root.iter() if node.get("label") == "Q3_1")
    conds = {row.get("label"): row.get("cond") for row in first.findall("row")}
    assert (conds["r2"], conds["r3"]) == ("1 == 1", "1 == 0")


def test_a_write_in_planned_as_a_loop_keeps_its_own_lines() -> None:
    lines = [o.model_copy(update={"label": f"{o.label} brands (e.g., any)"}) for o in DRINKS]
    question = Question(
        id="Q3",
        type="text",
        text="What brands come to mind for each?",
        instruction="Please name up to 3 brands.",
        options=lines,
        programming=ProgrammingSpec(boxes=3, loop=LoopSpec(source="Q1")),
    )
    filled = _find(with_lists(_document(BOUGHT, question)), "Q3").programming
    assert filled.loop is None
    assert filled.row_condition.source == "Q1"
    assert filled.box_label == "Brand"
    xml = compile_decipher(_document(BOUGHT, question)).xml
    assert "Coffee brands (e.g., any)" in xml and '<row label="r1">Brand 1</row>' in xml


def test_up_to_two_are_assigned_from_what_was_bought_with_the_preferred_first() -> None:
    grid = Question(
        id="Q3",
        type="grid",
        text="Which brands did you buy?",
        matrix_items=["Acme", "Bolt"],
        options=DRINKS,
        programming=ProgrammingSpec(multiple=True),
    )
    variable = DerivedVariable(
        id="PICK",
        label="Drinks assigned",
        definition="ASSIGN UP TO 2 drinks from the drinks bought (Q1). (Q3, ACME ROW) FIRST.",
        after="Q3",
        multiple=True,
        assign="least_fill",
        values=[DerivedValue(code=o.code, label=o.label) for o in DRINKS],
    )
    document = _document(BOUGHT, grid, derived_variables=[variable])
    [filled] = with_lists(document).derived_variables
    assert filled.pick == 2
    assert [v.when.ref for v in filled.values] == ["Q1"] * 3
    assert [(v.prefer.ref, v.prefer.value) for v in filled.values] == [("Q3", 1), ("Q3", 2), ("Q3", 3)]


def test_a_random_brand_is_only_one_the_respondent_knows() -> None:
    variable = DerivedVariable(
        id="PICK",
        label="A brand",
        definition="Pick one of the brands known.",
        after="Q2",
        assign="least_fill",
        assign_when=Comparison(op="in", ref="Q2", value=[1, 2, 3, 4]),
        values=[DerivedValue(code=b.code, label=b.label) for b in BRANDS],
    )
    [filled] = with_lists(_document(AWARE, derived_variables=[variable])).derived_variables
    assert [(v.when.ref, v.when.value) for v in filled.values] == [("Q2", b.code) for b in BRANDS]


def test_half_the_sample_sees_the_scale_reversed() -> None:
    question = Question(
        id="Q3",
        type="single_select",
        text="How much do you like it?",
        options=[Option(code=c, label=f"Point {c}") for c in range(1, 6)],
        programmer_notes=[
            "FOR HALF SAMPLE SHOW OPTIONS AS 1-2-3-4-5 AND FOR THE OTHER HALF AS 5-4-3-2-1"
        ],
    )
    filled = with_lists(_document(BOUGHT, question))
    assert _find(filled, "Q3").programming.reverse_when.ref == "Q3_ORDER"
    assert [v.id for v in filled.derived_variables] == ["Q3_ORDER"]
    xml = compile_decipher(_document(BOUGHT, question)).xml
    # A pinned row would be put back in place after the reversal.
    assert 'randomize="0"' not in ET.tostring(_node(xml, "Q3"), encoding="unicode")


def test_wording_follows_an_earlier_answer() -> None:
    rating = Question(
        id="Q3",
        type="single_select",
        text="How does it compare?",
        options=[Option(code=c, label=f"Point {c}") for c in range(1, 6)],
    )
    why = Question(
        id="Q4",
        type="text",
        text="In what ways is it [INSERT: BETTER / WORSE]?",
        programmer_notes=["INSERT 'BETTER' IF Q3=4-5, 'WORSE' IF Q3=1-2"],
    )
    [pipe] = _find(with_lists(_document(rating, why)), "Q4").programming.pipes
    assert [(c.text, c.when.value) for c in pipe.choices] == [("BETTER", [4, 5]), ("WORSE", [1, 2])]
    xml = compile_decipher(_document(rating, why)).xml
    assert "[INSERT" not in xml


TICKED = Question(
    id="Q3",
    type="grid",
    text="Which brands did you buy?",
    matrix_items=["Acme", "Bolt", "Other brand"],
    options=DRINKS[:2],
    programming=ProgrammingSpec(multiple=True, row_condition=RowCondition(source="Q2")),
    source_excerpt="| | 1=Coffee | 2=Tea |\n| Acme | ✓ | ✓ |\n| Bolt | | ✓ |\n| Other brand | ✓ | ✓ |",
)


def test_unticked_cells_of_a_grid_are_refused_and_hidden_by_position() -> None:
    program = compile_decipher(_document(AWARE, TICKED))
    node = _node(program.xml, "Q3")
    assert "blocked = {'r2': ['c1']}" in "".join(v.text or "" for v in node.findall("validate"))
    style = next(s.text for s in node.findall("style") if s.get("name") == "question.after")
    # Column first, then row, counted from 0. A dict inside ${...} stopped the live survey.
    assert "var off = [[0, 1]];" in style and "${" not in style


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (('rowCond="Q2[row]"',), "row_not_in_source"),
        (('rowCond="(Q2[row]) or row.label in [\'r9\']"',), "row_not_in_source"),
        (('rowCond="row.label in [\'r9\'] or (Q2[row])"',), None),
    ],
)
def test_a_row_the_source_lacks_must_be_tested_by_label_first(change: tuple, code: str | None) -> None:
    xml = (
        '<survey><checkbox label="Q2"><title>A</title><row label="r1">Acme</row></checkbox>'
        f'<suspend/><checkbox label="Q3" {change[0]}><title>B</title>'
        '<row label="r1">Acme</row><row label="r9">Other</row></checkbox></survey>'
    )
    found = {f.check for f in standards_findings(xml) if f.blocker}
    assert ("row_not_in_source" in found) == (code is not None)


def test_braces_inside_an_expression_and_letter_values_fail_the_build() -> None:
    xml = (
        '<survey><radio label="Q2"><title>A ${{1: "x"}.get(1)}</title>'
        '<row label="r1" value="PA">Pennsylvania</row></radio></survey>'
    )
    found = {f.check for f in standards_findings(xml) if f.blocker}
    assert {"brace_in_expression", "value_not_a_number"} <= found


def _quota(limit: int | None) -> Questionnaire:
    return _document(
        BOUGHT,
        AWARE,
        quotas=QuotaPlan(
            markers=[QuotaMarker(id="Tea", when=Comparison(op="eq", ref="Q1", value=2))],
            tables=[QuotaTable(id="Tea", cells=[QuotaCell(markers=["Tea"], limit=limit)])],
        ),
    )


def test_a_table_that_only_counts_turns_nobody_away() -> None:
    [call] = compile_decipher(_quota(None)).quota_calls
    assert call.cond == "((Q1.r2))"
    # A limit is a rule about who may take part, so it is checked for everyone.
    [call] = compile_decipher(_quota(100)).quota_calls
    assert call.cond is None
