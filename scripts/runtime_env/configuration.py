"""Construct child environments explicitly, with no shell or dotenv evaluation."""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import quote

from git_governance.policy import Refused

from .state import Registry, git, system_environment, write_json

PUBLIC_ROLES = {"web"}
ROLES = {"api", "worker", "web", "migrate", "check", "image-worker", "publisher", "scanner"}
ALLOWED_OVERRIDES = {
    "POSTER_FONT_PATH", "LOG_LEVEL", "GENERATION_MAX_CONCURRENT_TASKS",
    "IMAGE_SESSION_PROMPT_MAX_LENGTH", "DELETION_ENABLED",
}


def local_settings(overrides: dict) -> dict[str, str]:
    if not isinstance(overrides, dict) or set(overrides) - ALLOWED_OVERRIDES:
        raise Refused("Unregistered application configuration")
    if any(not isinstance(value, (str, int, bool)) for value in overrides.values()):
        raise Refused("Invalid application configuration value")
    return {key: str(value).lower() if isinstance(value, bool) else str(value) for key, value in overrides.items()}


def database_url(value: dict, secrets: dict, port: int, *, migration: bool = False) -> str:
    role = "migrator" if migration else "app"
    return (f"postgresql+psycopg://{value['database'][role]}:{quote(secrets[role], safe='')}"
            f"@127.0.0.1:{port}/{value['database']['name']}")


def child_environment(registry: Registry, value: dict, role: str, run: Path) -> dict[str, str]:
    if role not in ROLES:
        raise Refused("Unknown service role")
    code = registry.code(value)
    tools = registry.tools()
    env = system_environment()
    env["PATH"] = str(Path(tools["node"]).parent) + os.pathsep + env["PATH"]
    identity = {
        "id": value["id"], "token": value["token"], "source_sha": value["source_sha"], "role": role,
        "code_root": str(code), "ports": value["ports"], "database": value["database"],
        "database_port": tools["postgres_port"], "storage": value["storage"],
        "queue_namespace": value["queue_namespace"], "run_root": str(run), "mock_only": True,
        "dirty": bool(git(code, "status", "--porcelain", "--untracked-files=all")),
    }
    # Public contract contains no credentials. It is shared by Vite and backend guards.
    contract = run / f"{role}-contract.json"
    write_json(contract, identity)
    env.update(PF_RUNTIME_CONTRACT=str(contract), PF_RUNTIME_ROLE=role,
               PF_RUNTIME_SHA=value["source_sha"], PF_RUNTIME_ENV=value["id"],
               PF_RUNTIME_RUN=run.name, PF_RUNTIME_STOP=str(run / f"{role}.stop"))
    env["PF_RUNTIME_DIRTY"] = str(identity["dirty"]).lower()
    if role in PUBLIC_ROLES:
        env.update(WEB_PORT=str(value["ports"]["web"]), VITE_API_BASE_URL="",
                   VITE_DEV_PROXY_TARGET=f"http://127.0.0.1:{value['ports']['api']}",
                   PF_RUNTIME_WEB_CACHE=str(run / "vite-cache"))
        return env
    secrets = registry.secrets(value)
    env.update(local_settings(value.get("settings", {})))
    env.update(
        DATABASE_URL=database_url(value, secrets, tools["postgres_port"], migration=role == "migrate"),
        REDIS_URL=(f"redis://pf_app:{quote(secrets['redis_app'], safe='')}"
                   f"@127.0.0.1:{value['ports']['redis']}/0"),
        STORAGE_ROOT=value["storage"], APP_ENV="development", APP_HOST="127.0.0.1",
        APP_PORT=str(value["ports"]["api"]), ADMIN_ACCESS_KEY=secrets["admin_access"],
        SETTINGS_ACCESS_TOKEN=secrets["settings_access"], SESSION_SECRET=secrets["session"],
        SESSION_COOKIE_NAME="pf_" + value["token"], SESSION_COOKIE_SECURE="false",
        BACKEND_CORS_ORIGINS=f"http://127.0.0.1:{value['ports']['web']}",
        TEXT_PROVIDER_KIND="mock", IMAGE_PROVIDER_KIND="mock", PROTOTYPE_EXECUTION_ENABLED="false",
        EXECUTION_STUB_ONLY="true", IMAGE_SET_EXECUTION_ENABLED=str(value.get("image_sets", False)).lower(),
        EXECUTION_ENVIRONMENT_ID=value["id"], EXECUTION_RELEASE_ID=value["source_sha"],
        EXECUTION_QUEUE_NAME=value["queue_namespace"], EXECUTION_REDIS_NAMESPACE=value["queue_namespace"],
        IMAGE_SET_REAL_REQUEST_LIMIT="0", LOG_DIR=str(run / role), LOG_MAX_BYTES=str(10 * 1024 * 1024),
        LOG_BACKUP_COUNT="5", LOG_RETENTION_DAYS="14",
        PYTHONPATH=str(code / "backend/src"),
    )
    # A bootstrap check catches accidental credential equality before Pydantic can echo input.
    if secrets["admin_access"] == secrets["settings_access"]:
        raise Refused("Login and settings credentials must differ")
    env["PF_RUNTIME_EXPECTED"] = json.dumps({
        "database_url": env["DATABASE_URL"], "redis_url": env["REDIS_URL"],
        "storage_root": env["STORAGE_ROOT"], "app_port": int(env["APP_PORT"]),
    })
    return env
