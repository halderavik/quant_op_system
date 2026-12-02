"""The most common programmer to-dos: false alarms, number lists, specify text, and markets."""

import asyncio

from app.engines.decipher import compile_decipher
from app.engines.logic_qa import run_logic_qa
from app.schemas.expression import Comparison
from app.schemas.questionnaire import (
    DerivedValue,
    DerivedVariable,
    OpenLabel,
    Option,
    OptionCondition,
    Pipe,
    ProgrammingSpec,
    Question,
    Questionnaire,
)
from app.services import programming_spec
from app.services.programming_spec import (
    DerivedPlan,
    PlanBatch,
    _plan_derived,
    _plan_links,
    needs_work,
    spec_issues,
)

YES_NO = [Option(code=1, label="Yes"), Option(code=2, label="No")]


def _doc(questions: list[Question], **extra) -> Questionnaire:
    return Questionnaire(id="t", title="Todo study", questions=questions, **extra)


# ------------------------------------------------------------------ false alarms


def test_screened_bases_and_negated_terminates_are_not_to_dos() -> None:
    document = _doc(
        [
            Question(
                id="S1",
                type="single_select",
                text="Age group?",
                options=YES_NO,
                programmer_notes=["Terminate under 18."],
            ),
            Question(
                id="Q1",
                type="single_select",
                text="Gender?",
                options=YES_NO,
                programmer_notes=[
                    "Base: all qualified respondents. Single answer.",
                    "Monitor the 50/50 quota; do not terminate other gender responses.",
                ],
            ),
            Question(
                id="Q2",
                type="single_select",
                text="Owner?",
                options=YES_NO,
                programmer_notes=["Base: respondents passing S1.", "Do NOT terminate non-owners."],
            ),
            Question(
                id="Q3",
                type="single_select",
                text="Brand?",
                options=YES_NO,
                programmer_notes=["Base: owners only (ask if Q2=1)."],
            ),
        ],
        derived_variables=[
            DerivedVariable(
                id="HV_AGE",
                definition="Under 18 TERMINATE",
                after="S1",
                values=[
                    DerivedValue(
                        code=1,
                        label="Under 18",
                        terminate=True,
                        when=Comparison(op="eq", ref="S1", value=2),
                    )
                ],
            )
        ],
    )

    problems = spec_issues(document)

    # Reason: S1's terminate is carried out by the derived age group; Q1 and Q2 need no
    # logic; Q3's written base is still missing.
    assert set(problems) == {"Q3"}


def test_notes_that_need_no_programming_are_dropped() -> None:
    kept = needs_work(
        [
            "Must have an answer for each row to continue.",
            "Require one response for every displayed row.",
            "Do not preselect.",
            "END OF SURVEY",
            "FORCED EXPOSURE SECTION END",
            "Code first-mentioned and total unaided awareness after fieldwork; retain verbatims.",
            "Distinguish aware and unaware non-considerers in analysis using Q2.",
            "Show 10 brands per page.",
        ]
    )

    assert kept == ["Show 10 brands per page."]


# ------------------------------------------------------------------ number lists


def _allocation() -> Question:
    return Question(
        id="S9",
        type="allocation",
        text="Share of print and digital?",
        options=[Option(code=1, label="Print"), Option(code=2, label="Digital")],
        programming=ProgrammingSpec(total=100),
    )


def _share_variable(row: int) -> DerivedVariable:
    return DerivedVariable(
        id="HV_PD",
        definition="Print reader at 51% print or more",
        after="S9",
        values=[
            DerivedValue(
                code=1, label="Print", when=Comparison(op="gte", ref="S9", row=row, value=51)
            )
        ],
    )


def test_a_number_list_row_compares_a_typed_number() -> None:
    document = _doc([_allocation()], derived_variables=[_share_variable(1)])

    assert spec_issues(document) == {}
    assert "if S9.r1.ival &gt;= 51:" in compile_decipher(document).xml
    bad = spec_issues(_doc([_allocation()], derived_variables=[_share_variable(7)]))
    assert bad["HV_PD"][0] == (
        "HV_PD value 1 applies when S9 row 7 is at least 51, but S9 has no row 7. Use one of: 1, 2."
    )


