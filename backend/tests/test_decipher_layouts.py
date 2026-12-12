"""Write-in per item, the "I don't know" tick per item, and the bipolar slider."""

import xml.etree.ElementTree as ET

from app.engines.decipher import compile_decipher
from app.engines.request_check import Labels, Survey, walk
from app.schemas.programming_request import Cell, ScriptedAnswer
from app.schemas.questionnaire import (
    Option,
    ProgrammingSpec,
    Question,
    Questionnaire,
    RowCondition,
)

_BOUGHT = Question(
    id="Q1",
    type="multi_select",
    text="Which do you buy?",
    options=[
        Option(code=1, label="Coffee"),
        Option(code=2, label="Tea"),
        Option(code=3, label="Juice"),
    ],
)
_BRANDS = Question(
    id="Q2",
    type="text",
    text="What brands come to mind for each?",
    options=[
        Option(code=1, label="Coffee"),
        Option(code=2, label="Tea"),
        Option(code=3, label="Juice"),
    ],
    required=True,
    programming=ProgrammingSpec(
        boxes=3,
        box_label="Brand",
        single_line=True,
        row_condition=RowCondition(source="Q1", mode="selected"),
    ),
)
_NAMES = Question(
    id="Q5",
    type="text",
    text="Write in the brand of each product.",
    options=[
        Option(code=1, label="Product 1"),
        Option(code=2, label="Product 2"),
        Option(code=99, label="I don't know"),
    ],
    required=True,
    programming=ProgrammingSpec(noanswer_codes=[99], single_line=True),
)
_PAIRS = Question(
    id="Q37",
    type="grid",
    text="Where do you stand?",
    options=[Option(code=code, label="NEUTRAL" if code == 2 else str(code)) for code in range(5)],
    matrix_items=["Niche products\nProducts for everyone", "Price first vs Eco first"],
    programming=ProgrammingSpec(bipolar=True, random_sides=True),
)


def _program(*questions: Question):
    document = Questionnaire(id="q", title="Layouts", questions=[_BOUGHT, *questions])
    program = compile_decipher(document)
    return program, ET.fromstring(program.xml)


def _walk(program, answers: dict[str, ScriptedAnswer], seed: int = 1):
    survey = Survey(program.xml)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    return walk(survey, answers, labels, seed, set())


def test_a_write_in_grid_has_a_row_per_item_and_brand_columns() -> None:
    program, root = _program(_BRANDS)
    node = root.find(".//text[@label='Q2']")
    assert [row.text for row in node.findall("row")] == ["Coffee", "Tea", "Juice"]
    assert [col.text for col in node.findall("col")] == ["Brand 1", "Brand 2", "Brand 3"]
    assert node.get("rowCond") == "Q1[row]" and node.get("optional") == "1"
    bought = ScriptedAnswer(question="Q1", codes=["1"])

    def boxes(*cells: tuple[str, str, str]) -> ScriptedAnswer:
        return ScriptedAnswer(
            question="Q2", cells=[Cell(row=row, col=col, value=value) for row, col, value in cells]
        )

    assert _walk(program, {"Q1": bought, "Q2": boxes(("r1", "c1", "Acme"))}).completed
    run = _walk(program, {"Q1": bought, "Q2": boxes(("r1", "c2", "Acme"))})
    assert run.errors == {"Q2": "Please fill in the first box."}
    # Tea was not bought, so its empty boxes are not asked for.
    run = _walk(program, {"Q1": bought, "Q2": boxes(("r1", "c1", "A"), ("r1", "c3", "C"))})
    assert run.errors == {"Q2": "Please fill in the boxes in order."}


