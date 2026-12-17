"""Images, videos and audio attached to questions, programmed into the Decipher survey."""

import json
import xml.etree.ElementTree as ET

import httpx
import pytest
from fastapi.testclient import TestClient

from app.engines.decipher import compile_decipher
from app.engines.decipher_media import embed_url, link_kind
from app.engines.decipher_repair import repair_survey_xml
from app.main import create_app
from app.schemas.questionnaire import ProgrammingSpec, QuestionMedia
from tests.conftest import create_project
from tests.test_decipher import _programmed
from tests.test_decipher_launch import (
    _API_KEY,
    _BASE,
    _decipher_content,
    _patch_transport,
    _save_questionnaire,
    _settings,
)

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
_MP3 = b"ID3" + b"\x00" * 32
_YOUTUBE = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"


def _media(**fields) -> QuestionMedia:
    base = {
        "id": "m1",
        "question_id": "Q1",
        "file_id": "f1",
        "filename": "pack.png",
        "kind": "image",
    }
    if "url" in fields:
        base.pop("file_id")
        base.pop("filename")
    return QuestionMedia(**{**base, **fields})


def _compiled(media: list[QuestionMedia], document=None):
    program = compile_decipher((document or _programmed()).model_copy(update={"media": media}))
    assert program.validation_status != "failed", program.issues
    return program


def _survey(media: list[QuestionMedia], document=None) -> tuple[ET.Element, list[str]]:
    program = _compiled(media, document)
    return ET.fromstring(program.xml.split("\n", 1)[1]), program.warnings


def _question(root: ET.Element, label: str) -> ET.Element:
    return next(
        node
        for node in root.iter()
        if node.get("label") == label and node.find("title") is not None
    )


def test_images_are_tags_and_players_are_cdata() -> None:
    """Images are <img> tags; players are CDATA, which Decipher plays but refuses as tags."""
    program = _compiled(
        [
            _media(alt="The pack"),
            _media(id="m2", url=_YOUTUBE, kind="video", place="instruction", width=480),
            _media(id="m3", filename="logo.png", place="answer", code="1", position="before"),
            _media(
                id="m4",
                question_id="Q2",
                filename="jingle.mp3",
                kind="audio",
                place="column",
                code="2",
            ),
            _media(id="m5", question_id="Q2", filename="taste.png", place="answer", code="1"),
            _media(id="m6", question_id="Q3", url="https://cdn.example.com/ad.mp4", kind="video"),
        ]
    )
    root = ET.fromstring(program.xml.split("\n", 1)[1])
    q1 = _question(root, "Q1")
    image = q1.find("title/img")
    assert image is not None and image.get("src") == "[rel pack.png]"
    assert image.get("alt") == "The pack"
    # The player follows the question's instruction inside the same <comment>.
    assert '<![CDATA[<iframe src="https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ"' in program.xml
    assert "max-width:480px" in ET.tostring(q1.find("comment"), encoding="unicode")
    first_row = q1.find("row[@label='r1']")
    assert first_row[0].tag == "img" and first_row[0].tail == "Northstar"
    q2 = _question(root, "Q2")
    assert '<source src="[rel jingle.mp3]" type="audio/mpeg"/>' in q2.find("col[@label='c2']").text
    assert q2.find("row[@label='r1']/img").get("src") == "[rel taste.png]"
    assert '<source src="https://cdn.example.com/ad.mp4" type="video/mp4"/>' in program.xml
    assert [item.filename for item in program.media_files] == [
        "pack.png",
        "logo.png",
        "jingle.mp3",
        "taste.png",
    ]
    assert not [item for item in program.warnings if "not placed" in item]


def test_links_are_recognised() -> None:
    """YouTube and Vimeo become players; file links are typed by their ending."""
    assert (
        embed_url("https://youtu.be/aqz-KE-bpKQ")
        == "https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ"
    )
    assert embed_url("https://vimeo.com/76979871") == "https://player.vimeo.com/video/76979871"
    assert embed_url("https://example.com/watch?v=abc") is None
    assert link_kind("https://cdn.example.com/a/ad.MP4?x=1") == "video"
    assert link_kind("https://cdn.example.com/pack.jpg") == "image"
    assert link_kind("https://cdn.example.com/page") is None


