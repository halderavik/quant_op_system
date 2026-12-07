"""Reporting setup: virtual questions, reporting labels and SPSS label checks."""

import xml.etree.ElementTree as ET

from app.engines.decipher import compile_decipher
from app.engines.decipher_virtual import is_virtual, virtual_issues
from app.engines.request_check import Labels, Survey, walk
from app.schemas.expression import Comparison
from app.schemas.programming_request import ScriptedAnswer
from app.schemas.questionnaire import DerivedValue, DerivedVariable, Option, Question, Questionnaire

AGE = Question(
    id="S2",
    type="single_select",
    text="Age?",
    options=[
        Option(code=1, label="18-34"),
        Option(code=2, label="35-54"),
        Option(code=3, label="55+"),
    ],
)


def _band(vid: str = "vYOUNG", **extra: object) -> DerivedVariable:
    return DerivedVariable(
        id=vid,
        label="Young or not",
        definition="18-34 vs older",
        after="S2",
        values=[
            DerivedValue(code=1, label="Young", when=Comparison(ref="S2", op="eq", value=1)),
            DerivedValue(code=2, label="Older", when=Comparison(ref="S2", op="in", value=[2, 3])),
        ],
        virtual=True,
        **extra,
    )


def _program(*variables: DerivedVariable, questions: list[Question] | None = None):
    document = Questionnaire(
        id="v",
        title="V",
        use_resources=False,
        questions=questions or [AGE],
        derived_variables=list(variables),
    )
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
    return program, ET.fromstring(program.xml.split("?>", 1)[1])


def _node(root: ET.Element, label: str) -> ET.Element:
    return next(e for e in root.iter() if e.get("label") == label and e.tag != "exec")


def test_an_unreferenced_variable_becomes_a_virtual_question() -> None:
    program, root = _program(_band())
    node = _node(root, "vYOUNG")
    assert is_virtual(node) and node.get("where") is None
    code = node.find("virtual").text
    assert "vYOUNG.val = vYOUNG.r1.index" in code
    assert not [e for e in root.iter("exec") if "vYOUNG" in (e.text or "")]
    assert [row.get("value") for row in node.iter("row")] == ["1", "2"]
    assert not any("stays a hidden question" in w for w in program.warnings)


def test_a_variable_the_survey_uses_stays_hidden_with_the_reason() -> None:
    follow = Question(
        id="Q1",
        type="single_select",
        text="Young follow-up?",
        options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
        display_if=Comparison(ref="vYOUNG", op="eq", value=1),
    )
    program, root = _program(_band(), questions=[AGE, follow])
    node = _node(root, "vYOUNG")
    assert not is_virtual(node) and "execute" in node.get("where")
    assert any("vYOUNG stays a hidden question" in w and "Q1" in w for w in program.warnings)
    screened = _band("vTERM")
    screened.values[1].terminate = True
    program, root = _program(screened)
    assert not is_virtual(_node(root, "vTERM"))
    assert any("screens respondents out" in w for w in program.warnings)


def test_the_walker_never_asks_a_virtual_and_runs_its_code_after_the_interview() -> None:
    program, _ = _program(_band())
    survey = Survey(program.xml)
    assert "vYOUNG" in survey.virtuals and survey.questions["vYOUNG"].hidden
    labels = Labels({label: label for label in survey.questions}, {}, {})
    answers = {"S2": ScriptedAnswer(question="S2", codes=["r1"])}
    run = walk(survey, answers, labels, 1, set(), virtuals=True)
    assert run.completed and "vYOUNG" not in run.asked
    assert run.state["vYOUNG"].single == "r1"  # Young
    assert virtual_issues(program.xml, respondents=5) == []


def test_a_broken_virtual_is_caught_before_upload() -> None:
    program, root = _program(_band())
    xml = program.xml.replace("vYOUNG.val = vYOUNG.r1.index", "vYOUNG.val = 1 / 0", 1)
    issues = virtual_issues(xml, respondents=5)
    assert issues and issues[0]["kind"] == "virtual_code" and issues[0]["question_id"] == "vYOUNG"


def test_reporting_labels_and_spss_lengths() -> None:
    long_text = "Please think about " + "the brands you have bought recently " * 10
    questions = [
        AGE.model_copy(update={"report_label": "Age band"}),
        Question(
            id="Q2",
            type="single_select",
            text=long_text,
            options=[Option(code=1, label="x" * 130), Option(code=2, label="No")],
        ),
    ]
    program, root = _program(questions=questions)
    assert _node(root, "S2").get("alt") == "Age band"
    assert any("SPSS's 256-character" in w and "Q2" in w for w in program.warnings)
    assert any("SPSS's 120-character" in w and "Q2" in w for w in program.warnings)
    labelled = [questions[0], questions[1].model_copy(update={"report_label": "Brands bought"})]
    program, _ = _program(questions=labelled)
    assert not any("256-character" in w for w in program.warnings)


def test_report_plan_banners_are_offered_as_virtual_questions(client) -> None:
    from app.repositories.records import ArtifactRepository
    from app.schemas.tabspec import Banner, BannerCategory, TabSpec
    from app.services.reporting_setup import virtual_suggestions
    from tests.conftest import create_project

    spec = TabSpec(
        spec_id="t",
        tables=[],
        banners=[
            Banner(
                id="b1",
                label="Age",
                variable_name="BAN_AGE",
                source_variable="S2",
                categories=[
                    BannerCategory(label="Under 55", codes=[1, 2]),
                    BannerCategory(label="55+", codes=[3]),
                ],
            ),
            Banner(id="b2", label="Gone", source_variable="Q99", categories=[]),
        ],
    )
    document = Questionnaire(id="v", title="V", questions=[AGE])
    [suggested] = virtual_suggestions(document, spec)
    assert suggested.id == "BAN_AGE" and suggested.virtual and not suggested.multiple
    assert suggested.values[0].when.value == [1, 2]

    pid = create_project(client)["id"]
    client.post(f"/api/projects/{pid}/questionnaires", json=document.model_dump(mode="json"))
    client.post(f"/api/projects/{pid}/questionnaires/decipher")
    session = client.app.state.session_factory()
    try:
        ArtifactRepository(session).create(
            project_id=pid,
            artifact_type="tabspec",
            name="Tab plan",
            content=spec.model_dump(mode="json"),
            content_schema="tabspec/1",
            created_by="test",
        )
        session.commit()
    finally:
        session.close()
    state = client.get(f"/api/projects/{pid}/decipher/reporting").json()
    assert [item["id"] for item in state["suggestions"]] == ["BAN_AGE"]
    changed = client.put(
        f"/api/projects/{pid}/decipher/reporting",
        json={"add": ["BAN_AGE"], "labels": {"S2": "Age band"}},
    ).json()
    assert changed["suggestions"] == []
    assert changed["variables"][0]["id"] == "BAN_AGE" and changed["variables"][0]["virtual"]
    assert changed["labels"]["S2"] == "Age band"
    artifacts = client.get(f"/api/projects/{pid}/artifacts").json()
    xml = next(a for a in artifacts if a["type"] == "decipher_survey")["latest"]["content"]["xml"]
    assert "<virtual>" in xml and 'alt="Age band"' in xml
    bad = client.put(f"/api/projects/{pid}/decipher/reporting", json={"add": ["nope"]})
    assert bad.status_code == 400
