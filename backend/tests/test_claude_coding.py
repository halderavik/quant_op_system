"""Coding roles call Claude. OpenAI probe does not treat those ids as missing."""

import sys
import types
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.agents.model_router import ModelRouter
from app.agents.sdk import run_structured
from app.config import Settings
from app.errors import AppError


class _Batch(BaseModel):
    """Stand-in for a coding batch."""

    label: str


def _reply(text: str, stop_reason: str = "end_turn") -> object:
    """A final Claude message with one text block."""
    return types.SimpleNamespace(
        stop_reason=stop_reason, content=[types.SimpleNamespace(type="text", text=text)]
    )


class _Stream:
    """Context manager returned by the fake ``beta.messages.stream``."""

    def __init__(self, message: object) -> None:
        self.message = message

    def __enter__(self) -> "_Stream":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def get_final_message(self) -> object:
        return self.message


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    """Build settings that do not touch the developer .env values passed as init args.

    Args:
        tmp_path: Pytest temporary directory.
        **overrides: Settings fields to replace.

    Returns:
        Isolated settings.
    """
    values: dict[str, object] = {
        "openai_api_key": "sk-openai",
        "anthropic_api_key": "sk-ant-test",
        "database_url": f"sqlite:///{(tmp_path / 'studio.db').as_posix()}",
        "storage_root": tmp_path / "storage",
        "session_db_path": tmp_path / "sessions.db",
        "cors_origins": "http://localhost:5173",
        "model_orchestrator": "gpt-6.1-sol",
        "model_questionnaire": "gpt-6.1-sol",
        "model_tabspec": "gpt-6.1-sol",
        "model_analysis": "gpt-6.1-sol",
        "model_coding": "claude-sonnet-5-5",
        "model_validator": "gpt-6.1-sol",
        "model_general": "gpt-6.1-sol",
        "model_fallback": "gpt-6.1-sol",
    }
    values.update(overrides)
    return Settings(**values)


def _install_anthropic(monkeypatch: pytest.MonkeyPatch, messages: object) -> None:
    """Point the Anthropic import at a fake client.

    Args:
        monkeypatch: Pytest monkeypatch.
        messages: Object with a parse method.
    """
    module = types.ModuleType("anthropic")

    class Anthropic:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key
            self.beta = types.SimpleNamespace(messages=messages)

    module.Anthropic = Anthropic
    monkeypatch.setitem(sys.modules, "anthropic", module)


@pytest.mark.asyncio
async def test_coding_role_calls_claude_sonnet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A coding role sends the Claude model id with a JSON schema and returns the validated batch."""
    captured: dict[str, object] = {}

    class Messages:
        def stream(self, **kwargs: object) -> _Stream:
            captured.update(kwargs)
            return _Stream(_reply('{"label": "coded"}'))

    _install_anthropic(monkeypatch, Messages())
    result = await run_structured(
        _settings(tmp_path),
        name="Open-end coding specialist",
        instructions="Use only supplied code ids.",
        prompt="row 1: faster shipping",
        output_type=_Batch,
        role="coding",
        session_id="session-1",
    )
    assert result.label == "coded"
    assert captured["model"] == "claude-sonnet-5-5"
    schema = captured["output_config"]["format"]["schema"]
    assert schema["additionalProperties"] is False and "label" in schema["properties"]
    assert captured["fallbacks"] == "default"


@pytest.mark.asyncio
async def test_schema_too_large_goes_in_the_instructions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When Claude cannot compile the schema, it is sent in the instructions and the answer is validated."""
    calls: list[dict[str, object]] = []

    class Messages:
        def stream(self, **kwargs: object) -> _Stream:
            calls.append(kwargs)
            if "format" in kwargs["output_config"]:
                raise RuntimeError("The compiled grammar is too large")
            if len(calls) == 2:
                return _Stream(_reply('Here you go: {"wrong": 1}'))
            return _Stream(_reply('```json\n{"label": "fixed"}\n```'))

    _install_anthropic(monkeypatch, Messages())

    class _Large(_Batch):
        """A separate type so the remembered too-large set starts empty."""

    result = await run_structured(
        _settings(tmp_path),
        name="Open-end coding specialist",
        instructions="Use only supplied code ids.",
        prompt="row 1",
        output_type=_Large,
        role="coding",
        session_id="session-1",
    )
    assert result.label == "fixed"
    assert len(calls) == 3
    assert "JSON schema" in calls[1]["system"]


