"""Respondent-facing question styles (Decipher dynamic questions)."""

import xml.etree.ElementTree as ET

from app.engines.decipher import compile_decipher
from app.engines.decipher_custom import code_problems
from app.engines.decipher_expr import punch_maps
from app.engines.decipher_repair import _drop_styles
from app.engines.decipher_styles import CARD_SORT_TODO, STYLE_VERSIONS, style_problem
from app.engines.request_check import Survey
from app.schemas.programming_request import Attribute, CustomCode
from app.schemas.questionnaire import (
    Option,
    ProgrammingSpec,
    Question,
    Questionnaire,
    QuestionStyle,
)
from app.services.programming_spec import settle

SCALE = [Option(code=code, label=label) for code, label in enumerate(["Poor", "Fair", "Good"], 1)]


def _q(qid: str, kind: str, qtype: str = "rating", **extra: object) -> Question:
    spec = ProgrammingSpec(style=QuestionStyle(kind=kind, **extra.pop("style", {})), **extra)
    return Question(id=qid, type=qtype, text=f"{qid}?", options=SCALE, programming=spec)


def _grid(qid: str, kind: str, columns: int = 3, rows: int = 3) -> Question:
    options = [Option(code=code, label=f"C{code}") for code in range(1, columns + 1)]
    style = ProgrammingSpec(style=QuestionStyle(kind=kind)) if kind else None
    return Question(
        id=qid,
        type="grid",
        text=f"{qid}?",
        options=options,
        matrix_items=[f"Item {n}" for n in range(1, rows + 1)],
        programming=style,
    )


def _root(*questions: Question) -> ET.Element:
    document = Questionnaire(id="s", title="S", use_resources=False, questions=list(questions))
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
    return ET.fromstring(program.xml.split("?>", 1)[1])


def _node(root: ET.Element, label: str) -> ET.Element:
    return next(element for element in root.iter() if element.get("label") == label)


def test_each_style_compiles_to_its_decipher_version_without_changing_the_data() -> None:
    root = _root(
        _q("B1", "buttons", "single_select", style={"columns": 2}),
        _q("B2", "buttons", "multi_select"),
        _q("S1", "slider"),
        _q("T1", "stars"),
        Question(
            id="N1",
            type="numeric",
            text="How many?",
            programming=ProgrammingSpec(
                min_value=0, max_value=100, style=QuestionStyle(kind="slider")
            ),
        ),
        _grid("C1", "card_sort"),
        _grid("G1", "buttons"),
    )
    b1 = _node(root, "B1")
    assert b1.tag == "radio" and b1.get("uses") == "atm1d.11"
    assert b1.get("{http://decipherinc.com/atm1d}numCols") == "2"
    assert _node(root, "B2").tag == "checkbox" and _node(root, "B2").get("uses") == "atm1d.11"
    s1 = _node(root, "S1")
    assert s1.tag == "select" and s1.get("uses") == "sliderpoints.3"
    assert [(c.get("label"), c.get("value")) for c in s1 if c.tag == "choice"] == [
        ("ch1", "1"),
        ("ch2", "2"),
        ("ch3", "3"),
    ]
    assert _node(root, "T1").get("uses") == "starrating.5"
    assert _node(root, "N1").tag == "number" and _node(root, "N1").get("uses") == "slidernumber.6"
    assert _node(root, "C1").get("uses") == "cardsort.8"
    assert _node(root, "G1").get("uses") == "atmtable.6"


def test_style_settings_keep_their_decipher_prefix_in_the_xml() -> None:
    document = Questionnaire(
        id="s", title="S", questions=[_q("B1", "buttons", "single_select", style={"columns": 3})]
    )
    xml = compile_decipher(document).xml
    assert 'atm1d:numCols="3"' in xml and 'atm1d:viewMode="Tiled"' in xml
    assert 'xmlns:atm1d="http://decipherinc.com/atm1d"' in xml
    # The offline walker reads the styled select as a single choice.
    survey = Survey(
        compile_decipher(Questionnaire(id="s", title="S", questions=[_q("S1", "slider")])).xml
    )
    assert survey.questions["S1"].tag == "select"


