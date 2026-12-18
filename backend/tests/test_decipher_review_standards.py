"""House standards a survey reviewer checks before testing a generated Decipher survey.

A made-up coffee machine study: hidden questions where the questionnaire uses them,
questionnaire punch codes kept, no needless resources, one question per page and
hidden questions on their own page, bold and italic as real markup, and quotas wired
to quota.xls.
"""

import xml.etree.ElementTree as ET

from app.engines.decipher import compile_decipher
from app.engines.decipher_quota import quota_wiring_issues
from app.schemas.decipher import QuotaSheet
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

_QUESTION_TAGS = {"radio", "checkbox", "select", "number", "float", "text", "textarea", "html"}
_LONG = "None of these coffee machines, or I am not sure which machine I have at home"


def _survey(**extra: object) -> Questionnaire:
    """A short coffee machine questionnaire."""
    heard = Question(
        id="S3",
        type="multi_select",
        text="Which coffee machine brands have you heard of?",
        options=[
            Option(code=11, label="Brewmax"),
            Option(code=12, label="CremaCo"),
            Option(code=13, label="Drip & Co"),
            Option(code=99, label=_LONG, exclusive=True),
        ],
    )
    used = Question(
        id="Q1",
        type="multi_select",
        text="Which of these brands have you <b>used</b> in the past month?",
        instruction="Please select all that apply",
        options=[
            Option(code=1, label="Brewmax"),
            Option(code=2, label="CremaCo"),
            Option(code=3, label="Drip & Co"),
            Option(code=99, label=_LONG, exclusive=True),
        ],
        programming=ProgrammingSpec(row_condition=RowCondition(source="S3")),
    )
    rating = Question(
        id="Q2",
        type="single_select",
        text="How satisfied are you with [BRAND]?",
        options=[
            Option(code=1, label="Not at all satisfied"),
            Option(code=2, label="Somewhat satisfied"),
            Option(code=5, label="Very satisfied"),
            Option(code=9, label=_LONG),
        ],
        programming=ProgrammingSpec(loop=LoopSpec(source="Q1", placeholder="[BRAND]")),
    )
    capsules = Question(
        id="Q3",
        type="single_select",
        text="Do you buy capsules for your machine?",
        options=[Option(code=1, label="Yes"), Option(code=2, label="No"), Option(code=9, label=_LONG)],
        display_if=Comparison(op="eq", ref="HV_HEAVY", value=1),
    )
    values = {
        "id": "coffee",
        "title": "Coffee machine study",
        "questions": [
            Question(
                id="S1",
                type="single_select",
                text="Are you...",
                options=[Option(code=1, label="Male"), Option(code=2, label="Female")],
            ),
            Question(
                id="S2",
                type="single_select",
                text="How many cups of coffee do you drink a day?",
                options=[
                    Option(code=1, label="None"),
                    Option(code=2, label="One or two"),
                    Option(code=3, label="Three or more"),
                ],
            ),
            heard,
            used,
            rating,
            capsules,
        ],
        "derived_variables": [
            # The questionnaire's own hidden question keeps its place after S2.
            DerivedVariable(
                id="S2a",
                label="Drinker type",
                definition="CODE S2: light or heavy.",
                after="S2",
                values=[
                    DerivedValue(code=1, label="Light", when=Comparison(op="in", ref="S2", value=[1, 2])),
                    DerivedValue(code=2, label="Heavy", when=Comparison(op="eq", ref="S2", value=3)),
                ],
            ),
            # A helper the plan adds is computed where the questionnaire first uses it.
            DerivedVariable(
                id="HV_HEAVY",
                label="Heavy drinker",
                definition="Heavy drinker for the capsule question.",
                after="S2",
                values=[
                    DerivedValue(code=1, label="Heavy", when=Comparison(op="eq", ref="S2", value=3)),
                    DerivedValue(code=2, label="Not heavy", when=Comparison(op="in", ref="S2", value=[1, 2])),
                ],
            ),
        ],
    }
    values.update(extra)
    return Questionnaire(**values)


def _root(xml: str) -> ET.Element:
    return ET.fromstring(xml)