def test_i_dont_know_is_a_tick_per_item_coded_into_a_hidden_checkbox() -> None:
    program, root = _program(_NAMES)
    node = root.find(".//text[@label='Q5']")
    assert [row.text for row in node.findall("row")] == ["Product 1", "Product 2"]
    assert node.find("noanswer") is None
    assert "question_Q5" in node.find("style").text
    hidden = root.find(".//checkbox[@label='Q5_DK']")
    assert [row.get("label") for row in hidden.findall("row")] == ["r1", "r2"]
    answers = {
        "Q1": ScriptedAnswer(question="Q1", codes=["1"]),
        "Q5": ScriptedAnswer(
            question="Q5",
            cells=[Cell(row="r1", value="Acme"), Cell(row="r2", value="I don&#39;t know")],
        ),
    }
    run = _walk(program, answers)
    assert run.completed, run.errors
    assert run.state["Q5_DK"].multi == {"r2"}
    assert run.state["Q5"].cells["r2"] is None and run.state["Q5"].cells["r1"] == "Acme"


def test_a_bipolar_slider_scores_toward_statement_a_whatever_the_side() -> None:
    program, root = _program(_PAIRS)
    node = root.find(".//select[@label='Q37']")
    assert node.get("uses") == "sliderpoints.3"
    assert [choice.text for choice in node.findall("choice")] == ["0", "1", "NEUTRAL", "3", "4"]
    cells = [td.text for td in node.iter("td")]
    assert cells == ["Niche products", "Products for everyone", "Price first", "Eco first"]
    assert "${1 if Q37_SIDE.r1 else 0}" in node.find("style").text
    assert "${" not in "".join(ET.tostring(row, encoding="unicode") for row in node.findall("row"))
    sides = {}
    for seed in range(30):
        answers = {
            "Q1": ScriptedAnswer(question="Q1", codes=["1"]),
            # Slider at the far left (position 0) on both pairs.
            "Q37": ScriptedAnswer(
                question="Q37", cells=[Cell(row="r1", value="ch0"), Cell(row="r2", value="ch0")]
            ),
        }
        run = _walk(program, answers, seed)
        assert run.completed, run.errors
        b_left = "r1" in run.state["Q37_SIDE"].multi
        # Far left is Statement A (scored 4) unless B was on the left (scored 0).
        assert run.state["Q37_A"].cells["r1"] == (0 if b_left else 4)
        sides[b_left] = True
    assert set(sides) == {True, False}


def test_a_bipolar_grid_without_pairs_stays_a_grid() -> None:
    plain = _PAIRS.model_copy(update={"matrix_items": ["Only one statement"]})
    program, root = _program(plain)
    assert root.find(".//radio[@label='Q37']") is not None
    assert any(
        "needs two statements" in line or "two statements" in line for line in program.warnings
    )


def test_each_loop_item_keeps_its_creative_on_screen() -> None:
    """A loop over a hidden variable's values, with each item's creative in every question."""
    from app.schemas.questionnaire import DerivedValue, DerivedVariable, LoopSpec, QuestionMedia

    seen = Question(
        id="Q31",
        type="single_select",
        text="Had you seen this before?",
        options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
        programming=ProgrammingSpec(
            loop=LoopSpec(questions=["Q31a"], source="hACT", randomize=True)
        ),
    )
    liked = Question(
        id="Q31a",
        type="single_select",
        text="Did you like it?",
        options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
    )
    activations = DerivedVariable(
        id="hACT",
        label="Activations shown",
        definition="Ad 1 and Ad 2 for everyone; video for half.",
        multiple=True,
        values=[
            DerivedValue(code=1, label="Ad 1"),
            DerivedValue(code=2, label="Ad 2"),
            DerivedValue(code=3, label="Video"),
        ],
    )
    media = [
        QuestionMedia(
            id="m1",
            question_id="Q31",
            file_id="f1",
            filename="ad1.png",
            kind="image",
            place="loop_item",
            code="1",
        ),
        QuestionMedia(
            id="m3",
            question_id="Q31",
            url="https://example.com/v.mp4",
            kind="video",
            place="loop_item",
            code="3",
        ),
    ]
    document = Questionnaire(
        id="q",
        title="Loop",
        questions=[_BOUGHT, seen, liked],
        derived_variables=[activations],
        media=media,
    )
    program = compile_decipher(document)
    assert "<![CDATA[<video" in program.xml
    root = ET.fromstring(program.xml.replace("<![CDATA[", "").replace("]]>", ""))
    loop = root.find(".//loop")
    assert loop.get("vars") == "item,media"
    rows = loop.findall("looprow")
    assert [row.get("cond") for row in rows] == ["hACT.r1", "hACT.r2", "hACT.r3"]
    media_vars = [row.find("loopvar[@name='media']") for row in rows]
    assert media_vars[0].find("img").get("src") == "[rel ad1.png]"
    assert len(media_vars[1]) == 0 and not (media_vars[1].text or "").strip()
    titles = [node.find("title") for node in loop.iter() if node.tag == "radio"]
    assert len(titles) == 2
    assert all("[loopvar: media]" in ET.tostring(title, encoding="unicode") for title in titles)


