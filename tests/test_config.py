"""Configuration defaults are safe, and unsafe production config fails at startup."""

import asyncio

import pytest

from policylens.core.settings import ConfigError, Settings
from policylens.repositories.uploads import human_size
from policylens.services.health import check_health


def test_inngest_defaults_to_production_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INNGEST_DEV", raising=False)
    assert Settings().inngest_dev is False


def test_production_mode_without_keys_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("INNGEST_DEV", "INNGEST_SIGNING_KEY", "INNGEST_EVENT_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ConfigError, match="INNGEST_SIGNING_KEY, INNGEST_EVENT_KEY"):
        Settings().validate()


def test_production_mode_with_keys_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INNGEST_DEV", raising=False)
    monkeypatch.setenv("INNGEST_SIGNING_KEY", "signkey-test-0000")
    monkeypatch.setenv("INNGEST_EVENT_KEY", "eventkey-test-0000")
    settings = Settings()
    settings.validate()
    assert "signkey-test-0000" not in repr(settings)


def test_dev_mode_needs_no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INNGEST_DEV", "1")
    monkeypatch.delenv("INNGEST_SIGNING_KEY", raising=False)
    Settings().validate()


@pytest.mark.parametrize(("size", "text"), [(500, "500 bytes"), (512 * 1024, "512 KB"), (25 * 1024 * 1024, "25 MB")])
def test_human_size(size: int, text: str) -> None:
    assert human_size(size) == text


class _Probe:
    def __init__(self, result: bool | Exception) -> None:
        self.result = result

    async def check(self) -> bool:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_health_degrades_when_a_probe_fails_or_raises() -> None:
    probes = {"a": _Probe(True), "b": _Probe(False), "c": _Probe(RuntimeError("boom"))}
    result = asyncio.run(check_health("policylens", probes))
    assert result == {
        "status": "degraded",
        "service": "policylens",
        "dependencies": {"a": "up", "b": "down", "c": "down"},
    }


def test_health_ok_when_all_up() -> None:
    assert asyncio.run(check_health("s", {"a": _Probe(True)}))["status"] == "ok"