def _flow(root: ET.Element) -> list[ET.Element]:
    """Survey elements in order, with blocks and loops opened up."""
    out: list[ET.Element] = []
    for child in root:
        if child.tag in {"block", "loop"}:
            out.extend(_flow(child))
        elif isinstance(child.tag, str):
            out.append(child)
    return out


def _pages(root: ET.Element) -> list[list[ET.Element]]:
    """Questions grouped by the page they are shown on (split at each <suspend/>)."""
    pages: list[list[ET.Element]] = [[]]
    for element in _flow(root):
        if element.tag == "suspend":
            pages.append([])
        elif element.tag in _QUESTION_TAGS:
            pages[-1].append(element)
    return [page for page in pages if page]


def _labels(root: ET.Element) -> list[str]:
    return [element.get("label") for element in _flow(root) if element.get("label")]


def test_hidden_questions_sit_in_questionnaire_order() -> None:
    program = compile_decipher(_survey())
    assert program.validation_status != "failed", program.issues
    labels = _labels(_root(program.xml))
    # S2a is the questionnaire's own: right after S2. HV_HEAVY waits for Q3, its first use.
    assert labels.index("S2") < labels.index("S2a") < labels.index("S3")
    assert labels.index("Q1") < labels.index("HV_HEAVY") < labels.index("Q3")


def test_hidden_fill_code_follows_its_question_on_its_own_page() -> None:
    root = _root(compile_decipher(_survey()).xml)
    flow = [element for element in _flow(root)]
    for name in ("S2a", "HV_HEAVY"):
        node = next(element for element in flow if element.get("label") == name)
        assert node.get("where") == "execute,survey,report"
        after = flow[flow.index(node) + 1]
        # Decipher refuses code that fills a hidden question it has not reached yet.
        assert after.tag == "exec" and f"{name}.val" in after.text
    for page in _pages(root):
        hidden = [q for q in page if q.get("where")]
        shown = [q for q in page if not q.get("where")]
        assert not (hidden and shown), [q.get("label") for q in page]


def test_one_visible_question_per_page() -> None:
    root = _root(compile_decipher(_survey()).xml)
    for page in _pages(root):
        assert len([q for q in page if not q.get("where")]) <= 1, [q.get("label") for q in page]


def test_punch_codes_come_from_the_questionnaire() -> None:
    root = _root(compile_decipher(_survey()).xml)
    heard = root.find(".//checkbox[@label='S3']")
    assert [row.get("label") for row in heard.findall("row")] == ["r11", "r12", "r13", "r99"]
    used = root.find(".//checkbox[@label='Q1']")
    # Q1 keeps its own codes; each row follows the S3 row with the same wording.
    assert [row.get("label") for row in used.findall("row")] == ["r1", "r2", "r3", "r99"]
    assert [row.get("cond") for row in used.findall("row")][:3] == ["S3.r11", "S3.r12", "S3.r13"]
    assert used.get("rowCond") is None
    rating = next(q for q in root.iter("radio") if (q.get("label") or "").startswith("Q2"))
    assert [(row.get("label"), row.get("value")) for row in rating.findall("row")] == [
        ("r1", "1"),
        ("r2", "2"),
        ("r5", "5"),
        ("r9", "9"),
    ]


def test_resources_only_for_long_repeated_wording() -> None:
    xml = compile_decipher(_survey()).xml
    root = _root(xml)
    resources = {res.get("label"): "".join(res.itertext()) for res in root.iter("res")}
    assert set(resources.values()) <= {_LONG} or not resources
    # Short answers such as "Yes" stay on their rows.
    assert "Yes</row>" in xml
    plain = compile_decipher(_survey(questions=_survey().questions[:3]))
    assert "<res " not in plain.xml


def test_no_redundant_required_attributes() -> None:
    xml = compile_decipher(_survey()).xml
    assert 'optional="0"' not in xml
    assert 'atleast="1"' not in xml
    assert 'atleast="0"' not in xml


