"""Fix rejected Decipher XML with AI, automatically and from the programmer's note and files."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.engines.decipher_repair import XmlRepair
from app.errors import AppError
from app.main import create_app
from app.schemas.decipher import DecipherProgram
from app.services.decipher_ai_fix import (
    AiRepair,
    Reference,
    XmlEdit,
    apply_edits,
    fix_prompt,
    read_attachments,
)
from tests.conftest import create_project
from tests.test_decipher_launch import (
    _API_KEY,
    _BASE,
    _decipher_content,
    _patch_transport,
    _program_and_upload,
    _save_questionnaire,
)

_XML = (
    '<survey name="Coffee" compat="153">\n'
    '  <radio label="Q1" cond="Q9.r1">\n'
    "    <title>Do you drink coffee?</title>\n"
    '    <row label="r1">Yes</row>\n'
    '    <row label="r2">No</row>\n'
    "  </radio>\n"
    "</survey>\n"
)
_UNKNOWN = {"extra": [{"type": "survey", "message": "line 2: Q9 is not defined"}]}


def test_edits_apply_only_when_the_text_is_unique_and_the_xml_stays_valid() -> None:
    """A unique edit is applied; a repeated or XML-breaking one is skipped."""
    repaired = apply_edits(
        _XML,
        [
            XmlEdit(find='cond="Q9.r1"', replace='cond="1"', reason="Q1: removed the missing Q9"),
            XmlEdit(find="<row", replace="<rows", reason="repeated text"),
            XmlEdit(find="<title>Do", replace="<title Do", reason="breaks the XML"),
        ],
    )
    assert repaired.changed
    assert 'cond="1"' in repaired.xml
    assert repaired.fixes == ["AI fix: Q1: removed the missing Q9"]
    assert "<title>Do" in repaired.xml


def test_prompt_carries_the_note_files_and_lines_near_a_large_error() -> None:
    """The note and files reach the model; a long survey sends the lines near the error."""
    small = fix_prompt(
        _XML, ["Q9 is not defined"], "Q9 was renamed QS9", [Reference("lib.py", "def f(): pass")]
    )
    assert "Q9 was renamed QS9" in small
    assert "Attached file lib.py" in small
    assert "<survey" in small
    big_xml = "\n".join([*(f"<!-- filler {n} {'x' * 60} -->" for n in range(3000)), "<survey/>"])
    big = fix_prompt(big_xml, ["line 2500: bad expression"], "", [])
    assert "2500: " in big
    assert "filler 10 " not in big


def test_attachments_split_into_text_and_survey_files() -> None:
    """Text files go to the model; every file goes to Decipher only when asked; bad names stop."""
    references, uploads = read_attachments(
        [("notes.txt", b"use QS9"), ("logo.png", b"\x89PNG\x00")], True
    )
    assert [ref.name for ref in references] == ["notes.txt"]
    assert set(uploads) == {"notes.txt", "logo.png"}
    _, none = read_attachments([("notes.txt", b"use QS9")], False)
    assert none == {}
    with pytest.raises(AppError):
        read_attachments([("survey.xml", b"<survey/>")], True)


def test_an_unknown_error_is_fixed_with_ai_and_uploaded_again(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the fixed rules cannot help, the AI fix runs and the survey goes up again."""
    puts: list[bytes] = []
    seen: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"path": "selfserve/9/100"})
        puts.append(request.content)
        if b"Q9.r1" in request.content:
            return httpx.Response(400, json=_UNKNOWN)
        return httpx.Response(200, json={"filename": "survey.xml"})

    def _fix(settings, xml, errors, note="", references=None) -> AiRepair:
        seen.append(errors)
        return AiRepair(
            apply_edits(
                xml, [XmlEdit(find='cond="Q9.r1"', replace='cond="1"', reason="Q1 asked to all")]
            )
        )

    _use_xml(monkeypatch)
    monkeypatch.setattr("app.services.decipher_program.ai_repair", _fix)
    _patch_transport(monkeypatch, handler)
    with TestClient(create_app(_settings(tmp_path))) as client:
        project = create_project(client)
        _save_questionnaire(client, project["id"])
        programmed = _program_and_upload(client, project["id"])
        assert programmed.status_code == 200, programmed.text
        survey = _decipher_content(client, project["id"])
        assert survey["launch"] == "uploaded"
        assert "AI fix: Q1 asked to all" in survey["launch_message"]
        assert any("AI fix" in warning for warning in survey["warnings"])
    assert len(puts) == 2
    assert seen == [["line 2: Q9 is not defined"]]


