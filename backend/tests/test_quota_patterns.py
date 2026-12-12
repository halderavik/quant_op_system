"""Least fill, device quotas and quota-file selections, as proven on Decipher for P#16126."""

from app.engines.decipher import compile_decipher
from app.engines.quota_file import parse_quota_file
from app.engines.request_check import Labels, Survey, walk
from app.schemas.decipher import QuotaSheet
from app.schemas.expression import Comparison
from app.schemas.programming_request import ScriptedAnswer
from app.schemas.questionnaire import (
    DerivedValue,
    DerivedVariable,
    Option,
    Question,
    Questionnaire,
)
from app.services.project_package import attach_quota_file


def _bought(code: int) -> Comparison:
    return Comparison(op="eq", ref="Q1", value=code)


def _survey(*variables: DerivedVariable) -> Questionnaire:
    return Questionnaire(
        id="q",
        title="Categories",
        questions=[
            Question(
                id="Q1",
                type="multi_select",
                text="Which do you buy?",
                options=[
                    Option(code=1, label="Coffee"),
                    Option(code=2, label="Tea"),
                    Option(code=3, label="Juice"),
                ],
            ),
            Question(id="Q2", type="text", text="Why?"),
        ],
        derived_variables=list(variables),
    )


_CATEGORY = DerivedVariable(
    id="hCAT",
    label="Category",
    definition="Two bought categories by least fill.",
    multiple=True,
    pick=2,
    after="Q1",
    assign="least_fill",
    values=[
        DerivedValue(code=1, label="Coffee", when=_bought(1)),
        DerivedValue(code=2, label="Tea", when=_bought(2)),
        DerivedValue(code=3, label="Juice", when=_bought(3)),
    ],
)


def test_least_fill_picks_n_of_the_eligible_values() -> None:
    """#cells:N, a cell per value open to those who may get it, and a guarded call."""
    program = compile_decipher(_survey(_CATEGORY))
    assert program.validation_status != "failed", program.issues
    sheets = {sheet.name: sheet.rows for sheet in program.quota_sheets}
    assert sheets["defines"] == [
        ["hCAT_1", "Q1.r1", "Coffee"],
        ["hCAT_2", "Q1.r2", "Tea"],
        ["hCAT_3", "Q1.r3", "Juice"],
    ]
    assert sheets["Assign_hCAT"][0] == ["#cells:2 = Category"]
    xml = program.xml
    # Reason: a table with no open cell screens the respondent out, so the call needs one.
    assert (
        '<quota label="quota_Assign_hCAT" sheet="Assign_hCAT" '
        'cond="((Q1.r1) or (Q1.r2) or (Q1.r3))" />\n  <suspend />' in xml
    )
    assert "hCAT.r2.val = 1 if '/Assign_hCAT/hCAT_2' in p.markers else 0" in xml
    assert "hasMarker" not in xml


def test_the_walker_draws_least_fill_cells_from_the_open_ones() -> None:
    """Offline, the respondent gets N open cells at random, and the hidden variable follows."""
    program = compile_decipher(_survey(_CATEGORY))
    survey = Survey(program.xml, program.data_files, program.quota_sheets)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    seen: set[frozenset[str]] = set()
    for seed in range(12):
        answers = {"Q1": ScriptedAnswer(question="Q1", codes=["1", "3"])}
        run = walk(survey, answers, labels, seed, set())
        assert run.completed and not run.unsimulated, run.unsimulated
        picked = frozenset(run.state["hCAT"].multi)
        assert picked == {"r1", "r3"}
        seen.add(picked)
    for seed in range(12):
        answers = {"Q1": ScriptedAnswer(question="Q1", codes=["1", "2", "3"])}
        run = walk(survey, answers, labels, seed, set())
        seen.add(frozenset(run.state["hCAT"].multi))
        assert len(run.state["hCAT"].multi) == 2
    assert len(seen) > 2


