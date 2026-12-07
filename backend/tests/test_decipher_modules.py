"""Decipher modules: autosuggest boxes over long lists, and ZIP-style lookup tables."""

import xml.etree.ElementTree as ET

from app.engines.decipher import compile_decipher
from app.engines.decipher_modules import (
    AUTOSUGGEST,
    AUTOSUGGEST_URI,
    LONG_LIST,
    lookup_data,
    normal_key,
    read_table,
)
from app.engines.request_check import Labels, Survey, walk
from app.schemas.expression import Comparison
from app.schemas.programming_request import ScriptedAnswer
from app.schemas.questionnaire import (
    DerivedValue,
    LookupTable,
    Option,
    ProgrammingSpec,
    Question,
    Questionnaire,
)
from app.services.live_respondent import autosuggest_answer, is_autosuggest

CARS = [Option(code=i, label=f"Car model {i}") for i in range(1, 6)] + [
    Option(code=98, label="Other (specify)", open_text=True)
]
ZIP = Question(
    id="QZIP",
    type="text",
    text="ZIP code?",
    programming=ProgrammingSpec(text_format="zip5"),
)
REGION = LookupTable(
    id="hREGION",
    label="Region",
    question="QZIP",
    digits=5,
    values=[DerivedValue(code=1, label="Northeast"), DerivedValue(code=2, label="West")],
    table={"10001": "1", "94105": "2", " 02134 ": "1"},
)


def _car(kind: str = "single_select", **spec: object) -> Question:
    return Question(
        id="QCAR",
        type=kind,
        text="Which car do you drive?",
        options=CARS,
        programming=ProgrammingSpec(autosuggest=True, **spec),
    )


def _program(questions: list[Question], **extra: object):
    document = Questionnaire(id="m", title="M", use_resources=False, questions=questions, **extra)
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
    return program, ET.fromstring(program.xml.split("?>", 1)[1])


def _node(root: ET.Element, label: str) -> ET.Element:
    return next(e for e in root.iter() if e.get("label") == label and e.tag != "exec")


def test_a_long_list_becomes_an_autosuggest_box_with_its_answer_file() -> None:
    program, root = _program([_car()])
    node = _node(root, "QCAR")
    assert node.tag == "text" and node.get("uses") == AUTOSUGGEST
    assert node.get(f"{{{AUTOSUGGEST_URI}}}filename") == "QCAR_list.dat"
    assert [col.get("label") for col in node.findall("col")] == ["c1", "c2"]
    assert node.find("row") is None and node.find("title").text == "Which car do you drive?"
    rows = read_table(program.data_files["QCAR_list.dat"])
    assert rows[0] == {"uniquekey": "1", "answerkey": "Car model 1"}
    assert len(rows) == 5  # the Other (specify) answer is not suggested
    assert any("not suggested" in warning for warning in program.warnings)
    assert 'autosuggest:filename="QCAR_list.dat"' in program.xml


def test_a_multiple_choice_list_gets_several_boxes_and_a_check() -> None:
    program, root = _program([_car("multi_select", max_choices=3)])
    node = _node(root, "QCAR")
    assert [row.get("label") for row in node.findall("row")] == ["r1", "r2", "r3"]
    assert node.get("optional") == "1" and "Please provide an answer" in node.find("validate").text


def test_a_list_the_survey_uses_stays_a_list() -> None:
    follow = Question(
        id="Q2",
        type="text",
        text="Why that car?",
        display_if=Comparison(ref="QCAR", op="eq", value=1),
    )
    program, root = _program([_car(), follow])
    assert _node(root, "QCAR").tag == "radio"
    assert "QCAR_list.dat" not in program.data_files
    assert any("stays a list" in warning for warning in program.warnings)


def test_autosuggest_on_a_question_without_a_list_and_long_list_hints() -> None:
    grid = Question(
        id="QG",
        type="numeric",
        text="How many?",
        programming=ProgrammingSpec(autosuggest=True),
    )
    program, root = _program([grid])
    assert _node(root, "QG").tag == "number"
    assert any("autosuggest fits" in warning for warning in program.warnings)
    many = [Option(code=i, label=f"Brand {i}") for i in range(1, LONG_LIST + 2)]
    brands = Question(id="QB", type="single_select", text="Brand?", options=many)
    program, _ = _program([brands])
    assert any("consider an autosuggest box" in warning for warning in program.warnings)


def test_the_runner_types_an_answer_from_the_list() -> None:
    program, _ = _program([_car()])
    survey = Survey(program.xml, program.data_files)
    question = survey.questions["QCAR"]
    assert is_autosuggest(question)
    assert autosuggest_answer(survey, question, None, None) == "Car model 1"
    scripted = ScriptedAnswer(question="QCAR", value="Car model 4")
    assert autosuggest_answer(survey, question, scripted, None) == "Car model 4"