def test_note_and_files_from_the_box_reach_the_fix(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a rejection the programmer adds a note and a file; both reach the AI fix and Decipher."""
    paths: list[str] = []
    calls: list[tuple[list[str], str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"path": "selfserve/9/100"})
        paths.append(request.url.path)
        if request.url.path.endswith("survey.xml") and b"Q9.r1" in request.content:
            return httpx.Response(400, json=_UNKNOWN)
        return httpx.Response(200, json={"filename": "ok"})

    def _fix(settings, xml, errors, note="", references=None) -> AiRepair:
        calls.append((list(errors), note, [ref.name for ref in references or []]))
        if "QS9" not in note:
            return AiRepair(
                XmlRepair(xml=xml, fixes=[], changed=False), ["Which question replaced Q9?"]
            )
        return AiRepair(
            apply_edits(xml, [XmlEdit(find="Q9.r1", replace="QS9.r1", reason="Q1 uses QS9")])
        )

    _use_xml(monkeypatch)
    monkeypatch.setattr("app.services.decipher_program.ai_repair", _fix)
    _patch_transport(monkeypatch, handler)
    with TestClient(create_app(_settings(tmp_path))) as client:
        project = create_project(client)
        _save_questionnaire(client, project["id"])
        _program_and_upload(client, project["id"])
        failed = _decipher_content(client, project["id"])
        assert failed["launch"] == "failed"
        assert failed["launch_errors"] == ["line 2: Q9 is not defined"]
        assert failed["ai_needs"] == ["Which question replaced Q9?"]
        fixed = client.post(
            f"/api/projects/{project['id']}/decipher/ai-fix",
            data={"note": "Q9 is now QS9", "send_files": "true"},
            files=[("files", ("styles.txt", b"QS9 is the screener", "text/plain"))],
        )
        assert fixed.status_code == 200, fixed.text
        survey = _decipher_content(client, project["id"])
        assert survey["launch"] == "uploaded"
        assert "QS9.r1" in survey["xml"]
        assert survey["launch_errors"] == []
    assert calls[-1] == (["line 2: Q9 is not defined"], "Q9 is now QS9", ["styles.txt"])
    assert "/api/v1/surveys/selfserve/9/100/files/styles.txt" in paths


def test_the_box_needs_a_model(tmp_path) -> None:
    """Without an AI model the fix is refused with a clear message."""
    settings = _settings(tmp_path).model_copy(update={"openai_api_key": ""})
    with TestClient(create_app(settings)) as client:
        project = create_project(client)
        refused = client.post(f"/api/projects/{project['id']}/decipher/ai-fix", data={"note": "x"})
        assert refused.status_code == 400
        assert "No AI model" in refused.text


def _use_xml(monkeypatch: pytest.MonkeyPatch) -> None:
    """Program the fixed test survey instead of compiling the questionnaire."""

    def _compiled(document: object, designs: object = None) -> DecipherProgram:
        return DecipherProgram(title="Coffee", xml=_XML, validation_status="passed")

    monkeypatch.setattr("app.services.decipher_program.compile_decipher", _compiled)


def _settings(tmp_path) -> Settings:
    """Settings with a Decipher key and a (never called) model key."""
    return Settings(
        openai_api_key="unit-test-model-key",
        database_url=f"sqlite:///{(tmp_path / 'studio.db').as_posix()}",
        storage_root=tmp_path / "storage",
        session_db_path=tmp_path / "sessions.db",
        run_tasks_inline=True,
        cors_origins="http://localhost:5173",
        decipher_api_base=_BASE,
        decipher_api_key=_API_KEY,
        decipher_company="",
    )


def test_model_call_runs_from_sync_code_and_a_failure_is_reported(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ai_repair calls the model from sync code; a failed call leaves the XML and says why."""
    from app.services.decipher_ai_fix import XmlFixAnswer, ai_repair

    prompts: list[str] = []

    async def _answer(settings, **kwargs) -> XmlFixAnswer:
        prompts.append(kwargs["prompt"])
        return XmlFixAnswer(
            edits=[XmlEdit(find='cond="Q9.r1"', replace='cond="1"', reason="Q1 asked to all")],
            needs=[],
        )

    monkeypatch.setattr("app.agents.sdk.run_structured", _answer)
    fixed = ai_repair(_settings(tmp_path), _XML, ["Q9 is not defined"], "Q9 was dropped")
    assert fixed.repair.changed and 'cond="1"' in fixed.repair.xml
    assert "Q9 was dropped" in prompts[0]

    async def _broken(settings, **kwargs) -> XmlFixAnswer:
        raise AppError("The model is down.", "model_unavailable")

    monkeypatch.setattr("app.agents.sdk.run_structured", _broken)
    failed = ai_repair(_settings(tmp_path), _XML, ["Q9 is not defined"])
    assert not failed.repair.changed
    assert failed.needs == ["The AI fix could not run: The model is down."]


def test_repeated_fixes_share_the_server_loop(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """From a server worker thread every fix runs on the server's loop, where the model client lives."""
    import asyncio

    import anyio
    import anyio.to_thread

    from app.services.decipher_ai_fix import XmlFixAnswer, ai_repair

    loops: list[object] = []

    async def _answer(settings, **kwargs) -> XmlFixAnswer:
        loops.append(asyncio.get_running_loop())
        return XmlFixAnswer()

    monkeypatch.setattr("app.agents.sdk.run_structured", _answer)
    settings = _settings(tmp_path)

    async def _server() -> object:
        for _ in range(2):
            await anyio.to_thread.run_sync(ai_repair, settings, _XML, ["bad"])
        return asyncio.get_running_loop()

    server_loop = anyio.run(_server)
    assert loops == [server_loop, server_loop]
