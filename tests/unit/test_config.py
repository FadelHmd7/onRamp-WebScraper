import pytest
from pydantic import ValidationError

from onramp_scraper.config import Settings


def test_defaults_point_at_compose_services(monkeypatch: pytest.MonkeyPatch) -> None:
    # CI sets these to localhost services; clear them to see the defaults.
    for name in ("DATABASE_URL", "REDIS_URL", "BROKER_URL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert "@postgres:5432" in settings.database_url
    assert settings.redis_url == "redis://redis:6379/0"
    assert "@rabbitmq:5672" in settings.broker_url


def test_environment_overrides_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REQUESTS_PER_SECOND", "2.5")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/1")
    settings = Settings(_env_file=None)
    assert settings.requests_per_second == 2.5
    assert settings.redis_url == "redis://localhost:6379/1"


def test_rejects_invalid_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REQUESTS_PER_SECOND", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_chunk_settings_default_to_both_and_search_the_small_one() -> None:
    settings = Settings(_env_file=None)
    assert settings.chunk_settings == ["small", "large"]
    assert settings.retrieval_setting == "small"


@pytest.mark.parametrize(
    ("variable", "value"),
    [("CHUNK_SETTINGS", '["huge"]'), ("CHUNK_SETTINGS", "[]"), ("RETRIEVAL_SETTING", "huge")],
)
def test_rejects_unknown_chunk_settings(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