def test_rule_repair_keeps_players_in_cdata() -> None:
    """Re-writing the XML for a Decipher error does not turn players into escaped text."""
    program = _compiled([_media(url=_YOUTUBE, kind="video", alt="Ad & co")])
    repaired = repair_survey_xml(program.xml, ["attribute 'shuffle' is not permitted on checkbox"])
    assert repaired.changed
    assert repaired.xml.count("<![CDATA[") == 1 and "&lt;iframe" not in repaired.xml
    assert 'title="Ad &amp; co"' in repaired.xml


def test_a_missing_code_or_question_is_a_warning_not_a_broken_survey() -> None:
    """A file whose answer or question is gone is reported and left out."""
    root, warnings = _survey(
        [_media(place="answer", code="999"), _media(id="m2", question_id="Q99", filename="x.png")]
    )
    assert "[rel pack.png]" not in ET.tostring(root, encoding="unicode")
    assert any("no answer with code 999" in item for item in warnings)
    assert any("Q99: media not placed" in item for item in warnings)


def test_an_attached_file_replaces_the_show_image_placeholder() -> None:
    """A question that said "show image" stops asking for an upload once a file is attached."""
    document = _programmed()
    questions = [
        question.model_copy(update={"programming": ProgrammingSpec(images=["Pack shot"])})
        if question.id == "Q3"
        else question
        for question in document.questions
    ]
    document = document.model_copy(update={"questions": questions})
    _, before = _survey([], document)
    assert any(item.startswith("Q3: upload") for item in before)
    root, after = _survey([_media(question_id="Q3", filename="real.png")], document)
    title = _question(root, "Q3").find("title")
    assert [image.get("src") for image in title.iter("img")] == ["[rel real.png]"]
    assert not any(item.startswith("Q3: upload") for item in after)


def test_media_through_the_api_survive_saves_and_reach_the_xml(tmp_path) -> None:
    """Add a file and a link, keep them across an editor save, rebuild the XML, and remove."""
    with TestClient(create_app(_settings(tmp_path))) as client:
        project = create_project(client)
        pid = project["id"]
        _save_questionnaire(client, pid)
        assert client.post(f"/api/projects/{pid}/questionnaires/decipher").status_code == 200
        view = client.get(f"/api/projects/{pid}/media").json()
        q2 = next(item for item in view["questions"] if item["id"] == "Q2")
        assert [item["label"] for item in q2["answers"]] == ["Taste", "Price"]
        assert [item["code"] for item in q2["columns"]] == ["1", "2"]
        added = client.post(
            f"/api/projects/{pid}/media",
            data={"question_id": "Q1", "place": "answer", "code": "1", "alt": "Logo"},
            files={"file": ("Brand logo.PNG", _PNG, "image/png")},
        )
        assert added.status_code == 200, added.text
        assert "rebuilt" in added.json()["summary"]
        item = next(entry for entry in added.json()["questions"] if entry["id"] == "Q1")["media"][0]
        assert item["filename"] == "Brand_logo.png"
        linked = client.post(
            f"/api/projects/{pid}/media/link",
            json={"question_id": "Q3", "url": "https://youtu.be/aqz-KE-bpKQ", "alt": "Ad"},
        )
        assert linked.status_code == 200, linked.text
        assert "video link" in linked.json()["summary"]
        survey = _decipher_content(client, pid)
        assert "[rel Brand_logo.png]" in survey["xml"]
        assert "youtube-nocookie.com/embed/aqz-KE-bpKQ" in survey["xml"]
        assert [entry["filename"] for entry in survey["media_files"]] == ["Brand_logo.png"]
        download = client.get(f"/api/files/{item['file_id']}/download")
        assert download.content == _PNG
        # An editor save that knows nothing about media keeps them.
        saved = client.post(
            f"/api/projects/{pid}/questionnaires",
            json=_programmed().model_dump(mode="json", exclude={"media"}),
        )
        assert saved.status_code == 200, saved.text
        assert client.get(f"/api/projects/{pid}/media").json()["total"] == 2
        removed = client.delete(f"/api/projects/{pid}/media/{item['id']}")
        assert removed.status_code == 200, removed.text
        assert removed.json()["total"] == 1
        assert "[rel Brand_logo.png]" not in _decipher_content(client, pid)["xml"]