def test_random_pick_n_respects_who_may_get_each_value() -> None:
    random_pick = _CATEGORY.model_copy(update={"assign": "random"})
    program = compile_decipher(_survey(random_pick))
    assert "random.sample(choices, min(2, len(choices)))" in program.xml
    survey = Survey(program.xml, program.data_files)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    answers = {"Q1": ScriptedAnswer(question="Q1", codes=["2"])}
    run = walk(survey, answers, labels, 3, set())
    assert run.completed and not run.unsimulated, run.unsimulated
    assert run.state["hCAT"].multi == {"r2"}


_DEVICE = DerivedVariable(
    id="hDEVICE",
    label="Device",
    definition="Device",
    device=True,
    values=[
        DerivedValue(code=1, label="Mobile"),
        DerivedValue(code=2, label="Desktop"),
        DerivedValue(code=3, label="Tablet"),
    ],
)


def test_a_device_variable_reads_deciphers_device() -> None:
    program = compile_decipher(_survey(_DEVICE))
    xml = program.xml
    assert (
        "if device.smartphone:\n    hDEVICE.val = hDEVICE.r1.index\n"
        "elif device.tablet:\n    hDEVICE.val = hDEVICE.r3.index\n"
        "else:\n    hDEVICE.val = hDEVICE.r2.index" in xml
    )
    survey = Survey(xml, program.data_files)
    run = walk(survey, {}, Labels({q: q for q in survey.questions}, {}, {}), 1, set())
    assert run.state["hDEVICE"].single == "r2"


_FILE = [
    QuotaSheet(
        name="Defines",
        rows=[
            ["Dev_r1", "HidDevices.r1", "Mobile"],
            ["Dev_r2", "HidDevices.r2", "Desktop"],
            ["Dev_r3", "HidDevices.r3", "Tablet"],
            ["Block_1", "plus", "BLOCK 1"],
            ["Block_2", "plus", "BLOCK 2"],
            ["Cat_1", "Q1.r1", "Coffee"],
            ["Cat_2", "Q1.r2", "Tea"],
            ["Cat_3", "Q1.r3", "Juice"],
            ["Src_1", "hSample.r8", "Panel A"],
        ],
    ),
    QuotaSheet(
        name="DeviceQuota",
        rows=[["#=DeviceQuota"], ["Dev_r1", "inf"], ["Dev_r2", "inf"], ["Dev_r3", "inf"]],
    ),
    QuotaSheet(
        name="FIRST_BLOCK_LF", rows=[["#=FIRST_BLOCK_LF"], ["Block_1", "inf"], ["Block_2", "inf"]]
    ),
    QuotaSheet(
        name="Cat",
        rows=[["#cells:2=Category_LF"], ["Cat_1", "inf"], ["Cat_2", "inf"], ["Cat_3", "inf"]],
    ),
    QuotaSheet(name="SampleQTA", rows=[["#=SampleQTA"], ["Src_1", "inf"]]),
]


def test_a_quota_file_brings_its_device_and_least_fill_variables() -> None:
    """Device, sample-source and least-fill tables are all programmed."""
    document = attach_quota_file(_survey(), parse_quota_file(_FILE, "quota.xls"))
    variables = {variable.id: variable for variable in document.derived_variables}
    assert variables["HidDevices"].device
    category = variables["hCategory_LF"]
    assert category.assign == "least_fill" and category.pick == 2 and category.after == "Q1"
    assert [value.when for value in category.values] == [_bought(1), _bought(2), _bought(3)]
    assert variables["hFIRST_BLOCK_LF"].pick is None
    assert [table.title for table in document.quotas.tables] == ["DeviceQuota", "SampleQTA"]
    sample = variables["hSample"]
    assert sample.link_variable == "list"
    assert [value.link_values for value in sample.values] == [[str(v.code)] for v in sample.values]
    assert any(
        "confirm these match the panel links" in line for line in document.quota_file.confirm
    )
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
    names = [sheet.name for sheet in program.quota_sheets]
    assert {"Assign_hCategory_LF", "Assign_hFIRST_BLOCK_LF"} <= set(names)
    titles = {str(row[0]) for sheet in program.quota_sheets for row in sheet.rows if row}
    assert {"#=DeviceQuota", "#=SampleQTA"} <= {title.replace(" ", "") for title in titles}
    assert "str(list or '').strip().upper() in ('8',)" in program.xml
    # Reason: Decipher sends list=8 to the first source unless a source has list="8" (live).
    assert '<samplesource list="8">' in program.xml


