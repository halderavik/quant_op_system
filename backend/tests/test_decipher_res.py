"""Shared text: repeated wording written once as Decipher resources."""

import xml.etree.ElementTree as ET

from app.engines.decipher import compile_decipher
from app.engines.decipher_res import apply_resources, resolve_resources, resources_of
from app.engines.request_check import Survey, labels_for, run_checks
from app.schemas.programming_request import Expectation, RequestCheck, ScriptedAnswer
from app.schemas.questionnaire import Option, ProgrammingSpec, Question, Questionnaire
from app.services.documents import _keep_programmer_fields

DECLINE = Option(code=99, label="Prefer not to answer this question, or not sure which one applies")


def _document(**extra: object) -> Questionnaire:
    def single(qid: str) -> Question:
        return Question(
            id=qid,
            type="single_select",
            text=f"{qid}?",
            options=[Option(code=1, label="Yes"), Option(code=2, label="No"), DECLINE],
        )

    def zip_box(qid: str) -> Question:
        return Question(
            id=qid,
            type="text",
            text=f"{qid} ZIP?",
            programming=ProgrammingSpec(single_line=True, text_format="zip5"),
        )

    return Questionnaire(
        id="res",
        title="Res",
        questions=[single("Q1"), single("Q2"), single("Q3"), zip_box("Z1"), zip_box("Z2")],
        **extra,
    )


def test_repeated_labels_and_errors_become_resources() -> None:
    xml = compile_decipher(_document()).xml
    root = ET.fromstring(xml)
    resources = resources_of(root)
    assert "Prefer not to answer this question, or not sure which one applies" in resources.values()
    assert "Please enter a 5-digit ZIP code." in resources.values()
    # A short answer such as "Yes" is not worth a resource.
    assert "Yes" not in resources.values()
    label = next(key for key, text in resources.items() if text == "Prefer not to answer this question, or not sure which one applies")
    assert xml.count(f"${{res.{label}}}") == 3
    error = next(key for key, text in resources.items() if text.startswith("Please enter a 5"))
    assert xml.count(f"error(res.{error})") == 2
    # Resources come right after the sample sources, before any question.
    tags = [child.tag for child in root]
    assert tags.index("res") < tags.index("radio")


def test_labels_are_stable_and_single_uses_stay_inline() -> None:
    first = compile_decipher(_document()).xml
    assert first == compile_decipher(_document()).xml
    survey = ET.fromstring("<survey><radio label='Q1'><row label='r1'>Once</row></radio></survey>")
    assert apply_resources(survey) == {}


def test_resources_can_be_turned_off_and_the_setting_is_kept() -> None:
    xml = compile_decipher(_document(use_resources=False)).xml
    assert "<res " not in xml and "Prefer not to answer this question, or not sure which one applies</row>" in xml
    earlier = _document(use_resources=False).model_dump(mode="json")
    revised = Questionnaire.model_validate(
        {key: value for key, value in earlier.items() if key != "use_resources"}
    )
    assert _keep_programmer_fields(revised, earlier).use_resources is False
    explicit = _document(use_resources=True)
    assert _keep_programmer_fields(explicit, earlier).use_resources is True


def test_readers_see_the_resource_text() -> None:
    document = _document()
    program = compile_decipher(document)
    root = resolve_resources(ET.fromstring(program.xml))
    texts = ["".join(row.itertext()) for row in root.iter("row")]
    assert "Prefer not to answer this question, or not sure which one applies" in texts and not any("${res" in text for text in texts)
    survey = Survey(program.xml)
    assert any(part.text == "Prefer not to answer this question, or not sure which one applies" for part in survey.questions["Q1"].rows)
    check = RequestCheck(
        name="zip",
        answers=[
            ScriptedAnswer(question="Q1", codes=["1"]),
            ScriptedAnswer(question="Q2", codes=["1"]),
            ScriptedAnswer(question="Q3", codes=["1"]),
            ScriptedAnswer(question="Z1", value="abc"),
        ],
        expect=[Expectation(kind="error", question="Z1", value="5-digit ZIP")],
    )
    result = run_checks(program.xml, [check], labels_for(document, program), set())[0]
    assert result.status == "passed", result.detail