def test_unusable_files_links_and_places_are_refused(tmp_path) -> None:
    """Video files, other types, plain-http or unknown links, and unknown places are refused."""
    with TestClient(create_app(_settings(tmp_path))) as client:
        pid = create_project(client)["id"]
        _save_questionnaire(client, pid)

        def upload(name: str, data: dict | None = None):
            return client.post(
                f"/api/projects/{pid}/media",
                data={"question_id": "Q1", **(data or {})},
                files={"file": (name, _PNG, "application/octet-stream")},
            )

        video = upload("ad.mp4")
        assert video.status_code == 400 and "add it as a link" in video.text
        assert upload("song.wav").status_code == 400
        assert upload("brief.docx").status_code == 400
        wrong_code = upload("a.png", {"place": "answer", "code": "7"})
        assert wrong_code.status_code == 400 and "no answer with code 7" in wrong_code.text
        assert upload("a.png", {"question_id": "Q77"}).status_code == 404
        for url in ["http://youtu.be/aqz-KE-bpKQ", "https://example.com/page"]:
            refused = client.post(
                f"/api/projects/{pid}/media/link", json={"question_id": "Q1", "url": url}
            )
            assert refused.status_code == 400, url


def test_preview_screens_list_media_and_keep_the_answer_text() -> None:
    """The studio preview shows each file and link and keeps an answer's words after its image."""
    from app.engines.decipher_preview import step_preview
    from app.schemas.preview import PreviewAnswer

    program = _compiled(
        [
            _media(),
            _media(id="m2", filename="logo.png", place="answer", code="1", position="before"),
            _media(id="m3", url=_YOUTUBE, kind="video", alt="Ad"),
        ]
    )
    screen = step_preview(program.xml, {}, None)
    while screen.label != "Q1":
        screen = step_preview(program.xml, {"S1": PreviewAnswer(rows=["r2"])}, screen.label)
    assert [(item.place, item.filename or item.url, item.label) for item in screen.media] == [
        ("title", "pack.png", None),
        ("title", "https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ", None),
        ("row", "logo.png", "r1"),
    ]
    assert screen.media[1].embed and screen.media[1].alt == "Ad"
    assert screen.title == "Which brands have you bought?"
    assert screen.rows[0].text == "Northstar"


def test_upload_puts_media_in_the_static_folder_first(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Media go to the static folder before survey.xml, which refers to them."""
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"path": "selfserve/9/100"})
        location = "static" if b'name="location"\r\n\r\nstatic' in request.content else "root"
        calls.append((request.url.path.rsplit("/", 1)[-1], location))
        return httpx.Response(200, json={"filename": "ok"})

    _patch_transport(monkeypatch, handler)
    with TestClient(
        create_app(_settings(tmp_path, decipher_api_key=_API_KEY, decipher_api_base=_BASE))
    ) as client:
        pid = create_project(client)["id"]
        _save_questionnaire(client, pid)
        client.post(f"/api/projects/{pid}/questionnaires/decipher")
        client.post(
            f"/api/projects/{pid}/media",
            data={"question_id": "Q1"},
            files={"file": ("jingle.mp3", _MP3, "audio/mpeg")},
        )
        uploaded = client.post(f"/api/projects/{pid}/decipher/upload")
        assert uploaded.status_code == 200, uploaded.text
        assert _decipher_content(client, pid)["launch"] == "uploaded"
        assert _API_KEY not in json.dumps(_decipher_content(client, pid))
    assert calls == [("jingle.mp3", "static"), ("survey.xml", "root")]


def test_a_refused_media_file_is_reported_without_an_ai_fix(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Editing the XML cannot fix a file Decipher refuses, so the AI fix does not run."""
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"path": "selfserve/9/100"})
        if request.url.path.endswith("jingle.mp3"):
            return httpx.Response(400, json={"$error": "File not allowed in static directory"})
        return httpx.Response(200, json={"filename": "ok"})

    def _never(*args, **kwargs):
        asked.append("called")
        raise AssertionError("the AI fix should not run")

    _patch_transport(monkeypatch, handler)
    monkeypatch.setattr("app.services.decipher_program.ai_repair", _never)
    settings = _settings(tmp_path, decipher_api_key=_API_KEY, decipher_api_base=_BASE)
    settings = settings.model_copy(update={"openai_api_key": "unit-test-model-key"})
    with TestClient(create_app(settings)) as client:
        pid = create_project(client)["id"]
        _save_questionnaire(client, pid)
        client.post(f"/api/projects/{pid}/questionnaires/decipher")
        client.post(
            f"/api/projects/{pid}/media",
            data={"question_id": "Q1"},
            files={"file": ("jingle.mp3", _MP3, "audio/mpeg")},
        )
        client.post(f"/api/projects/{pid}/decipher/upload")
        survey = _decipher_content(client, pid)
        assert survey["launch"] == "failed"
        assert "Decipher rejected jingle.mp3" in survey["launch_message"]
    assert asked == []


