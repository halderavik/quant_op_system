"""MaxDiff and conjoint in the logic test, synthetic data and the studio preview."""

from collections import Counter

from fastapi.testclient import TestClient

from app.engines.choice_design import generate_conjoint, generate_maxdiff
from app.engines.decipher import compile_decipher
from app.engines.decipher_preview import step_preview
from app.engines.logic_qa import run_logic_qa
from app.engines.synthetic_sim import simulate
from app.engines.synthetic_spss import build_frame, check_file, write_sav
from app.engines.synthetic_survey import parse_survey
from app.main import create_app
from app.schemas.choice import ChoiceAttribute, ChoiceSetup
from app.schemas.expression import Comparison
from app.schemas.preview import PreviewAnswer
from app.schemas.questionnaire import Option, ProgrammingSpec, Question, Questionnaire
from tests.conftest import create_project
from tests.test_decipher_launch import _settings

CODES = [10, 20, 30, 40, 50]
ATTRIBUTES = [
    ChoiceAttribute(name="Brand", levels=["BrewCo", "Kaffina", "Cuppa"]),
    ChoiceAttribute(name="Price", levels=["$99", "$149"]),
]


def _document(none_option: bool = True) -> Questionnaire:
    return Questionnaire(
        id="c",
        title="Choice checks",
        questions=[
            Question(
                id="S1",
                type="single_select",
                text="Do you drink coffee?",
                options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
            ),
            Question(
                id="Q10",
                type="maxdiff",
                text="Most and least important?",
                options=[Option(code=code, label=f"Item {code}") for code in CODES],
                display_if=Comparison(ref="S1", op="eq", value=1),
            ),
            Question(
                id="Q20",
                type="conjoint",
                text="Which would you buy?",
                programming=ProgrammingSpec(
                    choice=ChoiceSetup(attributes=ATTRIBUTES, none_option=none_option, per_task=2)
                ),
            ),
        ],
    )


def _designs(seed: int = 1) -> dict:
    return {
        "Q10": generate_maxdiff("Q10", CODES, [f"Item {c}" for c in CODES], 3, 2, 2, seed=seed),
        "Q20": generate_conjoint("Q20", ATTRIBUTES, 2, 2, 2, none_option=True, seed=seed),
    }


def _programmed() -> tuple[Questionnaire, dict, str, list[dict]]:
    document, designs = _document(), _designs()
    program = compile_decipher(document, designs)
    return document, designs, program.xml, [item.model_dump() for item in program.items]


# ------------------------------------------------------------------ the logic test


def test_the_logic_test_checks_every_version_and_task_and_the_exercise_bases() -> None:
    document, designs, xml, items = _programmed()

    result = run_logic_qa(document, xml, items, 200, designs=designs)

    assert result["issues"] == [] and result["agreement"] == 100.0
    counts = {row["question_id"]: (row["expected"], row["xml"]) for row in result["questions"]}
    # Reason: Q10 is asked only of coffee drinkers; Q20 of everyone.
    assert counts["Q10"][0] == counts["Q10"][1] < 200 and counts["Q20"] == (200, 200)


def test_the_logic_test_finds_a_design_changed_after_programming() -> None:
    document, _, xml, items = _programmed()

    result = run_logic_qa(document, xml, items, 50, designs=_designs(seed=9))

    kinds = {(issue["question_id"], issue["kind"]) for issue in result["issues"]}
    assert ("Q10", "design_differs") in kinds and ("Q20", "design_differs") in kinds
    issue = next(i for i in result["issues"] if i["kind"] == "design_differs")
    assert "Program the survey again" in issue["message"] and issue["examples"]


def test_the_logic_test_finds_xml_that_breaks_the_design() -> None:
    document, designs, xml, items = _programmed()
    # Reason: XML programmed before the fixes: no order exec, no row values.
    broken = xml.replace(' shuffle="rows"', "")
    start = broken.index("<exec>Q10_order(")
    broken = broken[:start] + broken[broken.index("</exec>", start) + len("</exec>") :]
    for code in CODES:
        broken = broken.replace(f' value="{code}"', "")

    result = run_logic_qa(document, broken, items, 50, designs=designs)
    issues = {issue["kind"]: issue for issue in result["issues"]}
    none = run_logic_qa(_document(none_option=False), xml, items, 50, designs=designs)

    assert "another order" in issues["task_items"]["message"]
    assert issues["task_items"]["examples"][0].keys() == {"version", "task", "design", "XML shows"}
    assert issues["stored_codes"]["examples"][0] == {"item": "10", "stored as": "1"}
    assert [i["kind"] for i in none["issues"]] == ["none_option"]