@pytest.mark.asyncio
async def test_coding_without_anthropic_key_does_not_call_openai(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Claude coding role with a blank key fails before any provider call."""

    def _boom(api_key: str) -> None:
        raise AssertionError(api_key)

    module = types.ModuleType("anthropic")
    module.Anthropic = _boom
    monkeypatch.setitem(sys.modules, "anthropic", module)
    with pytest.raises(AppError) as caught:
        await run_structured(
            _settings(tmp_path, anthropic_api_key="  ", model_backup_enabled=False),
            name="Open-end coding specialist",
            instructions="Use only supplied code ids.",
            prompt="row 1",
            output_type=_Batch,
            role="coding",
            session_id="session-1",
        )
    assert caught.value.code == "missing_api_key"


@pytest.mark.asyncio
async def test_claude_failure_does_not_fall_back_to_openai(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Claude API error stays a model error and does not switch providers."""

    class Messages:
        def stream(self, **kwargs: object) -> object:
            raise RuntimeError("overloaded")

    _install_anthropic(monkeypatch, Messages())
    with pytest.raises(AppError) as caught:
        await run_structured(
            _settings(tmp_path, model_backup_enabled=False),
            name="Open-end coding specialist",
            instructions="Use only supplied code ids.",
            prompt="row 1",
            output_type=_Batch,
            role="coding",
            session_id="session-1",
        )
    assert caught.value.code == "model_error"
    assert "RuntimeError" in caught.value.message


def test_probe_does_not_mark_claude_missing_when_the_key_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The OpenAI account list is not expected to contain the coding model."""

    class Models:
        def list(self) -> list[object]:
            return [types.SimpleNamespace(id="gpt-6.1-sol")]

    class Client:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key
            self.models = Models()

    monkeypatch.setattr("openai.OpenAI", Client)
    result = ModelRouter(_settings(tmp_path)).probe()
    assert result["available"] is True
    assert result["missing_models"] == []
    assert result["configured"]["coding"] == "claude-sonnet-5-5"


def test_probe_reports_claude_when_the_anthropic_key_is_blank(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A coding model cannot be used until the Anthropic key is present."""

    class Models:
        def list(self) -> list[object]:
            return [types.SimpleNamespace(id="gpt-6.1-sol")]

    class Client:
        def __init__(self, api_key: str) -> None:
            self.models = Models()

    monkeypatch.setattr("openai.OpenAI", Client)
    result = ModelRouter(_settings(tmp_path, anthropic_api_key="")).probe()
    assert result["available"] is False
    assert result["missing_models"] == ["claude-sonnet-5-5"]


def test_probe_hides_the_key_when_openai_listing_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed account listing names the error class and not the key."""

    class Client:
        def __init__(self, api_key: str) -> None:
            raise RuntimeError(f"rejected {api_key}")

    monkeypatch.setattr("openai.OpenAI", Client)
    result = ModelRouter(_settings(tmp_path)).probe()
    assert result["available"] is False
    assert "RuntimeError" in result["reason"]
    assert "sk-openai" not in result["reason"]
    assert "sk-ant-test" not in result["reason"]


@pytest.mark.asyncio
async def test_out_of_credits_falls_back_to_the_other_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider failure retries once on the other provider and records a note for the reply."""
    from app.agents import sdk

    class Messages:
        def stream(self, **kwargs: object) -> object:
            raise RuntimeError("Error code: 400 - Your credit balance is too low")

    _install_anthropic(monkeypatch, Messages())
    calls: list[str] = []

    async def _openai(settings, **kwargs):
        calls.append(kwargs["model"])
        return _Batch(label="from backup")

    monkeypatch.setattr(sdk, "_run_openai", _openai)
    notes = sdk.start_model_notes()
    result = await run_structured(
        _settings(tmp_path),
        name="Open-end coding specialist",
        instructions="Use only supplied code ids.",
        prompt="row 1",
        output_type=_Batch,
        role="coding",
        session_id="session-1",
    )
    assert result.label == "from backup"
    assert calls == ["gpt-5.4-mini"]
    assert notes and "was used instead" in notes[0]


@pytest.mark.asyncio
async def test_a_bad_answer_does_not_switch_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An answer that does not fit the schema is not a provider failure."""
    from app.agents import sdk

    class Messages:
        def stream(self, **kwargs: object) -> _Stream:
            return _Stream(_reply("not json at all"))

    _install_anthropic(monkeypatch, Messages())

    async def _openai(settings, **kwargs):
        raise AssertionError("should not switch")

    monkeypatch.setattr(sdk, "_run_openai", _openai)
    with pytest.raises(AppError):
        await run_structured(
            _settings(tmp_path),
            name="Open-end coding specialist",
            instructions="Use only supplied code ids.",
            prompt="row 1",
            output_type=_Batch,
            role="coding",
            session_id="session-1",
        )