def test_derived_variables_with_problems_are_planned_again(monkeypatch) -> None:
    prompts: list[str] = []

    async def fake_run(settings, prompt, session_id):
        prompts.append(prompt)
        return PlanBatch(
            derived=[
                DerivedPlan(
                    id="HV_PD",
                    after="S9",
                    values=_share_variable(1).values,
                )
            ]
        )

    monkeypatch.setattr(programming_spec, "_run", fake_run)
    document = _doc([_allocation()], derived_variables=[_share_variable(7)])
    problems = spec_issues(document)

    redone = asyncio.run(_plan_derived(None, document, "s", asyncio.Semaphore(2), problems))

    assert "S9 has no row 7" in prompts[0] and "row the row code" in prompts[0]
    assert redone.derived_variables[0].values[0].when.row == 1
    assert spec_issues(redone) == {}


# ------------------------------------------------------------------ specify text


def _brands() -> list[Option]:
    return [
        Option(code=1, label="BrewCo"),
        Option(code=98, label="Other (specify)", open_text=True),
    ]


def test_specify_text_is_piped_labelled_and_may_be_optional() -> None:
    document = _doc(
        [
            Question(
                id="Q3",
                type="single_select",
                text="Which brand?",
                options=_brands(),
                programming=ProgrammingSpec(open_optional=[98]),
            ),
            Question(
                id="Q5",
                type="single_select",
                text="How do you rate [OTHER BRAND]?",
                options=YES_NO,
                programming=ProgrammingSpec(
                    pipes=[
                        Pipe.model_validate({"placeholder": "[OTHER BRAND]", "source": "Q3r98oe"})
                    ]
                ),
            ),
            Question(
                id="Q6",
                type="multi_select",
                text="Which do you use?",
                options=_brands(),
                programming=ProgrammingSpec(
                    open_labels=[OpenLabel(code=98, source="Q3", source_code=98)]
                ),
            ),
        ]
    )

    xml = compile_decipher(document).xml

    assert spec_issues(document) == {}
    assert document.questions[1].programming.pipes[0].source == "Q3"
    assert "<title>How do you rate ${Q3.r98.open}?</title>" in xml
    assert 'openOptional="1"' in xml.split('label="Q5"')[0]
    assert '${Q3.r98.open if Q3.r98.open else "Other (specify)"}' in xml


def test_a_pipe_from_a_code_the_source_lacks_is_a_problem() -> None:
    document = _doc(
        [
            Question(id="Q3", type="single_select", text="Brand?", options=_brands()),
            Question(
                id="Q5",
                type="single_select",
                text="Rate [OTHER BRAND]",
                options=YES_NO,
                programming=ProgrammingSpec(
                    pipes=[Pipe(placeholder="[OTHER BRAND]", source="Q3", option=97)]
                ),
            ),
        ]
    )

    assert spec_issues(document)["Q5"] == [
        "Q5 pipes the specify text of Q3 code 97, but Q3 has no code 97."
    ]


# ------------------------------------------------------------------ markets from the link


def _market() -> DerivedVariable:
    return DerivedVariable(
        id="HV_COUNTRY",
        label="Market",
        definition="Market from the survey link",
        link_variable="country",
        values=[
            DerivedValue(code=1, label="US", link_values=["US"]),
            DerivedValue(code=2, label="Japan", link_values=["JP"]),
            DerivedValue(code=3, label="DE/AT", link_values=["DE", "AT"]),
        ],
    )


