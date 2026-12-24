import pytest

from app import config


def _valid_config(monkeypatch):
    monkeypatch.setattr(config, "JWT_SECRET", "unit-test-secret-that-is-at-least-32-characters")
    monkeypatch.setattr(config, "ADMIN_EMAIL", "admin@example.test")
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "StrongAdminPass123!")
    monkeypatch.setattr(config, "JWT_EXPIRE_HOURS", 12)
    monkeypatch.setattr(config, "CORS_ORIGINS", ["https://app.example.test"])


def test_startup_config_accepts_strong_explicit_values(monkeypatch):
    _valid_config(monkeypatch)
    config.validate_startup_config()


@pytest.mark.parametrize(
    ("attribute", "value", "message"),
    [
        ("JWT_SECRET", "", "JWT_SECRET is required"),
        ("JWT_SECRET", "too-short", "at least 32 characters"),
        ("JWT_SECRET", "changemechangemechangemechangeme", "known placeholder"),
        ("ADMIN_PASSWORD", "weakpassword", "at least 12 characters"),
        ("ADMIN_PASSWORD", "NoDigitsOrSpecial", "contain a digit"),
        ("ADMIN_PASSWORD", "NoSpecial123", "contain a special character"),
        ("JWT_EXPIRE_HOURS", 0, "between 1 and 24"),
        ("JWT_EXPIRE_HOURS", 25, "between 1 and 24"),
        ("CORS_ORIGINS", ["*"], "must not use wildcard"),
        ("CORS_ORIGINS", [], "explicit origins"),
    ],
)
def test_startup_config_rejects_unsafe_values(monkeypatch, attribute, value, message):
    _valid_config(monkeypatch)
    monkeypatch.setattr(config, attribute, value)
    with pytest.raises(RuntimeError, match=message):
        config.validate_startup_config()