def test_bold_and_italic_are_markup_not_escaped_text() -> None:
    xml = compile_decipher(_survey()).xml
    root = _root(xml)
    assert "&lt;b&gt;" not in xml and "&lt;i&gt;" not in xml
    used = root.find(".//checkbox[@label='Q1']")
    assert used.find("title/b").text == "used"
    # Instructions are italic and end with a full stop.
    assert used.find("comment/i").text == "Please select all that apply."
    rating = next(q for q in root.iter("radio") if (q.get("label") or "").startswith("Q2"))
    # The piped brand in a loop is bold.
    assert rating.find("title/b").text.startswith("[loopvar:")


def _quota_survey() -> Questionnaire:
    plan = QuotaPlan(
        total=300,
        markers=[
            QuotaMarker(id="Male", when=Comparison(op="eq", ref="S1", value=1)),
            QuotaMarker(id="Female", when=Comparison(op="eq", ref="S1", value=2)),
        ],
        tables=[
            QuotaTable(
                id="Gender",
                cells=[QuotaCell(markers=["Male"], limit=150), QuotaCell(markers=["Female"], limit=150)],
            )
        ],
    )
    return _survey(quotas=plan, terminate_after="S2")


def test_quotas_are_built_and_wired() -> None:
    program = compile_decipher(_quota_survey())
    assert program.validation_status != "failed", program.issues
    names = [sheet.name for sheet in program.quota_sheets]
    assert names[0] == "defines" and len(names) > 1
    root = _root(program.xml)
    calls = [quota.get("sheet") for quota in root.iter("quota")]
    assert set(calls) == set(names[1:])
    labels = _labels(root)
    quota = next(q.get("label") for q in root.iter("quota"))
    assert labels.index("S1") < labels.index(quota)
    assert quota_wiring_issues(program.xml, program.quota_sheets) == []


def test_quota_wiring_problems_are_caught() -> None:
    program = compile_decipher(_quota_survey())
    xml, sheets = program.xml, program.quota_sheets
    sheet = next(s for s in sheets if s.name != "defines")
    defines = next(s for s in sheets if s.name == "defines")

    renamed = [s if s is not sheet else QuotaSheet(name="Elsewhere", rows=s.rows) for s in sheets]
    problems = quota_wiring_issues(xml, renamed)
    assert any("never checked" in p for p in problems)
    assert any(f'<quota sheet="{sheet.name}"> has no sheet' in p for p in problems)

    missing_row = QuotaSheet(
        name="defines", rows=[*defines.rows, ["Third", "S1.r18", None]]
    )
    extra = QuotaSheet(name=sheet.name, rows=[*sheet.rows, ["Third", 10], ["Ghost", 5]])
    problems = quota_wiring_issues(xml, [missing_row, extra])
    # Decipher's fatal "Label r18 not found in question S1".
    assert any("S1 has no r18" in p for p in problems)
    assert any("marker Ghost" in p for p in problems)

    root = _root(xml)
    quota = next(root.iter("quota"))
    parents = {child: parent for parent in root.iter() for child in parent}
    parents[quota].remove(quota)
    root.insert(0, quota)
    early = ET.tostring(root, encoding="unicode")
    assert any("checked before S1" in p for p in quota_wiring_issues(early, sheets))


def test_word_emphasis_inside_a_sentence_is_kept_on_import() -> None:
    from docx import Document

    from app.engines.docx_questionnaire import _runs_text

    document = Document()
    mixed = document.add_paragraph()
    mixed.add_run("Q1.").bold = True
    mixed.add_run(" Which coffee machines have you ")
    mixed.add_run("seen").bold = True
    mixed.add_run(" in a shop?")
    instruction = document.add_paragraph()
    instruction.add_run("Please select all that apply.").italic = True
    first, second = document.paragraphs
    # The bold question number is left plain; the bold word keeps its emphasis.
    assert _runs_text(first) == "Q1. Which coffee machines have you <b>seen</b> in a shop?"
    # A paragraph all in one style carries no tags (the generator styles instructions).
    assert _runs_text(second) == "Please select all that apply."


# ---------------------------------------------------------------- standards check (QA)

