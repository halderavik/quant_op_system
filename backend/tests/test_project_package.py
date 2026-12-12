"""The questionnaire package: quota file, clarification log and media zip uploaded at once."""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.engines.decipher import compile_decipher
from app.engines.package_files import match_media, read_clarifications, read_media_zip
from app.engines.quota_file import (
    is_quota_file,
    map_quota_file,
    parse_quota_file,
    quota_plan_from_file,
    read_workbook,
)
from app.main import create_app
from app.schemas.decipher import QuotaSheet
from app.schemas.questionnaire import Question
from tests.conftest import create_project
from tests.test_decipher import _programmed
from tests.test_decipher_launch import _save_questionnaire, _settings


def _xlsx(sheets: dict[str, list[list[object]]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        page = book.create_sheet(name)
        for row in rows:
            page.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


_QUOTA = {
    "Defines": [
        ["Total", "1", "Total"],
        ["S1_r2", "S1.r2", "Yes"],
        ["Q1_r1", "Q1.r1", "Northstar"],
        ["Q1_r5", "Q1.r5", "Other"],
        ["Q1_r7", "Q1.r7", "Southwind"],
        ["Hid_Pick_r1", "Hid_Pick.r1", "Coffee"],
        ["Hid_Pick_r2", "Hid_Pick.r2", "Tea"],
        ["Block_1", "plus", "BLOCK 1"],
        ["Block_2", "plus", "BLOCK 2"],
        ["hSample_r1", "hSample.r1", "Panel A"],
        ["HP_1", "plus", "QText1"],
    ],
    "Overall": [["#=Overall"], ["Total", 400]],
    "Brands": [
        ["#=Brand_Quota"],
        ["Q1_r1", 100],
        ["Q1_r5", "inf"],
        [],
        ["#=Brand_x_Age", "S1_r2"],
        ["Q1_r1", 50],
    ],
    "Wrong": [["#=Wrong_Quota"], ["Q1_r7", "inf"]],
    "Pick": [["#cells:2=Pick_Quota"], ["Hid_Pick_r1", "inf"], ["Hid_Pick_r2", "inf"]],
    "FIRST_BLOCK_LF": [["#=FIRST_BLOCK_LF"], ["Block_1", "inf"], ["Block_2", "inf"]],
    "SampleQTA": [["#=SampleQTA"], ["hSample_r1", "inf"]],
    "HoneyPot_QT": [["#=HoneyPot_QT"], ["HP_1", "inf"]],
}


def _sheets(rows: dict[str, list[list[object]]]) -> list[QuotaSheet]:
    return [QuotaSheet(name=name, rows=data) for name, data in rows.items()]


def test_quota_file_is_matched_without_guessing() -> None:
    """Rows are matched by code and wording; what cannot be matched is listed, never guessed."""
    document = _programmed()
    sheets = read_workbook(_xlsx(_QUOTA), "quota.xlsx")
    assert is_quota_file(sheets)
    quota_file = map_quota_file(parse_quota_file(sheets, "quota.xlsx"), document)
    assert quota_file.total == 400
    mapped = {item.marker: item for item in quota_file.mappings}
    assert mapped["S1_r2"].mapped_to == "S1 = 2 Yes"
    # Reason: the file numbers Other r5; the questionnaire codes it 98, matched by wording.
    assert mapped["Q1_r5"].mapped_to.startswith("Q1 = 98")
    assert "code 98" in mapped["Q1_r5"].note
    assert any("Q1_r7" in line and "Southwind" in line for line in quota_file.confirm)
    assert any("Wrong_Quota" in line for line in quota_file.left_out)
    assert any("HoneyPot_QT" in line and "bot" in line for line in quota_file.left_out)
    selections = {item.table: item for item in quota_file.selections}
    assert selections["Pick_Quota"].purpose == "choose"
    assert selections["Pick_Quota"].pick == 2
    assert selections["FIRST_BLOCK_LF"].purpose == "choose"
    assert selections["SampleQTA"].purpose == "count"
    plan = quota_plan_from_file(quota_file, document)
    assert plan.total == 400
    assert [table.title for table in plan.tables] == ["Brand_Quota", "Brand_x_Age"]
    assert [(cell.markers, cell.limit) for cell in plan.tables[0].cells] == [
        (["Q1_r1"], 100),
        (["Q1_r5"], None),
    ]
    assert plan.tables[1].cells[0].markers == ["Q1_r1", "S1_r2"]


def test_a_matched_quota_file_programs_the_quota_sheets() -> None:
    """The counting tables become quota.xls sheets with the plan's own codes."""
    document = _programmed()
    quota_file = map_quota_file(parse_quota_file(_sheets(_QUOTA), "quota.xlsx"), document)
    program = compile_decipher(
        document.model_copy(
            update={"quota_file": quota_file, "quotas": quota_plan_from_file(quota_file, document)}
        )
    )
    defines = next(sheet for sheet in program.quota_sheets if sheet.name == "defines")
    conditions = {row[0]: row[1] for row in defines.rows}
    assert conditions["Q1_r5"] == "Q1.r98"
    assert conditions["S1_r2"] == "S1.r2"
    text = repr([sheet.rows for sheet in program.quota_sheets])
    assert "Brand_Quota" in text and "400" in text


def test_clarification_rows_become_proposed_changes() -> None:
    """Each log row is tied to the questions its question cell names."""
    sheets = read_workbook(
        _xlsx(
            {
                "Log": [
                    ["Test link", "https://example.com"],
                    ["Date", "Question", "Item", "Urgency", "Client Follow Up", "b3 Resolution"],
                    ["2026-12-02", "S1", "Terminate under 21.", "FYI", "", ""],
                    ["", "Q1/Q2", "Show Q1 and Q2 on one page?", "Input", "Yes please", "Done"],
                    ["", "General", "Standard instructions throughout.", "FYI", "", ""],
                    ["", "Q9", "", "", "", ""],
                ]
            }
        ),
        "log.xlsx",
    )
    items = read_clarifications(sheets, ["S1", "Q1", "Q2", "Q3"])
    assert [item.question_ids for item in items] == [["S1"], ["Q1", "Q2"], []]
    assert items[1].resolution == "Yes please / Done"
    assert items[1].change == "Q1/Q2: Show Q1 and Q2 on one page? Agreed: Yes please / Done"
    assert all(item.status == "proposed" for item in items)


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _with_media_notes():
    document = _programmed()
    questions = [
        question.model_copy(update={"programmer_notes": ["SHOW THE NORTHSTAR PACK IMAGE."]})
        if question.id == "Q1"
        else question
        for question in document.questions
    ]
    questions.append(
        Question(
            id="Q5",
            type="single_select",
            text="Had you seen this ad before?",
            programmer_notes=["PLAY THE CREATOR VIDEO."],
            options=[],
        )
    )
    questions.append(
        Question(
            id="Q6",
            type="text",
            text="Any comments?",
            programmer_notes=["SHOW NO IMAGES BEFORE THIS QUESTION."],
        )
    )
    return document.model_copy(update={"questions": questions})


def test_media_go_to_the_questions_that_name_them() -> None:
    """Files go by the words of their names; missing media and stray files are listed."""
    files, skipped = read_media_zip(
        _zip(
            {
                "media/northstar_pack.png": b"png",
                "creator video.mp4": b"mp4",
                "3 1.jpeg": b"jpg",
                "notes.docx": b"doc",
                "__MACOSX/._northstar_pack.png": b"x",
            }
        )
    )
    assert skipped == ["notes.docx"]
    match = match_media(files, _with_media_notes())
    assert match.placed == {"northstar_pack.png": "Q1", "creator video.mp4": "Q5"}
    assert match.unplaced == ["3 1.jpeg"]
    assert match.missing == []


def test_creatives_go_to_the_loop_items_their_names_point_to() -> None:
    """P#16126: creator videos by length, ads by number; a name fitting two items waits."""
    from app.schemas.questionnaire import (
        DerivedValue,
        DerivedVariable,
        LoopSpec,
        Option,
        ProgrammingSpec,
    )

    document = _programmed()
    activations = DerivedVariable(
        id="hACT",
        label="Activations",
        definition="Ads 1-3 and one creator video.",
        multiple=True,
        values=[
            DerivedValue(code=1, label="Paid social ad: the dress"),
            DerivedValue(code=2, label="Social ad: non-stick parchment"),
            DerivedValue(code=3, label="Social ad: coffee filters"),
            DerivedValue(code="4a", label="Creator video A (51 sec)"),
            DerivedValue(code="4b", label="Creator video B (31 sec)"),
        ],
    )
    seen = Question(
        id="Q31",
        type="single_select",
        text="Before today, had you seen this?",
        options=[Option(code=1, label="Yes"), Option(code=2, label="No")],
        programming=ProgrammingSpec(loop=LoopSpec(questions=[], source="hACT")),
    )
    document = document.model_copy(
        update={
            "questions": [*document.questions, seen],
            "derived_variables": [*document.derived_variables, activations],
        }
    )
    files, _ = read_media_zip(
        _zip(
            {
                "IYC Content Creator_51s.mp4": b"mp4",
                "IYC Content Creator_31s.mp4": b"mp4",
                "Parchment ad.png": b"png",
                "ad_1.png": b"png",
                "3 1.jpeg": b"jpg",
            }
        )
    )
    match = match_media(files, document)
    assert match.loop_items == {
        "IYC Content Creator_51s.mp4": "4a",
        "IYC Content Creator_31s.mp4": "4b",
        "Parchment ad.png": "2",
        "ad_1.png": "1",
    }
    assert set(match.placed) == set(match.loop_items)
    assert all(match.placed[name] == "Q31" for name in match.loop_items)
    assert match.unplaced == ["3 1.jpeg"]
    assert [(qid, code) for qid, code, _ in match.loop_missing] == [("Q31", "3")]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(_settings(tmp_path))) as test_client:
        yield test_client


def test_package_upload_recognises_and_applies_each_file(client, monkeypatch) -> None:
    """One upload: the quota file programs quotas, the log is proposed, media placed."""
    project_id = create_project(client)["id"]
    _save_questionnaire(client, project_id)
    files = [
        ("files", ("261216-quota.xlsx", _xlsx(_QUOTA), "application/octet-stream")),
        (
            "files",
            (
                "Internal.xlsx",
                _xlsx({"Log": [["Question", "Item", "Resolution"], ["Q1", "Add Other.", "Ok"]]}),
                "application/octet-stream",
            ),
        ),
        ("files", ("media.zip", _zip({"northstar.png": b"\x89PNG"}), "application/zip")),
        ("files", ("email.txt", b"Please reset the data before launch.", "text/plain")),
    ]
    response = client.post(f"/api/projects/{project_id}/package", files=files)
    assert response.status_code == 200, response.text
    body = response.json()
    kinds = {item["filename"]: item["kind"] for item in body["files"]}
    assert kinds == {
        "261216-quota.xlsx": "quota",
        "Internal.xlsx": "clarifications",
        "media.zip": "media",
        "email.txt": "instructions",
    }
    assert body["quota_file"]["programmed"] == ["Brand_Quota", "Brand_x_Age", "SampleQTA"]
    assert body["quota_file"]["total"] == 400
    assert body["clarifications"][0]["question_ids"] == ["Q1"]
    assert body["media"] == [{"question_id": "Q1", "name": "northstar.png", "kind": "image"}]

    decided = client.post(
        f"/api/projects/{project_id}/package/clarifications/C1", json={"decision": "accept"}
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["clarifications"][0]["status"] == "accepted"

    asked: dict = {}

    async def fake_request(db, storage, settings, project_id, text, *, source, questions):
        asked.update(text=text, source=source, questions=questions)
        return {
            "request": {"id": "R1", "status": "passed"},
            "summary": "Built.",
            "artifact_id": None,
        }

    monkeypatch.setattr("app.services.programming_requests.run_request", fake_request)
    applied = client.post(f"/api/projects/{project_id}/package/clarifications/C1/apply")
    assert applied.status_code == 200, applied.text
    item = applied.json()["clarifications"][0]
    assert item["status"] == "applied" and item["request_id"] == "R1"
    assert asked["source"] == "clarification" and asked["questions"] == ["Q1"]
    assert "Add Other." in asked["text"] and "Ok" in asked["text"]

    # Reason: a later save that does not mention them (an AI revision) keeps them.
    content = _programmed().model_dump(
        mode="json", exclude={"quota_file", "clarifications", "missing_inputs", "media"}
    )
    assert (
        client.post(f"/api/projects/{project_id}/questionnaires", json=content).status_code == 200
    )
    view = client.get(f"/api/projects/{project_id}/package").json()
    assert view["quota_file"]["filename"] == "261216-quota.xlsx"
    assert view["clarifications"][0]["status"] == "applied"


def test_rejected_and_unknown_clarifications(client) -> None:
    """Only accepted rows are built; a bad decision or id is refused."""
    project_id = create_project(client)["id"]
    _save_questionnaire(client, project_id)
    client.post(
        f"/api/projects/{project_id}/package",
        files=[
            (
                "files",
                (
                    "log.xlsx",
                    _xlsx({"Log": [["Question", "Item"], ["Q1", "Add Other."]]}),
                    "application/octet-stream",
                ),
            )
        ],
    )
    url = f"/api/projects/{project_id}/package/clarifications"
    assert client.post(f"{url}/C1/apply").status_code == 400
    assert client.post(f"{url}/C1", json={"decision": "maybe"}).status_code == 400
    assert client.post(f"{url}/C9", json={"decision": "accept"}).status_code == 404
    rejected = client.post(f"{url}/C1", json={"decision": "reject"}).json()
    assert rejected["clarifications"][0]["status"] == "rejected"


def test_files_before_the_questionnaire_are_kept_and_reported(client) -> None:
    """Without a questionnaire, files are stored and the summary says what comes next."""
    project_id = create_project(client)["id"]
    response = client.post(
        f"/api/projects/{project_id}/package",
        files=[("files", ("quota.xlsx", _xlsx(_QUOTA), "application/octet-stream"))],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["files"][0]["kind"] == "quota"
    assert "once the questionnaire is imported" in body["files"][0]["summary"]
    assert body["files"][0]["file_id"]


def test_an_excel_97_quota_file_reads_like_xlsx() -> None:
    """Decipher's own quota.xls download (Excel 97) is read directly."""
    import xlwt

    book = xlwt.Workbook()
    for name, rows in _QUOTA.items():
        sheet = book.add_sheet(name)
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                sheet.write(r, c, value)
    data = io.BytesIO()
    book.save(data)
    sheets = read_workbook(data.getvalue(), "quota.xls")
    assert is_quota_file(sheets)
    from_xls = parse_quota_file(sheets, "quota.xls")
    from_rows = parse_quota_file(_sheets(_QUOTA), "quota.xls")
    assert from_xls.model_dump() == from_rows.model_dump()
