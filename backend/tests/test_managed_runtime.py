from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.logging import _ProductFlowFormatter
from productflow_backend.infrastructure.managed_runtime import queue_namespace, require_mock


@pytest.mark.parametrize("app_env", [None, "development", "verification"])
def test_unregistered_development_refuses_before_dotenv_load(monkeypatch, tmp_path, app_env):
    monkeypatch.delenv("PF_RUNTIME_CONTRACT", raising=False)
    monkeypatch.delenv("M101_MANIFEST", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    if app_env is not None:
        monkeypatch.setenv("APP_ENV", app_env)
    (tmp_path / ".env").write_text("APP_ENV=production\nDATABASE_URL=sqlite:///WRONG\n")
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="已登记"):
            get_settings()
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("app_env", ["test", "production"])
def test_explicit_test_and_production_configuration_still_loads(configured_env, monkeypatch, app_env):
    monkeypatch.delenv("PF_RUNTIME_CONTRACT", raising=False)
    monkeypatch.delenv("M101_MANIFEST", raising=False)
    monkeypatch.setenv("APP_ENV", app_env)
    get_settings.cache_clear()
    try:
        assert get_settings().app_env == app_env
    finally:
        get_settings.cache_clear()


def test_offline_tests_do_not_load_workspace_dotenv(configured_env, monkeypatch, tmp_path):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("LOG_LEVEL=ERROR\n")
    get_settings.cache_clear()
    try:
        assert get_settings().log_level == "INFO"
    finally:
        get_settings.cache_clear()


@pytest.fixture()
def managed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    code = Path(__file__).resolve().parents[2]
    contract = {"id": "unit", "mock_only": True, "source_sha": "a" * 40, "role": "worker",
                "code_root": str(code), "database_port": 39100, "ports": {"api": 39101, "redis": 39103},
                "database": {"name": "pf_unit", "app": "pf_unit_app"}, "storage": str(tmp_path / "storage"),
                "queue_namespace": "pf_unit"}
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(contract))
    expected = {"database_url": "postgresql+psycopg://pf_unit_app:private@127.0.0.1:39100/pf_unit",
                "redis_url": "redis://pf_app:private@127.0.0.1:39103/0", "storage_root": contract["storage"],
                "app_port": 39101}
    for key, value in {
        "PF_RUNTIME_CONTRACT": path, "PF_RUNTIME_ENV": "unit", "PF_RUNTIME_SHA": "a" * 40,
        "PF_RUNTIME_ROLE": "worker", "PF_RUNTIME_EXPECTED": json.dumps(expected),
        "ADMIN_ACCESS_KEY": "private-admin", "SETTINGS_ACCESS_TOKEN": "private-settings",
        "SESSION_SECRET": "private-session-secret", "APP_ENV": "development", "PROTOTYPE_EXECUTION_ENABLED": "false",
        "EXECUTION_STUB_ONLY": "true", "EXECUTION_ENVIRONMENT_ID": "unit", "EXECUTION_REDIS_NAMESPACE": "pf_unit",
        "EXECUTION_QUEUE_NAME": "pf_unit", "TEXT_PROVIDER_KIND": "mock", "IMAGE_PROVIDER_KIND": "mock",
        **{key.upper(): value for key, value in expected.items()},
    }.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.delenv("M101_MANIFEST", raising=False)
    get_settings.cache_clear()
    yield contract
    get_settings.cache_clear()


def test_managed_settings_ignore_worktree_dotenv(managed, tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("DATABASE_URL=sqlite:///WRONG\nTEXT_PROVIDER_KIND=openai_responses\n")
    monkeypatch.chdir(tmp_path)
    settings = get_settings()
    assert settings.database_url.endswith("/pf_unit")
    assert settings.text_provider_kind == "mock"
    assert queue_namespace() == "pf_unit"


@pytest.mark.parametrize(("key", "bad"), [
    ("DATABASE_URL", "postgresql+psycopg://pf_other:private@127.0.0.1:39100/pf_other"),
    ("REDIS_URL", "redis://pf_app:private@127.0.0.1:39104/0"),
    ("STORAGE_ROOT", "outside"), ("PF_RUNTIME_SHA", "b" * 40),
    ("TEXT_PROVIDER_KIND", "openai_responses"), ("EXECUTION_REDIS_NAMESPACE", "other"),
    ("M101_MANIFEST", "other-manifest.json"),
])
def test_managed_mismatch_fails_without_fallback(managed, monkeypatch, key, bad):
    monkeypatch.setenv(key, bad)
    with pytest.raises(ValueError):
        get_settings()


def test_paid_provider_cannot_be_selected_in_managed_runtime(managed):
    require_mock("mock")
    with pytest.raises(ValueError, match="模拟"):
        require_mock("openai_images")


def test_managed_logging_keeps_context_and_hides_exception_payload(managed):
    formatter = _ProductFlowFormatter("request_id=%(request_id)s %(message)s")
    record = logging.LogRecord("test", logging.ERROR, "", 0, "prompt: customer private text", (), None)
    rendered = formatter.format(record)
    assert "customer private text" not in rendered
    assert "environment=unit" in rendered
    assert f"pid={os.getpid()}" in rendered
    try:
        raise ValueError("private exception payload")
    except ValueError:
        import sys

        record = logging.LogRecord("test", logging.ERROR, "", 0, "event=failed", (), sys.exc_info())
    rendered = formatter.format(record)
    assert "private exception payload" not in rendered
    assert "ValueError" in rendered
