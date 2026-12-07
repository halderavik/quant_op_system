"""Editing a survey that is already collecting data: what breaks it, the repairs, the upload gate."""

import pytest

from app.engines import live_edit_check as check
from app.errors import AppError
from app.services import decipher_program


def _survey(body: str, state: str = "live") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<survey name="Test" state="{state}" compat="153">\n{body}\n</survey>'
    )


_Q1 = """<radio label="Q1"><title>Which brand do you use most?</title>
<row label="r1">Northstar</row><row label="r2">Brightway</row><row label="r3">Other</row></radio>"""
_Q2 = """<number label="Q2" size="3"><title>How old are you?</title></number>"""
_LIVE = _survey(_Q1 + "\n" + _Q2)


def _kinds(new_body: str, level: str) -> list[str]:
    report = check.check_live_edit(_LIVE, _survey(new_body, "testing"))
    return [change.kind for change in report.changes if change.level == level]


def test_the_same_survey_has_no_changes() -> None:
    report = check.check_live_edit(_LIVE, _survey(_Q1 + _Q2, "testing"))
    assert report.changes == []
    assert check.change_log(report) == "Nothing changes for respondents."


def test_removing_a_question_or_an_answer_is_blocked_and_repairable() -> None:
    assert _kinds(_Q1, "block") == ["question_removed"]
    fewer = _Q1.replace('<row label="r2">Brightway</row>', "")
    report = check.check_live_edit(_LIVE, _survey(fewer + _Q2, "testing"))
    assert [c.kind for c in report.blocked] == ["row_removed"]
    assert report.unrepairable == []


def test_a_type_change_a_new_meaning_and_a_moved_value_are_blocked() -> None:
    as_text = _Q2.replace("<number", "<text").replace("</number>", "</text>")
    assert "type_changed" in _kinds(_Q1 + as_text, "block")
    swapped = _Q1.replace(">Brightway<", ">Do not use any brand<")
    report = check.check_live_edit(_LIVE, _survey(swapped + _Q2, "testing"))
    assert [c.kind for c in report.blocked] == ["row_meaning"]
    assert report.unrepairable and "new code" in report.unrepairable[0].message
    valued_live = _survey(_Q1.replace('label="r1"', 'label="r1" value="1"') + _Q2)
    moved = _Q1.replace('label="r1"', 'label="r1" value="9"')
    report = check.check_live_edit(valued_live, _survey(moved + _Q2, "testing"))
    assert [c.kind for c in report.blocked] == ["row_value"]


def test_wording_new_questions_and_answers_among_others_are_warnings() -> None:
    worded = _Q1.replace("use most?", "use most often?").replace(">Other<", ">Other brand<")
    q3 = '<text label="Q3"><title>Why?</title></text>'
    warned = _kinds(worded + q3 + _Q2, "warn")
    assert warned.count("wording") == 2 and "question_added" in warned
    middle = _Q1.replace('<row label="r3">', '<row label="r4">Eastwind</row><row label="r3">')
    assert _kinds(middle + _Q2, "warn") == ["row_added"]
    report = check.check_live_edit(_LIVE, _survey(worded + _Q2, "testing"))
    assert check.change_log(report).startswith("Changes for respondents")


def test_answers_at_the_end_hidden_and_virtual_questions_and_css_are_safe() -> None:
    at_end = _Q1.replace("</radio>", '<row label="r4">Eastwind</row></radio>')
    hidden = '<text label="hZip" where="execute"><title>zip</title></text>'
    virtual = '<radio label="vAge"><title>Age</title><virtual>pass</virtual><row label="r1">Young</row></radio>'
    styled = "<style name='respview.client.css'><![CDATA[ .x{} ]]></style>"
    safe = _kinds(at_end + _Q2 + hidden + virtual + styled, "safe")
    assert sorted(safe) == ["hidden_added", "row_added", "style", "virtual_added"]


def test_repair_keeps_removed_questions_answers_values_and_old_labels() -> None:
    renamed = _Q1.replace('label="Q1"', 'label="QBrand"').replace(
        '<row label="r2">Brightway</row>', ""
    )
    condition = '<text label="Q9" cond="QBrand.r1"><title>Why Northstar?</title></text>'
    new = _survey(renamed + condition, "testing")
    report = check.check_live_edit(_LIVE, new)
    assert {c.kind for c in report.blocked} == {"renamed", "question_removed", "row_removed"}
    repaired, done = check.repair(_LIVE, new)
    assert check.check_live_edit(_LIVE, repaired).blocked == []
    assert 'label="QBrand"' not in repaired and 'cond="Q1.r1"' in repaired
    assert '<number label="Q2" size="3" cond="0">' in repaired
    assert '<row label="r2" cond="0">Brightway</row>' in repaired
    assert len(done) == 3
    valued_live = _survey(_Q1.replace('label="r1"', 'label="r1" value="1"') + _Q2)
    moved = _survey(_Q1.replace('label="r1"', 'label="r1" value="9"') + _Q2, "testing")
    fixed, _ = check.repair(valued_live, moved)
    assert 'label="r1" value="1"' in fixed


def test_removing_a_virtual_question_is_only_a_warning() -> None:
    virtual = '<radio label="vAge"><title>Age</title><virtual>pass</virtual><row label="r1">Young</row></radio>'
    live = _survey(_Q1 + _Q2 + virtual)
    report = check.check_live_edit(live, _survey(_Q1 + _Q2, "testing"))
    assert [(c.level, c.kind) for c in report.changes] == [("warn", "virtual_removed")]


def test_repair_refuses_cdata_and_state_is_kept() -> None:
    with pytest.raises(ValueError):
        check.repair(_LIVE, _survey("<html><![CDATA[<video/>]]></html>", "testing"))
    assert check.live_state(_LIVE) == "live"
    assert check.live_state("not xml") == ""
    kept = check.keep_state(_survey(_Q1, "testing"), "live")
    assert 'state="live"' in kept and "testing" not in kept


def _gate(monkeypatch: pytest.MonkeyPatch, live: bool = True) -> None:
    status = {
        "live": live,
        "state": "live" if live else "testing",
        "respondents": {"completed": 12},
        "xml": _LIVE,
    }
    monkeypatch.setattr("app.services.live_edit.live_status", lambda settings, path: status)


def test_the_upload_gate_refuses_repairs_or_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    _gate(monkeypatch)
    broken = _survey(_Q1, "testing")
    with pytest.raises(AppError) as refused:
        decipher_program._live_gate(None, "selfserve/1/2", broken, "check")
    assert refused.value.code == "live_edit_blocked" and refused.value.status_code == 409
    xml, record = decipher_program._live_gate(None, "selfserve/1/2", broken, "repair")
    assert 'state="live"' in xml and 'label="Q2"' in xml
    assert record["repairs"] and record["overridden"] == []
    xml, record = decipher_program._live_gate(None, "selfserve/1/2", broken, "override")
    assert 'label="Q2"' not in xml and record["overridden"]
    assert record["respondents"] == {"completed": 12}
    safe = _survey(_Q1 + _Q2, "testing")
    xml, record = decipher_program._live_gate(None, "selfserve/1/2", safe, "check")
    assert 'state="live"' in xml and record["overridden"] == []


def test_a_survey_that_is_not_live_uploads_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    _gate(monkeypatch, live=False)
    broken = _survey(_Q1, "testing")
    assert decipher_program._live_gate(None, "selfserve/1/2", broken, "check") == (broken, None)
    assert decipher_program._live_gate(None, None, broken, "check") == (broken, None)