def test_a_market_from_the_link_drives_bases_and_options() -> None:
    document = _doc(
        [
            Question(
                id="S10",
                type="single_select",
                text="Manga?",
                options=YES_NO,
                display_if=Comparison(op="eq", ref="HV_COUNTRY", value=2),
            ),
            Question(
                id="CAT7",
                type="multi_select",
                text="Where?",
                options=[Option(code=1, label="Amazon"), Option(code=3, label="NOOK")],
                programming=ProgrammingSpec(
                    option_conditions=[
                        OptionCondition(code=3, when=Comparison(op="eq", ref="HV_COUNTRY", value=1))
                    ]
                ),
            ),
        ],
        derived_variables=[_market()],
    )

    program = compile_decipher(document)
    xml = program.xml

    assert program.validation_status == "passed" and spec_issues(document) == {}
    assert '<var name="country" />' in xml
    # Reason: the exec sits inside the hidden question, and a page break follows it,
    # or Decipher rejects the reference (checked on a live test survey).
    hidden = xml.split('<radio label="HV_COUNTRY"')[1].split("</radio>")[0]
    assert "elif str(country or '').strip().upper() in ('DE', 'AT',):" in hidden
    after = xml.split('<radio label="HV_COUNTRY"')[1].split("</radio>")[1]
    assert after.lstrip().startswith("<suspend />")
    assert 'cond="HV_COUNTRY.r2"' in xml and '<row label="r3" cond="HV_COUNTRY.r1">' in xml
    result = run_logic_qa(document, xml, [item.model_dump() for item in program.items], 120)
    assert result["agreement"] == 100.0


def test_market_tags_ask_for_a_market_variable(monkeypatch) -> None:
    prompts: list[str] = []

    async def fake_run(settings, prompt, session_id):
        prompts.append(prompt)
        market = _market()
        return PlanBatch(
            derived=[
                DerivedPlan(
                    id=market.id,
                    label=market.label,
                    definition=market.definition,
                    link_variable="country",
                    values=market.values,
                )
            ]
        )

    monkeypatch.setattr(programming_spec, "_run", fake_run)
    tagged = _doc(
        [
            Question(
                id="CAT7",
                type="multi_select",
                text="Where?",
                options=[Option(code=1, label="Amazon"), Option(code=3, label="NOOK [US]")],
            )
        ]
    )
    plain = _doc([Question(id="Q1", type="single_select", text="Like?", options=YES_NO)])

    planned = asyncio.run(_plan_links(None, tagged, "s", asyncio.Semaphore(2), lambda _: None))
    untouched = asyncio.run(_plan_links(None, plain, "s", asyncio.Semaphore(2), lambda _: None))

    assert len(prompts) == 1 and "CAT7: NOOK [US]" in prompts[0]
    assert planned.derived_variables[0].link_variable == "country"
    assert untouched.derived_variables == []


def test_planning_derived_variables_keeps_the_link_market(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_run(settings, prompt, session_id):
        calls.append(prompt)
        return PlanBatch()

    monkeypatch.setattr(programming_spec, "_run", fake_run)
    document = _doc(
        [Question(id="Q1", type="single_select", text="Like?", options=YES_NO)],
        derived_variables=[_market()],
    )

    planned = asyncio.run(_plan_derived(None, document, "s", asyncio.Semaphore(2)))

    assert calls == []
    assert planned.derived_variables[0].values[2].link_values == ["DE", "AT"]


def test_the_reviewer_skips_exercises(monkeypatch) -> None:
    from app.services import program_review

    seen: list[str] = []

    async def fake_run(settings, prompt, session_id):
        seen.append(prompt)
        return program_review.ReviewBatch()

    monkeypatch.setattr(program_review, "_run", fake_run)
    document = _doc(
        [
            Question(id="Q10", type="maxdiff", text="Most and least?", options=YES_NO),
            Question(id="Q20", type="conjoint", text="Which would you buy?", options=YES_NO),
        ]
    )

    findings = asyncio.run(
        program_review.review(None, document, "<survey/>", "s", asyncio.Semaphore(2))
    )

    assert findings == {} and seen == []


def test_a_market_tag_on_one_option_does_not_limit_the_question() -> None:
    us_only = Comparison(op="eq", ref="HV_COUNTRY", value=1)
    question = Question(
        id="Q7",
        type="multi_select",
        text="Where do you buy pods?",
        options=[Option(code=1, label="Supermarket"), Option(code=3, label="Target")],
        programmer_notes=["[US ONLY]", "Option 3 shown in the US only."],
        display_if=us_only,
        programming=ProgrammingSpec(option_conditions=[OptionCondition(code=3, when=us_only)]),
    )
    document = _doc([question], derived_variables=[_market()])

    problems = spec_issues(document)
    settled = programming_spec.settle(document)

    assert "the same market its option 3 is limited to" in problems["Q7"][0]
    assert settled.questions[0].display_if is None
    assert settled.questions[0].programming.option_conditions[0].when == us_only