def test_a_lookup_is_a_hidden_variable_read_from_its_file() -> None:
    program, root = _program([ZIP], lookups=[REGION])
    node = _node(root, "hREGION")
    assert node.tag == "radio" and "execute" in node.get("where")
    init = [e.text for e in root.iter("exec") if e.get("when") == "init"]
    assert any('File("lookup_hregion.dat", "key")' in (text or "") for text in init)
    rows = read_table(program.data_files["lookup_hregion.dat"])
    assert {row["key"]: row["index"] for row in rows} == {"10001": "0", "94105": "1", "02134": "0"}


def test_the_walker_simulates_the_lookup_so_quotas_can_use_it() -> None:
    program, _ = _program([ZIP], lookups=[REGION])
    survey = Survey(program.xml, program.data_files)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    for typed, region in (("94105", "r2"), ("02134", "r1"), ("99999", None)):
        answers = {"QZIP": ScriptedAnswer(question="QZIP", value=typed)}
        run = walk(survey, answers, labels, 1, set())
        assert run.completed and not run.unsimulated, run.unsimulated
        assert run.state.get("hREGION") is None or run.state["hREGION"].single == region
        if region:
            assert run.state["hREGION"].single == region
    # Without the file the walker says it cannot simulate the lookup, rather than guess.
    blind = walk(Survey(program.xml), answers, labels, 1, set())
    assert blind.unsimulated


def test_a_lookup_that_cannot_be_built_is_a_warning() -> None:
    wrong = REGION.model_copy(update={"table": {"10001": "7"}})
    program, root = _program([ZIP], lookups=[wrong])
    assert "lookup_hregion.dat" not in program.data_files
    assert any("codes that are not its values" in warning for warning in program.warnings)
    assert normal_key(" sw1a 1aa ", None) == "SW1A1AA" and normal_key("10001-1234", 5) == "10001"
    assert lookup_data(REGION).splitlines()[0] == "key\tcode\tindex"


def test_autosuggest_and_lookups_through_the_routes(client) -> None:
    from tests.conftest import create_project
    from tests.test_decipher_launch import _decipher_content

    document = Questionnaire(
        id="m",
        title="M",
        use_resources=False,
        questions=[_car().model_copy(update={"programming": None}), ZIP],
    )
    pid = create_project(client)["id"]
    client.post(f"/api/projects/{pid}/questionnaires", json=document.model_dump(mode="json"))
    client.post(f"/api/projects/{pid}/questionnaires/decipher")
    state = client.get(f"/api/projects/{pid}/decipher/modules").json()
    assert [item["id"] for item in state["lists"]] == ["QCAR"]
    assert [item["id"] for item in state["typed"]] == ["QZIP"]
    turned = client.put(
        f"/api/projects/{pid}/decipher/modules/autosuggest", json={"question": "QCAR", "on": True}
    )
    assert turned.status_code == 200, turned.text
    assert turned.json()["lists"][0]["autosuggest"] is True
    table = "zip,region\n10001,Northeast\n94105,West\n02134,Northeast\n"
    added = client.post(
        f"/api/projects/{pid}/decipher/lookups",
        data={"name": "hREGION", "label": "Region", "question": "QZIP", "digits": "5"},
        files={"file": ("zips.csv", table.encode(), "text/csv")},
    )
    assert added.status_code == 200, added.text
    [lookup] = added.json()["lookups"]
    assert lookup["values"] == ["Northeast", "West"] and lookup["rows"] == 3
    content = _decipher_content(client, pid)
    assert set(content["data_files"]) == {"QCAR_list.dat", "lookup_hregion.dat"}
    clash = client.post(
        f"/api/projects/{pid}/decipher/lookups",
        data={"name": "QCAR", "question": "QZIP"},
        files={"file": ("zips.csv", table.encode(), "text/csv")},
    )
    assert clash.status_code == 400
    conflict = client.post(
        f"/api/projects/{pid}/decipher/lookups",
        data={"name": "hR2", "question": "QZIP"},
        files={"file": ("zips.csv", b"zip,region\n10001,A\n10001,B\n", "text/csv")},
    )
    assert (
        conflict.status_code == 400
        and "two different values" in conflict.json()["error"]["message"]
    )
    saved = client.post(
        f"/api/projects/{pid}/questionnaires",
        json=document.model_dump(
            mode="json", exclude={"lookups", "languages", "translations", "use_resources"}
        ),
    )
    assert saved.status_code == 200, saved.text
    assert [
        item["id"] for item in client.get(f"/api/projects/{pid}/decipher/modules").json()["lookups"]
    ] == ["hREGION"]
    removed = client.delete(f"/api/projects/{pid}/decipher/lookups/hREGION")
    assert removed.status_code == 200 and removed.json()["lookups"] == []
