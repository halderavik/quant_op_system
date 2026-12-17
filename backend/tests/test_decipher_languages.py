"""Multi-language surveys: Decipher resource ids, language files, translator sheets, routes."""

import io
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.engines.decipher import compile_decipher
from app.engines.decipher_languages import (
    apply_languages,
    keys_of_xml,
    language_file,
    placeholders,
    read_workbook,
    report,
)
from app.schemas.questionnaire import (
    Option,
    Question,
    Questionnaire,
    SurveyLanguage,
    Translation,
)
from app.services.survey_languages import english_left, language_url, translated_exits
from tests.conftest import create_project

DECLINE = Option(code=99, label="Prefer not to answer this question, or not sure which one applies")


def _document(**extra: object) -> Questionnaire:
    def single(qid: str, text: str) -> Question:
        return Question(
            id=qid,
            type="single_select",
            text=text,
            options=[Option(code=1, label="Yes"), Option(code=2, label="No"), DECLINE],
        )

    return Questionnaire(
        id="lang",
        title="Lang",
        questions=[
            single("Q1", "Do you own a car?"),
            single("Q2", "Do you own a bike?"),
            single("Q3", "Do you own a boat?"),
        ],
        **extra,
    )


def _sheet(rows: list[list[str]]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append(["Resource", "Primary Language", "Translation"])
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_keys_use_decipher_resource_ids_and_skip_shared_rows() -> None:
    keys = {key.key: key for key in keys_of_xml(compile_decipher(_document()).xml)}
    assert keys["Q1,title"].original == "Do you own a car?"
    # Short answers stay on their rows; only long repeated wording becomes a <res>.
    assert keys["Q1,r1,cdata"].original == "Yes"
    assert not any(key.startswith("txt_yes") for key in keys)
    assert "general,name" in keys
    assert "samplesources,0,exit:qualified,cdata" in keys
    # "Prefer not to answer this question, or not sure which one applies" is a shared <res>: translated once, not per question.
    shared = [key for key in keys.values() if key.original == "Prefer not to answer this question, or not sure which one applies"]
    assert len(shared) == 1 and shared[0].kind == "shared text"
    assert not any(key.startswith("Q1,r") and key.endswith(("r3,cdata", "r99,cdata")) for key in keys)
    plain = {key.key for key in keys_of_xml(compile_decipher(_document(use_resources=False)).xml)}
    assert "Q1,r1,cdata" in plain


def test_language_file_keeps_only_translations_of_the_current_wording() -> None:
    keys = keys_of_xml(compile_decipher(_document()).xml)
    translations = {
        "Q1,title": Translation(text="¿Tiene coche?", original="Do you own a car?"),
        "Q2,title": Translation(text="¿Tiene bici?", original="Do you own a bicycle?"),
    }
    text = language_file(keys, translations)
    root = ET.fromstring(text)
    items = {item.get("id"): (item.get("o"), item.text) for item in root}
    assert items == {"Q1,title": ("Do you own a car?", "¿Tiene coche?")}
    found = report(keys, translations)
    assert found.translated == 1
    assert found.outdated == ["Q2,title"]
    assert len(found.missing) == found.total - 2


def test_build_sets_languages_and_writes_language_files() -> None:
    document = _document(
        languages=[SurveyLanguage(name="spanish", label="Spanish"), SurveyLanguage(name="hebrew")],
        translations={
            "spanish": {"Q1,title": Translation(text="¿Tiene coche?", original="Do you own a car?")}
        },
    )
    program = compile_decipher(document)
    root = ET.fromstring(program.xml.split("?>", 1)[1])
    assert root.get("otherLanguages") == "spanish,hebrew"
    style = next(item for item in root.iter("style") if item.get("cond"))
    assert style.get("cond") == "decLang in ['hebrew']"
    assert set(program.language_files) == {"spanish.xml", "hebrew.xml"}
    assert "¿Tiene coche?" in program.language_files["spanish.xml"]
    assert any(
        "Spanish:" in warning and "not translated" in warning for warning in program.warnings
    )


def test_no_languages_changes_nothing() -> None:
    survey = ET.Element("survey")
    apply_languages(survey, [])
    assert survey.get("otherLanguages") is None
    assert compile_decipher(_document()).language_files == {}


def test_placeholders_must_survive_translation() -> None:
    assert placeholders("Hi ${Q1.r1.text} [pipe: Q2]") == ["${Q1.r1.text}", "[pipe: Q2]"]
    keys = keys_of_xml(
        "<survey name='S'><radio label='Q1'><title>About [pipe: B1]?</title>"
        "<row label='r1'>Yes</row></radio></survey>"
    )
    result = read_workbook(
        _sheet(
            [
                ["Q1,title", "About [pipe: B1]?", "¿Sobre [pipe: B1]?"],
                ["Q1,r1,cdata", "Yes", ""],
                ["Q9,title", "Gone", "Ido"],
            ]
        ),
        keys,
    )
    assert set(result.accepted) == {"Q1,title"}
    assert result.unknown == ["Q9,title"] and result.blank == 1
    broken = read_workbook(_sheet([["Q1,title", "About [pipe: B1]?", "¿Sobre esto?"]]), keys)
    assert broken.broken == ["Q1,title"] and not broken.accepted


def test_sheet_must_have_decipher_columns() -> None:
    book = Workbook()
    book.active.append(["Key", "Text"])
    buffer = io.BytesIO()
    book.save(buffer)
    try:
        read_workbook(buffer.getvalue(), [])
    except ValueError as exc:
        assert "Resource" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected a ValueError")


def test_live_helpers_read_language_pages() -> None:
    assert (
        language_url("https://x.test/survey/selfserve/1?list=2&decLang=french", "spanish")
        == "https://x.test/survey/selfserve/1?list=2&decLang=spanish"
    )
    keys = keys_of_xml(compile_decipher(_document()).xml)
    translations = {
        "Q1,title": {"text": "¿Tiene coche?", "original": "Do you own a car?"},
        "samplesources,0,exit:qualified,cdata": {
            "text": "Gracias.",
            "original": next(k.original for k in keys if k.key.endswith("exit:qualified,cdata")),
        },
    }
    assert english_left(keys, translations, "Do you own a car? Yes No") == ["Q1,title"]
    assert english_left(keys, translations, "¿Tiene coche? Yes No") == []
    assert translated_exits(keys, translations)["completed"] == "Gracias."


def test_languages_routes_set_export_import_and_keep_settings(client: TestClient) -> None:
    project = create_project(client)
    pid = project["id"]
    saved = client.post(
        f"/api/projects/{pid}/questionnaires", json=_document().model_dump(mode="json")
    )
    assert saved.status_code == 200, saved.text
    assert client.post(f"/api/projects/{pid}/questionnaires/decipher").status_code == 200
    state = client.get(f"/api/projects/{pid}/decipher/languages").json()
    assert state["programmed"] and state["languages"] == []
    assert any(item["name"] == "spanish" for item in state["available"])
    bad = client.put(f"/api/projects/{pid}/decipher/languages", json={"languages": ["klingon"]})
    assert bad.status_code == 400
    state = client.put(
        f"/api/projects/{pid}/decipher/languages", json={"languages": ["spanish"]}
    ).json()
    assert state["languages"][0]["name"] == "spanish"
    assert state["languages"][0]["translated"] == 0

    sheet = client.get(f"/api/projects/{pid}/decipher/languages/spanish/sheet")
    assert sheet.status_code == 200
    rows = list(load_workbook(io.BytesIO(sheet.content)).active.iter_rows(values_only=True))
    assert rows[0] == ("Resource", "Primary Language", "Translation")
    filled = _sheet([[row[0], row[1], "ES " + row[1]] for row in rows[1:] if row[0] == "Q1,title"])
    imported = client.post(
        f"/api/projects/{pid}/decipher/languages/spanish/sheet",
        files={"file": ("es.xlsx", filled, "application/octet-stream")},
    ).json()
    assert imported["accepted"] == 1
    assert imported["state"]["languages"][0]["translated"] == 1

    # A questionnaire save that does not mention languages (a drafting revision) keeps them.
    revision = _document().model_dump(
        mode="json", exclude={"languages", "translations", "use_resources"}
    )
    client.post(f"/api/projects/{pid}/questionnaires", json=revision)
    client.post(f"/api/projects/{pid}/questionnaires/decipher")
    artifacts = client.get(f"/api/projects/{pid}/artifacts").json()
    questionnaire = next(a for a in artifacts if a["type"] == "questionnaire")
    content = questionnaire["latest"]["content"]
    assert content["languages"][0]["name"] == "spanish"
    assert content["translations"]["spanish"]["Q1,title"]["text"] == "ES Do you own a car?"
    survey = next(a for a in artifacts if a["type"] == "decipher_survey")
    assert "ES Do you own a car?" in survey["latest"]["content"]["language_files"]["spanish.xml"]

    not_used = client.post(f"/api/projects/{pid}/decipher/languages/french/draft")
    assert not_used.status_code == 400
    live = client.post(f"/api/projects/{pid}/decipher/languages/spanish/live")
    assert live.status_code == 400


def test_a_language_fills_from_the_questionnaire_translation(client: TestClient) -> None:
    from app.services.translation import _save

    pid = create_project(client)["id"]
    client.post(f"/api/projects/{pid}/questionnaires", json=_document().model_dump(mode="json"))
    client.post(f"/api/projects/{pid}/questionnaires/decipher")
    client.put(f"/api/projects/{pid}/decipher/languages", json={"languages": ["spanish"]})
    session = client.app.state.session_factory()
    try:
        saved = _save(
            session,
            pid,
            {
                "language": "Spanish",
                "status": "draft",
                "segments": [
                    {
                        "key": "Q1.text",
                        "source": "Do you own a car?",
                        "text": "¿Tiene coche?",
                        "state": "edited",
                    },
                    {"key": "Q1.opt.1", "source": "Yes", "text": "Sí", "state": "machine"},
                ],
            },
            None,
            None,
        )
        session.commit()
        assert saved is not None
    finally:
        session.close()
    state = client.get(f"/api/projects/{pid}/decipher/languages").json()
    assert [item["language"] for item in state["translations"]] == ["Spanish"]
    translation_id = state["translations"][0]["id"]
    filled = client.post(
        f"/api/projects/{pid}/decipher/languages/spanish/from-translation",
        json={"translation_id": translation_id},
    ).json()
    spanish = filled["state"]["languages"][0]
    # "Yes" sits on each question's row (too short for a shared resource), so one
    # translated segment fills Q1, Q2 and Q3.
    assert filled["filled"] == 4
    assert spanish["translated"] == 4 and spanish["machine"] == 3
    wrong = client.post(
        f"/api/projects/{pid}/decipher/languages/spanish/from-translation",
        json={"translation_id": "nope"},
    )
    assert wrong.status_code == 404