def test_the_logic_test_reports_exercises_it_cannot_check() -> None:
    document, designs = _document(), _designs()
    without = compile_decipher(document)

    missing = run_logic_qa(
        document, without.xml, [i.model_dump() for i in without.items], 50, designs=designs
    )
    no_design = run_logic_qa(document, without.xml, [i.model_dump() for i in without.items], 50)

    # Reason: the questions are also missing from the XML, so the base check flags them too.
    assert "exercise_missing" in {i["kind"] for i in missing["issues"]}
    assert not [i for i in no_design["issues"] if i["kind"] == "exercise_missing"]
    assert any("Q10 has no design yet" in warning for warning in no_design["warnings"])


def test_the_logic_test_route_reads_the_stored_designs(tmp_path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        project = create_project(client)
        client.post(
            f"/api/projects/{project['id']}/questionnaires",
            json=_document().model_dump(mode="json"),
        )
        client.post(f"/api/projects/{project['id']}/questionnaires/decipher")
        for question in ("Q10", "Q20"):
            client.post(
                f"/api/projects/{project['id']}/choice-designs/{question}/generate",
                json={"seed": 3},
            )
        result = client.post(f"/api/projects/{project['id']}/decipher/qa", json={"respondents": 50})

    assert result.status_code == 200, result.text
    assert result.json()["issues"] == []
    assert not [w for w in result.json()["warnings"] if "checked against itself" in w]


# ------------------------------------------------------------------ synthetic data


def test_synthetic_data_answers_each_task_as_decipher_stores_it() -> None:
    _, designs, xml, items = _programmed()
    specs = parse_survey(xml, items)

    simulation = simulate(specs, [], [], {}, 300, 5)
    frame, meta = build_frame(specs, simulation)
    checks, _ = check_file(write_sav(frame, meta), frame, specs, simulation, 300)

    by_label = {spec.label: spec for spec in specs}
    assert by_label["Q10_1"].kind == "maxdiff"
    assert by_label["Q10_1"].names == ["Q10_1best", "Q10_1worst"]
    assert [row.code for row in by_label["Q20_1"].rows] == ["1", "2", "99"]
    versions: Counter = Counter()
    for person in simulation.respondents:
        version = person.values.get("vQ10")
        if version is None:
            continue
        versions[version] += 1
        for task in (1, 2):
            shown = designs["Q10"].rows[(version - 1) * 2 + task - 1][2:]
            best, worst = person.values[f"Q10_{task}best"], person.values[f"Q10_{task}worst"]
            assert best != worst and best in shown and worst in shown
    assert set(versions) == {1, 2}
    assert meta["values"]["Q10_1best"] == {code: f"Item {code}" for code in CODES}
    assert all(check.status == "passed" for check in checks), checks
    assert "best_differs_from_worst" in {check.id for check in checks}


# ------------------------------------------------------------------ the studio preview


def test_the_preview_shows_each_task_of_version_one() -> None:
    _, designs, xml, _ = _programmed()
    screens = []
    answers: dict[str, PreviewAnswer] = {}
    label = None
    while True:
        screen = step_preview(xml, answers, label)
        if screen.status != "question":
            break
        screens.append(screen)
        label = screen.label
        answers[label] = (
            PreviewAnswer(cells={screen.rows[0].label: "best", screen.rows[1].label: "worst"})
            if screen.cols
            else PreviewAnswer(rows=[screen.rows[0].label])
        )

    assert [s.label for s in screens] == ["S1", "Q10_1", "Q10_2", "Q20_1", "Q20_2"]
    first = designs["Q10"].rows[0][2:]
    assert [row.label for row in screens[1].rows] == [f"r{code}" for code in first]
    concept = designs["Q20"].rows[0][3:]
    assert screens[3].rows[0].text == (
        f"Brand: {ATTRIBUTES[0].levels[concept[0] - 1]}; "
        f"Price: {ATTRIBUTES[1].levels[concept[1] - 1]}"
    )
    assert screens[3].rows[-1].label == "none"
    assert "design version 1 of 2" in (screens[1].warning or "")