def test_conditions_on_a_slider_use_choice_labels() -> None:
    document = Questionnaire(id="s", title="S", questions=[_q("S1", "slider"), _q("B1", "buttons")])
    rows, _ = punch_maps(document)
    assert rows["S1"]["2"] == "ch2"
    assert rows["B1"]["2"] == "r2"


def test_styles_that_do_not_fit_are_reported_and_left_out() -> None:
    other = Question(
        id="O1",
        type="single_select",
        text="Brand?",
        options=[*SCALE, Option(code=98, label="Other", open_text=True)],
        programming=ProgrammingSpec(style=QuestionStyle(kind="stars")),
    )
    assert "Other (specify)" in style_problem(other)
    assert "lowest and highest" in style_problem(
        Question(
            id="N1",
            type="numeric",
            text="?",
            programming=ProgrammingSpec(style=QuestionStyle(kind="slider")),
        )
    )
    assert "grid" in style_problem(_q("R1", "card_sort"))
    document = Questionnaire(id="s", title="S", use_resources=False, questions=[other])
    program = compile_decipher(document)
    assert "uses=" not in program.xml
    assert any("plain layout" in warning for warning in program.warnings)
    settled = settle(document)
    spec = settled.questions[0].programming
    assert spec.style is None and any(item.endswith("(style)") for item in spec.unresolved)


def test_wide_grids_get_a_card_sort_suggestion_once() -> None:
    document = Questionnaire(
        id="s",
        title="S",
        questions=[_grid("W1", "", rows=12), _grid("N1", "", columns=9)],
    )
    settled = settle(document)
    assert settled.questions[0].programming.unresolved == [CARD_SORT_TODO]
    assert settled.questions[1].programming is None
    assert settle(settled).questions[0].programming.unresolved == [CARD_SORT_TODO]
    styled = settle(Questionnaire(id="s", title="S", questions=[_grid("W1", "card_sort", rows=12)]))
    assert CARD_SORT_TODO not in styled.questions[0].programming.unresolved


def test_requests_may_set_only_known_style_versions() -> None:
    def problems(name: str, value: str) -> list[str]:
        item = CustomCode(kind="attrs", target="Q1", attrs=[Attribute(name=name, value=value)])
        return code_problems(item, {"Q1"}, {"Q1"})

    assert problems("uses", "atm1d.11") == []
    assert problems("atm1d:numCols", "3") == []
    assert any("not a style version" in p for p in problems("uses", "cardsort.11"))
    assert any("not an attribute" in p for p in problems("foo:bar", "1"))
    assert set(STYLE_VERSIONS) >= {"atm1d", "cardsort", "sliderpoints", "starrating"}


def test_a_refused_style_is_removed_with_its_settings() -> None:
    root = _root(_q("B1", "buttons", "single_select", style={"columns": 2}))
    fixes = _drop_styles(root, ["while using style 'lib/steam/atm1d/v11': something"])
    node = _node(root, "B1")
    assert fixes and "uses" not in node.attrib
    assert not [name for name in node.attrib if "atm1d" in name]


def test_a_row_cap_warns_unless_the_grid_is_a_card_sort() -> None:
    """Phones stack a grid's rows as cards already, so only a row cap needs action."""
    capped = _grid("L1", "", rows=12).model_copy(
        update={"programming": ProgrammingSpec(max_rows=10)}
    )
    program = compile_decipher(
        Questionnaire(id="s", title="S", use_resources=False, questions=[capped])
    )
    assert any("12 rows; the notes allow 10" in warning for warning in program.warnings)
    sorted_ = capped.model_copy(
        update={"programming": ProgrammingSpec(max_rows=10, style=QuestionStyle(kind="card_sort"))}
    )
    program = compile_decipher(
        Questionnaire(id="s", title="S", use_resources=False, questions=[sorted_])
    )
    assert not any("the notes allow" in warning for warning in program.warnings)
