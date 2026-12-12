"""Live checks of stored values: each tagged respondent's record is read from the data."""

import asyncio
from typing import Any

from app.config import Settings
from app.engines.request_check import Labels, Run
from app.schemas.programming_request import Expectation, RequestCheck, ScriptedAnswer
from app.services import live_respondent as live

XML = """<?xml version="1.0" encoding="UTF-8"?>
<survey name="t" alt="t" compat="153"><radio label="Q1"><title>Q1</title>
<row label="r1" value="1">A</row><row label="r2" value="2">B</row></radio>
<radio label="hSEG" optional="1" where="execute,survey,report"><title>Seg</title>
<row label="r1" value="1">One</row><row label="r2" value="2">Two</row></radio></survey>"""
LABELS = Labels({"Q1": "Q1", "hSEG": "hSEG", "hTYPE": "hTYPE"}, {"hTYPE": {"2": "r2"}}, {})


def _check(value: str, kind: str = "value") -> RequestCheck:
    return RequestCheck(
        name=f"segment {value}",
        answers=[ScriptedAnswer(question="Q1", codes=["1"])],
        expect=[Expectation(kind=kind, question="hSEG", value=value)],
    )


def test_the_tag_finds_only_its_own_record() -> None:
    url = live.tagged("https://x.test/survey/selfserve/1/2", "abc")
    assert url.endswith("?qos_run=abc")
    assert live.tagged("https://x.test/survey/a?list=8", "abc").endswith("&qos_run=abc")
    rows = [
        {"url": "https://x.test/survey/a?qos_run=abcd", "hSEG": "2"},
        {"url": "https://x.test/survey/a?qos_run=abc&x=1", "hSEG": "1"},
    ]
    assert live.record_for(rows, "abc")["hSEG"] == "1"
    assert live.record_for(rows, "zzz") is None


def test_stored_values_single_number_and_multiple() -> None:
    single = Expectation(kind="value", question="hSEG", value="2")
    assert live.stored_value_problem({"hSEG": "2"}, single, "hSEG", LABELS) is None
    assert live.stored_value_problem({"hSEG": "2.0"}, single, "hSEG", LABELS) is None
    assert "not 2" in live.stored_value_problem({"hSEG": "1"}, single, "hSEG", LABELS)
    ticked = Expectation(kind="value", question="hTYPE", value="2")
    assert live.stored_value_problem({"hTYPEr2": "1"}, ticked, "hTYPE", LABELS) is None
    assert "not ticked" in live.stored_value_problem({"hTYPEr2": "0"}, ticked, "hTYPE", LABELS)
    assert "no hTYPE" in live.stored_value_problem({}, ticked, "hTYPE", LABELS)


def _fake_browser(monkeypatch: Any, seen: list[str]) -> None:
    class Browser:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *exc: object) -> None:
            return None

    async def respondent(browser: Any, url: str, *args: Any, **kwargs: Any) -> live.LiveRun:
        seen.append(url)
        return live.LiveRun(run=Run(asked=["Q1"], completed=True), ending="completed", pages=2)

    monkeypatch.setattr(live, "_browser", Browser)
    monkeypatch.setattr(live, "_one_respondent", respondent)


def test_live_checks_judge_stored_values_from_the_data(monkeypatch: Any) -> None:
    seen: list[str] = []
    _fake_browser(monkeypatch, seen)

    def rows() -> list[dict[str, Any]]:
        # The first respondent was typed 2, the second 1 (so its check fails).
        return [
            {"url": seen[0], "hSEG": "2"},
            {"url": seen[1], "hSEG": "1"},
        ]

    checks = [_check("2"), _check("2"), _check("", kind="completed")]
    results, _ = asyncio.run(
        live.run_live_checks("https://x.test/survey/s/1/2", XML, checks, LABELS, read_rows=rows)
    )
    assert [r.status for r in results] == ["passed", "failed", "passed"]
    assert "Stored values checked" in results[0].detail
    assert "hSEG is '1' in the data" in results[1].detail
    # Only respondents whose check reads a stored value are tagged.
    assert "qos_run=" in seen[0] and "qos_run=" in seen[1] and "qos_run=" not in seen[2]


def test_a_record_missing_from_the_data_is_not_simulated(monkeypatch: Any) -> None:
    _fake_browser(monkeypatch, [])
    results, _ = asyncio.run(
        live.run_live_checks(
            "https://x.test/survey/s/1/2", XML, [_check("2")], LABELS, read_rows=list, wait=0
        )
    )
    assert results[0].status == "not_simulated" and "not in the data yet" in results[0].detail
    # Without a data reader the old answer stays.
    results, _ = asyncio.run(
        live.run_live_checks("https://x.test/survey/s/1/2", XML, [_check("2")], LABELS)
    )
    assert results[0].status == "not_simulated" and "cannot read it" in results[0].detail


def test_the_data_reader_needs_a_key_and_a_survey_link() -> None:
    assert live.data_reader(Settings(decipher_api_key=""), "https://x.test/survey/s/1/2") is None
    keyed = Settings(decipher_api_key="test-key")
    assert live.data_reader(keyed, "https://x.test/other/s/1/2") is None
    assert live.data_reader(keyed, "https://x.test/survey/selfserve/1/2") is not None
