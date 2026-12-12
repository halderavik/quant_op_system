"""Loops in the offline walker: one copy of the body per item, as Decipher runs it."""

from app.engines.request_check import Labels, Survey, run_checks, walk
from app.schemas.programming_request import Expectation, RequestCheck, ScriptedAnswer

LOOP = """<survey name="t" alt="t" compat="153">
<checkbox label="Q3" atleast="1"><title>Which brands do you buy?</title>
  <row label="r1">Alpha</row><row label="r2">Beta &amp; Co</row><row label="r3">Gamma</row></checkbox>
<suspend/>
<loop label="L1" vars="brand"{shuffle}>
  <title>Brand loop</title>
  <block label="BLK_L1">
    <radio label="Q4_[loopvar: label]"><title>How often do you buy [loopvar: brand]?</title>
      <row label="r1">Often</row><row label="r2">Rarely</row></radio>
    <term label="T_Q4_[loopvar: label]" cond="Q4_[loopvar: label].r2 and Q3.r[loopvar: label]">Rare</term>
    <suspend/>
  </block>
  <looprow label="1" cond="Q3.r1"><loopvar name="brand">Alpha</loopvar></looprow>
  <looprow label="2" cond="Q3.r2"><loopvar name="brand">Beta &amp; Co</loopvar></looprow>
  <looprow label="3" cond="Q3.r3"><loopvar name="brand">Gamma</loopvar></looprow>
</loop>
<radio label="Q9"><title>Done?</title><row label="r1">Yes</row></radio>
</survey>"""


def _walk(answers: dict[str, ScriptedAnswer], seed: int = 1, shuffle: str = ""):
    survey = Survey(LOOP.replace("{shuffle}", shuffle))
    labels = Labels({label: label for label in survey.questions}, {}, {})
    return survey, walk(survey, answers, labels, seed, set())


def _pick(question: str, *codes: str) -> ScriptedAnswer:
    return ScriptedAnswer(question=question, codes=list(codes))


def test_a_loop_asks_one_copy_per_item_chosen_earlier() -> None:
    survey, run = _walk({"Q3": _pick("Q3", "r1", "r3"), "Q4_[loopvar: label]": _pick("Q4", "r1")})
    assert run.completed and not run.unsimulated
    assert run.asked == ["Q3", "Q4_1", "Q4_3", "Q9"]
    assert run.shown["Q4_3"].title == "How often do you buy Gamma?"
    assert survey.questions["Q4_2"].loop_base == "Q4_[loopvar: label]"
    _, run = _walk({"Q3": _pick("Q3", "r2"), "Q4_[loopvar: label]": _pick("Q4", "r1")})
    assert run.shown["Q4_2"].title == "How often do you buy Beta & Co?"


def test_a_copy_answer_overrides_the_loop_answer_and_can_terminate() -> None:
    answers = {
        "Q3": _pick("Q3", "r1", "r3"),
        "Q4_[loopvar: label]": _pick("Q4", "r1"),
        "Q4_3": _pick("Q4_3", "r2"),
    }
    _, run = _walk(answers)
    assert run.terminated == "T_Q4_3" and run.terminated_after == "Q4_3"
    assert run.state["Q4_1"].single == "r1"


def test_a_randomized_loop_varies_the_order_per_respondent() -> None:
    answers = {"Q3": _pick("Q3", "r1", "r2", "r3"), "Q4_[loopvar: label]": _pick("Q4", "r1")}
    orders = {
        tuple(_walk(answers, seed, ' randomizeChildren="1"')[1].asked[1:4]) for seed in range(12)
    }
    assert len(orders) > 1
    assert all(sorted(order) == ["Q4_1", "Q4_2", "Q4_3"] for order in orders)


def test_checks_on_loop_copies_are_simulated() -> None:
    survey = Survey(LOOP.replace("{shuffle}", ""))
    labels = Labels({label: label for label in survey.questions}, {}, {})
    check = RequestCheck(
        name="only chosen brands loop",
        answers=[_pick("Q3", "r3"), _pick("Q4_[loopvar: label]", "r1")],
        expect=[
            Expectation(kind="asked", question="Q4_3"),
            Expectation(kind="not_asked", question="Q4_1"),
            Expectation(kind="text", question="Q4_3", value="Gamma"),
            Expectation(kind="completed"),
        ],
    )
    (result,) = run_checks(LOOP.replace("{shuffle}", ""), [check], labels, set())
    assert result.status == "passed", result.detail


def test_a_terminate_in_a_loop_gets_a_label_per_pass() -> None:
    """Decipher rejects a looped terminate whose label is the same in every pass."""
    from app.engines.decipher import compile_decipher
    from app.schemas.expression import Comparison
    from app.schemas.questionnaire import LoopSpec, Option, ProgrammingSpec, Question, Questionnaire

    brands = [Option(code=1, label="Alpha"), Option(code=2, label="Beta")]
    q3 = Question(id="Q3", type="multi_select", text="Brands?", options=brands)
    rate = [Option(code=1, label="Good"), Option(code=2, label="Never", terminate=True)]
    q4 = Question(
        id="Q4",
        type="single_select",
        text="Rate [B]",
        options=rate,
        programming=ProgrammingSpec(loop=LoopSpec(source="Q3", placeholder="[B]")),
        display_if=Comparison(ref="Q3", op="answered"),
    )
    program = compile_decipher(
        Questionnaire(id="t", title="T", use_resources=False, questions=[q3, q4])
    )
    terms = [e.get("label") for e in Survey(program.xml).root.iter("term")]
    assert any(label.endswith("_[loopvar: label]") for label in terms), terms
    survey = Survey(program.xml)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    run = walk(
        survey,
        {"Q3": _pick("Q3", "r1", "r2"), "Q4_[loopvar: label]": _pick("Q4", "r2")},
        labels,
        1,
        set(),
    )
    assert run.terminated.endswith("_1") and run.asked == ["Q3", "Q4_1"]