_BAD_SURVEY = """<survey>
  <radio label="S1"><title>Do you own a coffee machine?</title>
    <row label="r1">Yes</row><row label="r2">No</row></radio>
  <exec>HV_OWNER.val = HV_OWNER.r1.index</exec>
  <radio label="HV_OWNER" where="execute,survey,report"><title>Owner</title>
    <row label="r1">Owner</row><row label="r2">Not owner</row></radio>
  <exec>if HV_OWNER.any:
    pass</exec>
  <suspend/>
  <checkbox label="Q1" optional="0"><title>Which &lt;b&gt;brands&lt;/b&gt; do you use? [INSERT BRAND]</title>
    <comment>Select all that apply.</comment>
    <group label="g1">Drip</group>
    <row label="r1" groups="g1">Brewmax</row><row label="r98">Other</row>
    <row label="r3" cond="'[loopvar: label]' in '12'">Pod brand</row></checkbox>
  <suspend/>
  <html label="Q2"><img src="[rel missing_machine.png]" alt="[Machine photo to come]"/></html>
  <suspend/>
</survey>"""


def test_standards_check_finds_what_reviewers_reject() -> None:
    from app.engines.review_standards import standards_findings

    found = standards_findings(_BAD_SURVEY, static_files={"other.png"})
    checks = {finding.check for finding in found}
    assert {
        "hidden_on_visible_page",
        "filled_before_defined",
        "reads_same_page",
        "partial_groups",
        "formatting_as_text",
        "placeholder_text",
        "instruction_not_italic",
        "redundant_attribute",
        "missing_image",
        "brackets_in_attribute",
        "loop_condition_as_text",
    } <= checks
    blockers = {finding.check for finding in found if finding.blocker}
    assert "instruction_not_italic" not in blockers and "partial_groups" in blockers


def test_a_generated_survey_meets_the_standards() -> None:
    from app.engines.review_standards import standards_findings

    program = compile_decipher(_quota_survey())
    assert standards_findings(program.xml) == []
    assert not any(issue.startswith("Standards:") for issue in program.issues)


def test_live_page_problems_are_reported() -> None:
    from app.engines.request_check import Survey
    from app.services.live_respondent import page_problems

    survey = Survey(compile_decipher(_survey()).xml)
    state = {
        "labels": ["Q1"],
        "broken": ["brewmax.png"],
        "text": "Which of these brands have you <b>used</b>? [INSERT BRAND]\nFatal error when executing element",
    }
    problems = " ".join(page_problems(survey, state))
    assert "brewmax.png did not load" in problems
    assert "formatting shows as text" in problems
    assert "placeholder" in problems
    assert "fatal error" in problems
    assert page_problems(survey, {"labels": ["Q1"], "broken": [], "text": "Fine page"}) == []


def test_category_headers_shuffle_as_groups_with_other_last() -> None:
    question = Question(
        id="Q5",
        type="multi_select",
        text="Where do you buy coffee pods?",
        randomize_options=True,
        options=[
            Option(code=1, label="Supermarket"),
            Option(code=2, label="Warehouse club"),
            Option(code=3, label="Online shop"),
            Option(code=4, label="Brand website"),
            Option(code=98, label="Other (specify)", open_text=True, anchor=True),
        ],
        programming=ProgrammingSpec(keep_together=[[1, 2], [3, 4]], group_names=["In store", "Online"]),
    )
    program = compile_decipher(Questionnaire(id="pods", title="Pods", questions=[question]))
    assert program.validation_status != "failed", program.issues
    node = _root(program.xml).find(".//checkbox[@label='Q5']")
    assert node.get("shuffle") == "rows,groups"
    assert [(g.get("label"), g.text, g.get("randomize")) for g in node.findall("group")] == [
        ("g1", "In store", None),
        ("g2", "Online", None),
        ("g3", "Other", "0"),
    ]
    # Every row has a group: Decipher refuses a list where only some do.
    assert [row.get("groups") for row in node.findall("row")] == ["g1", "g1", "g2", "g2", "g3"]