def test_a_random_choice_the_quota_file_makes_by_least_fill_becomes_least_fill() -> None:
    """The plan read 'block order' as random; the client's file says least fill."""
    order = DerivedVariable(
        id="HV_BlockOrder",
        label="Block order",
        definition="Which block comes first.",
        assign="random",
        values=[DerivedValue(code=1, label="A first"), DerivedValue(code=2, label="B first")],
    )
    document = attach_quota_file(_survey(order), parse_quota_file(_FILE, "quota.xls"))
    variables = {variable.id: variable for variable in document.derived_variables}
    assert variables["HV_BlockOrder"].assign == "least_fill"
    assert "hFIRST_BLOCK_LF" not in variables
    selection = next(s for s in document.quota_file.selections if s.table == "FIRST_BLOCK_LF")
    assert selection.variable == "HV_BlockOrder"


def _sections(order_by: str | None) -> Questionnaire:
    from app.schemas.questionnaire import BlockRotation

    order = DerivedVariable(
        id="hFIRST",
        label="First block",
        definition="Which block first, by least fill.",
        assign="least_fill",
        values=[
            DerivedValue(code=1, label="A"),
            DerivedValue(code=2, label="B"),
            DerivedValue(code=3, label="C"),
        ],
    )
    return Questionnaire(
        id="q",
        title="Blocks",
        questions=[
            Question(id=qid, type="text", text=f"Question {qid}")
            for qid in ("Q1", "A1", "A2", "B1", "C1", "Q9")
        ],
        derived_variables=[order],
        rotations=[BlockRotation(groups=[["A1", "A2"], ["B1"], ["C1"]], order_by=order_by)],
    )


def test_a_variable_orders_sections_with_goto_forward_and_back() -> None:
    """Value k puts section k first; the others follow in order, each asked once."""
    program = compile_decipher(_sections("hFIRST"))
    assert program.validation_status != "failed", program.issues
    xml = program.xml
    assert 'randomizeChildren="1"' not in xml
    assert '<goto target="BLK_Rotate1_2" cond="hFIRST.r2" />' in xml
    assert '<goto target="BLK_Rotate1_1" cond="hFIRST.r3" />' in xml
    survey = Survey(xml, program.data_files, program.quota_sheets)
    labels = Labels({label: label for label in survey.questions}, {}, {})
    answers = {
        qid: ScriptedAnswer(question=qid, value="x") for qid in ("Q1", "A1", "A2", "B1", "C1", "Q9")
    }
    orders: dict[str, list[str]] = {}
    for seed in range(40):
        run = walk(survey, answers, labels, seed, set())
        assert run.completed and not run.failures, run.failures
        first = run.state["hFIRST"].single
        asked = [label for label in run.asked if label != "hFIRST"]
        orders[first] = asked
    assert orders == {
        "r1": ["Q1", "A1", "A2", "B1", "C1", "Q9"],
        "r2": ["Q1", "B1", "A1", "A2", "C1", "Q9"],
        "r3": ["Q1", "C1", "A1", "A2", "B1", "Q9"],
    }


def test_without_an_order_variable_sections_shuffle_at_random() -> None:
    xml = compile_decipher(_sections(None)).xml
    assert 'randomizeChildren="1"' in xml and "<goto" not in xml