def _edit_stored_xml(client: TestClient, pid: str, old: str, new: str) -> None:
    """Change the stored survey XML the way a programmer's hand edit would."""
    from app.repositories.records import ArtifactRepository

    session = client.app.state.session_factory()
    try:
        repo = ArtifactRepository(session)
        survey = repo.latest_of_type(pid, "decipher_survey")
        content = dict(survey.content)
        assert old in content["xml"]
        content["xml"] = content["xml"].replace(old, new, 1)
        repo.create(
            project_id=pid,
            artifact_type="decipher_survey",
            name="Decipher: edited",
            content=content,
            content_schema=survey.content_schema,
            created_by="user",
            artifact_id=survey.artifact_id,
            expected_version=survey.version,
        )
        session.commit()
    finally:
        session.close()


def test_media_goes_into_hand_edited_xml_without_a_rebuild(tmp_path) -> None:
    """A rebuild would wipe changes made after programming, so media is written into them."""
    with TestClient(create_app(_settings(tmp_path))) as client:
        pid = create_project(client)["id"]
        _save_questionnaire(client, pid)
        assert client.post(f"/api/projects/{pid}/questionnaires/decipher").status_code == 200
        assert _decipher_content(client, pid)["programmed_xml_sha256"]
        _edit_stored_xml(client, pid, "</survey>", "<html label='HAND_EDIT'>Kept</html>\n</survey>")
        added = client.post(
            f"/api/projects/{pid}/media",
            data={"question_id": "Q1", "alt": "Pack"},
            files={"file": ("pack.png", _PNG, "image/png")},
        )
        assert added.status_code == 200, added.text
        assert "changed after it was programmed" in added.json()["summary"]
        survey = _decipher_content(client, pid)
        assert "HAND_EDIT" in survey["xml"] and "[rel pack.png]" in survey["xml"]
        assert [entry["filename"] for entry in survey["media_files"]] == ["pack.png"]
        item = client.get(f"/api/projects/{pid}/media").json()["questions"]
        media_id = next(entry for entry in item if entry["id"] == "Q1")["media"][0]["id"]
        removed = client.delete(f"/api/projects/{pid}/media/{media_id}")
        assert removed.status_code == 200, removed.text
        survey = _decipher_content(client, pid)
        assert "HAND_EDIT" in survey["xml"] and "[rel pack.png]" not in survey["xml"]
        assert survey["media_files"] == []
        # Programming again on request replaces the changes, and says so.
        again = client.post(f"/api/projects/{pid}/questionnaires/decipher")
        assert "replaced changes made to the XML" in again.json()["summary"]
        assert "HAND_EDIT" not in _decipher_content(client, pid)["xml"]


def test_automatic_rebuilds_keep_hand_edited_xml(tmp_path) -> None:
    """Rebuilds after a design, to-do or module change refuse to replace edited XML."""
    from app.errors import AppError
    from app.services.decipher_program import program_decipher_survey

    with TestClient(create_app(_settings(tmp_path))) as client:
        pid = create_project(client)["id"]
        _save_questionnaire(client, pid)
        client.post(f"/api/projects/{pid}/questionnaires/decipher")
        session = client.app.state.session_factory()
        try:
            state = client.app.state
            # Unchanged XML is rebuilt as before.
            program_decipher_survey(
                session, state.storage, pid, state.settings, replace_edits=False
            )
            session.commit()
        finally:
            session.close()
        _edit_stored_xml(client, pid, "</survey>", "<html label='HAND_EDIT'>Kept</html>\n</survey>")
        session = client.app.state.session_factory()
        try:
            with pytest.raises(AppError) as refused:
                program_decipher_survey(
                    session, state.storage, pid, state.settings, replace_edits=False
                )
            assert refused.value.code == "xml_edited"
        finally:
            session.close()
        assert "HAND_EDIT" in _decipher_content(client, pid)["xml"]