def test_a_target_left_off_a_natural_fallout_cell_is_flagged() -> None:
    from app.schemas.questionnaire import QuotaCell, QuotaMarker, QuotaPlan, QuotaTable
    from app.services.quota_plan import settle_quotas

    question = Question(
        id="Q9",
        type="single_select",
        text="CODE SAMPLE",
        options=[Option(code=1, label="Pod owners (Main)"), Option(code=2, label="Grinder boost")],
        programmer_notes=[
            "SAMPLE QUOTAS\n"
            "| 1 | Pod owners (Main) | All qualified completes, natural fallout | N=800\n"
            "| 2 | Grinder boost | Grinder owners | ~N=200\n"
            "| | Minimum espresso drinkers | N=100"
        ],
    )
    document = Questionnaire(id="pods", title="Pods", questions=[question])
    plan = QuotaPlan(
        markers=[
            QuotaMarker(id="Main", label="Pod owners (Main)", when=Comparison(ref="Q9", op="eq", value=1)),
            QuotaMarker(id="Boost", label="Grinder boost", when=Comparison(ref="Q9", op="eq", value=2)),
        ],
        tables=[
            QuotaTable(
                id="Sample",
                cells=[QuotaCell(markers=["Main"]), QuotaCell(markers=["Boost"], limit=200)],
            )
        ],
    )
    unresolved = settle_quotas(document, plan).unresolved
    assert unresolved == [
        "Quota Sample: Pod owners (Main) has no limit, but the notes give it N=800. "
        "Confirm whether that is its cap."
    ]


def test_every_visible_question_has_a_please_instruction() -> None:
    questions = [
        Question(id="Q1", type="single_select", text="Which pod size do you buy?",
                 options=[Option(code=1, label="Small"), Option(code=2, label="Large")]),
        Question(id="Q2", type="multi_select", text="Which flavours do you buy?",
                 instruction="Select all that apply",
                 options=[Option(code=1, label="Mocha"), Option(code=2, label="Vanilla")]),
        Question(id="Q3", type="text", text="Why do you prefer pods?"),
    ]
    program = compile_decipher(Questionnaire(id="pods", title="Pods", questions=questions))
    root = _root(program.xml)
    found = {q: root.find(f".//*[@label='{q}']/comment/i").text for q in ("Q1", "Q2", "Q3")}
    assert found == {
        "Q1": "Please select one.",
        "Q2": "Please select all that apply.",
        "Q3": "Please type your answer.",
    }


def test_reviewer_style_slips_in_a_hand_edited_survey_are_flagged() -> None:
    from app.engines.review_standards import standards_findings

    xml = """<survey>
  <radio label="QA" shuffle="rows">
    <title>Which brand of <b>coffee machine</b> did you buy?</title>
    <row label="r1">Brewly</row><row label="r2">Other (specify)</row>
  </radio>
  <suspend/>
  <radio label="QB">
    <title>How happy are you with [pipe: QA]?</title>
    <comment><i>Select one</i></comment>
    <row label="r1">Happy</row><row label="r2">Not happy</row>
  </radio>
</survey>"""
    found = {(finding.check, finding.label) for finding in standards_findings(xml)}
    assert {
        ("instruction_missing", "QA"),
        ("other_not_last", "QA"),
        ("instruction_wording", "QB"),
        ("pipe_not_bold", "QB"),
    } <= found
    assert not any(finding.blocker for finding in standards_findings(xml))


def test_a_zip_question_imported_as_text_gets_a_five_digit_box() -> None:
    survey = Questionnaire(
        id="zip",
        title="Coffee machines",
        questions=[Question(id="S3", type="text", text="What is your ZIP code?")],
    )
    node = ET.fromstring(compile_decipher(survey).xml).find(".//text[@label='S3']")
    assert node is not None and node.get("size") == "5"


def test_other_closing_a_shuffled_brand_grid_stays_last() -> None:
    grid = Question(
        id="Q8",
        type="grid",
        text="How do you rate each coffee machine brand?",
        matrix_items=["Brewly", "Steamo", "Other Private Label/Store Brand"],
        options=[Option(code=1, label="Good"), Option(code=2, label="Poor")],
        randomize_options=True,
    )
    survey = Questionnaire(id="grid", title="Coffee machines", questions=[grid])
    node = ET.fromstring(compile_decipher(survey).xml).find(".//*[@label='Q8']")
    assert node is not None and "rows" in (node.get("shuffle") or "")
    assert [row.get("randomize") for row in node.findall("row")] == [None, None, "0"]
