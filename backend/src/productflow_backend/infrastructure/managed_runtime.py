"""Explicit local runtime contract; independent of verification/real-trial manifests."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from productflow_backend.config import Settings


def contract() -> dict | None:
    name = os.environ.get("PF_RUNTIME_CONTRACT")
    if not name:
        return None
    if os.environ.get("M101_MANIFEST"):
        raise ValueError("不能混用托管环境与独立验证环境")
    value = json.loads(Path(name).read_text(encoding="utf-8"))
    if (
        value.get("mock_only") is not True
        or value.get("id") != os.environ.get("PF_RUNTIME_ENV")
        or value.get("source_sha") != os.environ.get("PF_RUNTIME_SHA")
        or value.get("role") != os.environ.get("PF_RUNTIME_ROLE")
        or not re.fullmatch(r"[0-9a-f]{40}", value.get("source_sha", ""))
        or Path(value["code_root"]).resolve() != Path(__file__).resolve().parents[4]
    ):
        raise ValueError("托管运行身份或代码目录不匹配")
    return value


def validate_settings(settings: Settings) -> None:
    value = contract()
    if value is None:
        raise ValueError("托管运行契约缺失")
    expected = json.loads(os.environ["PF_RUNTIME_EXPECTED"])
    for key, expected_value in expected.items():
        actual = getattr(settings, key)
        if isinstance(actual, Path):
            if actual.resolve() != Path(expected_value).resolve():
                raise ValueError("托管存储目录不匹配")
        elif actual != expected_value:
            raise ValueError("托管基础设施配置不匹配")
    database, queue = urlsplit(settings.database_url), urlsplit(settings.redis_url)
    role = "migrator" if value["role"] == "migrate" else "app"
    if (
        (database.hostname, database.port, database.path.lstrip("/"), database.username)
        != ("127.0.0.1", value["database_port"], value["database"]["name"], value["database"][role])
        or (queue.hostname, queue.port, queue.path, queue.username)
        != ("127.0.0.1", value["ports"]["redis"], "/0", "pf_app")
        or settings.app_port != value["ports"]["api"]
        or settings.storage_root.resolve() != Path(value["storage"]).resolve()
        or settings.execution_environment_id != value["id"]
        or settings.execution_redis_namespace != value["queue_namespace"]
        or settings.execution_queue_name != value["queue_namespace"]
        or settings.prototype_execution_enabled
        or not settings.execution_stub_only
        or settings.app_env != "development"
        or settings.text_provider_kind != "mock"
        or settings.image_provider_kind != "mock"
    ):
        raise ValueError("托管环境资源绑定不匹配")


def require_mock(provider_kind: str) -> None:
    if contract() is not None and provider_kind != "mock":
        raise ValueError("任务和开发环境只允许模拟模型请求")


def queue_namespace() -> str:
    value = contract()
    return value["queue_namespace"] if value else "dramatiq"


def redact_diagnostic(message: str) -> str:
    """Keep correlation and stack locations, never raw secrets/payload diagnostics."""
    for key, value in os.environ.items():
        if value and (key.endswith(("_KEY", "_TOKEN", "_SECRET"))
                      or key in {"DATABASE_URL", "REDIS_URL", "PF_RUNTIME_EXPECTED"}):
            message = message.replace(value, "[redacted]")
    lines = []
    for line in message.splitlines():
        if re.search(r"(?i)(authorization|password|api[_-]?key|prompt|request_body|parameters|"
                     r"input_value|data:image|image_base64)[\s\"':=]", line) or "data:image/" in line.lower():
            lines.append("[redacted sensitive diagnostic]")
        else:
            line = re.sub(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+:[^/@\s]+@", r"\1[redacted]@", line)
            line = re.sub(r"(\b(?:GET|POST|PUT|PATCH|DELETE)\s+[^\s?]+)\?[^\s]+", r"\1?[redacted]", line)
            lines.append(re.sub(r"[A-Za-z0-9+/]{160,}={0,2}", "[redacted encoded content]", line))
    return "\n".join(lines)