def test_a_slider_on_statement_pairs_becomes_a_bipolar_slider() -> None:
    """P#16126: the planner chose a slider for Q37a and the style check refused it."""
    from app.schemas.questionnaire import QuestionStyle
    from app.services.programming_spec import settle

    asked = _PAIRS.model_copy(
        update={
            "programming": ProgrammingSpec(style=QuestionStyle(kind="slider")),
            "programmer_notes": [
                "RANDOMIZE ORDER OF PAIRS AND WHICH STATEMENT APPEARS ON THE LEFT VS. RIGHT."
            ],
        }
    )
    document = Questionnaire(id="q", title="Pairs", questions=[_BOUGHT, asked])
    spec = settle(document).questions[1].programming
    assert spec.bipolar and spec.random_sides and spec.style is None
    assert not any("slider fits" in line for line in spec.unresolved)


def test_row_groups_are_shuffled_as_wholes_with_each_groups_other_last() -> None:
    """Brands grouped by category: categories and brands shuffle, each Other ends its group."""
    labels = [
        (1, "Folgers"),
        (2, "Maxwell"),
        (3, "Other coffee"),
        (4, "Lipton"),
        (5, "Twinings"),
        (6, "Other tea"),
        (7, "Tropicana"),
        (98, "None of these"),
    ]
    anchored = {3, 6, 98}
    question = Question(
        id="Q8",
        type="multi_select",
        text="Which have you bought?",
        randomize_options=True,
        options=[Option(code=c, label=t, anchor=c in anchored) for c, t in labels],
        programming=ProgrammingSpec(keep_together=[[1, 2, 3], [4, 5, 6]]),
    )
    program, root = _program(question)
    assert "group_rows(Q8" not in program.xml
    randomize = {row.get("label"): row.get("randomize") for row in root.iter("row")}
    assert randomize["r3"] is None and randomize["r6"] is None and randomize["r98"] == "0"
    survey = Survey(program.xml)
    shown_orders = set()
    for seed in range(40):
        run = _walk(
            program,
            {
                "Q1": ScriptedAnswer(question="Q1", rows=["r1"]),
                "Q8": ScriptedAnswer(question="Q8", rows=["r1"]),
            },
            seed,
        )
        assert run.completed, run.failures or run.errors
        order = run.shown["Q8"].order
        shown_orders.add(tuple(order))
        assert order[-1] == "r98"
        for group, other in ((["r1", "r2", "r3"], "r3"), (["r4", "r5", "r6"], "r6")):
            spots = sorted(order.index(label) for label in group)
            assert spots == list(range(spots[0], spots[0] + 3)), order
            assert order.index(other) == spots[-1], order
    assert survey.questions["Q8"] is not None
    starts = {order[0] for order in shown_orders}
    assert {"r1", "r2", "r4", "r5", "r7"} <= starts