def test_the_quota_files_first_block_table_orders_the_one_rotation() -> None:
    document = _sections(None)
    document = document.model_copy(
        update={"derived_variables": [], "rotations": document.rotations}
    )
    file = [
        QuotaSheet(
            name="Defines",
            rows=[["B1", "plus", "BLOCK A"], ["B2", "plus", "BLOCK B"], ["B3", "plus", "BLOCK C"]],
        ),
        QuotaSheet(
            name="FIRST_BLOCK_LF",
            rows=[["#=FIRST_BLOCK_LF"], ["B1", "inf"], ["B2", "inf"], ["B3", "inf"]],
        ),
    ]
    attached = attach_quota_file(document, parse_quota_file(file, "quota.xls"))
    assert attached.rotations[0].order_by == "hFIRST_BLOCK_LF"
    program = compile_decipher(attached)
    assert '<goto target="BLK_Rotate1_3" cond="hFIRST_BLOCK_LF.r3" />' in program.xml


def test_a_zip_table_fills_the_planned_state_and_the_quota_files_region() -> None:
    """P#16126: the state lookup was a to-do (no table), and REGION was only in the quota file."""
    from app.engines.package_files import zip_table
    from app.schemas.questionnaire import ProgrammingSpec, Question
    from app.services.project_package import attach_zip_table

    zip_question = Question(
        id="S3",
        type="text",
        text="What is your ZIP code?",
        programming=ProgrammingSpec(text_format="zip5", digits=5),
    )
    state = DerivedVariable(
        id="S3_STATE",
        label="State",
        definition="Look up the state from the ZIP code at S3.",
        values=[DerivedValue(code=1, label="PA"), DerivedValue(code=2, label="OH")],
    )
    region_file = [
        QuotaSheet(
            name="Defines",
            rows=[
                ["Region_r1", "REGION.r4", "West"],
                ["Region_r2", "REGION.r1", "Northeast"],
                ["Region_r3", "REGION.r2", "Midwest"],
            ],
        ),
        QuotaSheet(
            name="Region_Quota",
            rows=[
                ["#=Region_Quota"],
                ["Region_r1", "inf"],
                ["Region_r2", "inf"],
                ["Region_r3", "inf"],
            ],
        ),
    ]
    document = _survey().model_copy(
        update={"questions": [zip_question, *_survey().questions], "derived_variables": [state]}
    )
    document = attach_quota_file(document, parse_quota_file(region_file, "quota.xls"))
    assert not document.quotas or not document.quotas.tables
    rows = [["ZIP", "State", "Region"]] + [
        [str(zip_code), st, region]
        for zip_code, st, region in [
            (15001, "PA", "Northeast"),
            (15002, "PA", "Northeast"),
            (43001, "OH", "Midwest"),
            (43002, "OH", "Midwest"),
            (501, "NY", "Northeast"),
            (90001, "CA", "West"),
            (90002, "CA", "West"),
            (60601, "IL", "Midwest"),
            (60602, "IL", "Midwest"),
            (98101, "WA", "West"),
        ]
    ]
    found = zip_table([QuotaSheet(name="zips", rows=rows)])
    assert found is not None and found[0] == ["State", "Region"]
    document, summary = attach_zip_table(document, *found)
    lookups = {item.id: item for item in document.lookups}
    assert set(lookups) == {"S3_STATE", "REGION"}
    assert "S3_STATE" not in {variable.id for variable in document.derived_variables}
    assert lookups["S3_STATE"].table["15001"] == "1" and lookups["S3_STATE"].table["00501"] == "3"
    assert [(v.code, v.label) for v in lookups["REGION"].values] == [
        (1, "Northeast"),
        (2, "Midwest"),
        (4, "West"),
    ]
    assert "added: NY, CA, IL, WA" in summary
    assert [table.title for table in document.quotas.tables] == ["Region_Quota"]
    program = compile_decipher(document)
    assert program.validation_status != "failed", program.issues
