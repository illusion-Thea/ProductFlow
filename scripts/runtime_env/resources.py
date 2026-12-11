"""Dedicated mock cluster, least-privilege roles, per-environment Redis and identity markers."""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from git_governance.policy import Refused, require_task

from .configuration import child_environment
from .state import Registry, available_port, digest, git, lock, read_json, system_environment, write_json

BUSY_STATES = ["queued", "running", "pending", "claimed", "dispatch_intent", "dispatching",
               "generating", "cancelling", "retrying", "unknown", "awaiting_local_decision"]


def execute(command: list[str], *, env: dict | None = None, cwd: Path | None = None,
            timeout: int = 120, output: Path | None = None) -> None:
    result = subprocess.run(command, env=env or system_environment(), cwd=cwd, capture_output=True,
                            timeout=timeout, check=False,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if output:
        # Dependency commands do not get business prompts; scrub all configured credentials.
        from .logs import redact
        secret_values = [v for k, v in (env or {}).items()
                         if any(w in k for w in ("PASSWORD", "SECRET", "TOKEN", "KEY"))]
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(redact((result.stdout + result.stderr).decode("utf-8", "replace"), secret_values),
                          encoding="utf-8")
    if result.returncode:
        raise Refused(f"Command {Path(command[0]).name} failed ({result.returncode}); inspect private diagnostic log")


def connect(registry: Registry, value: dict | None = None, *, role: str = "admin", autocommit: bool = False):
    import psycopg
    tools = registry.tools()
    if role == "admin":
        private = read_json(registry.root / "cluster-secret.json")
        user, password, database = "pf_runtime_admin", private["password"], "postgres"
    else:
        if value is None:
            raise Refused("Environment is required")
        user, password, database = value["database"][role], registry.secrets(value)[role], value["database"]["name"]
    return psycopg.connect(host="127.0.0.1", port=tools["postgres_port"], dbname=database, user=user,
                           password=password, connect_timeout=5, autocommit=autocommit)


def initialize(registry: Registry, tools: dict) -> None:
    with lock(registry.root / "initialization.lock"):
        _initialize(registry, tools)


def _initialize(registry: Registry, tools: dict) -> None:
    if (registry.root / "tools.json").exists():
        raise Refused("Runtime is already initialized; existing cluster is never replaced")
    registry.root.mkdir(parents=True, exist_ok=True)
    tools["git"] = tools.get("git") or shutil.which("git") or ""
    for name in ("python", "uv", "node", "pnpm", "redis", "git"):
        if not Path(tools[name]).is_file():
            raise Refused(f"Missing tool: {name}")
        tools[name] = str(Path(tools[name]).resolve())
    tools["pg_bin"] = str(Path(tools["pg_bin"]).resolve())
    for name in ("initdb", "pg_ctl", "pg_dump", "pg_restore"):
        if not binary(tools, name).is_file():
            raise Refused(f"Missing PostgreSQL tool: {name}")
    if not 1024 <= tools["postgres_port"] <= 65535:
        raise Refused("Invalid PostgreSQL port")
    tools["format"] = 1
    write_json(registry.root / "tools.json", tools)
    write_json(registry.root / "cluster-secret.json", {
        "password": secrets.token_urlsafe(40), "receipt_key": secrets.token_hex(32),
    })
    data = registry.root / "postgres"
    if data.exists():
        raise Refused("Unregistered PostgreSQL directory exists")
    password = registry.root / "initdb-password.tmp"
    password.write_text(read_json(registry.root / "cluster-secret.json")["password"], encoding="utf-8")
    try:
        execute([str(binary(tools, "initdb")), "-D", str(data), "-U", "pf_runtime_admin",
                 "--encoding=UTF8", "--auth-host=scram-sha-256", "--auth-local=scram-sha-256",
                 "--pwfile", str(password)], output=registry.root / "evidence/initdb.log")
    finally:
        password.unlink(missing_ok=True)
    with (data / "postgresql.conf").open("a", encoding="utf-8") as stream:
        stream.write(f"\nlisten_addresses = '127.0.0.1'\nport = {tools['postgres_port']}\n")
        stream.write("logging_collector = on\nlog_directory = '../cluster-logs'\n"
                     "log_filename = 'postgres-%Y%m%d-%H%M%S.log'\nlog_rotation_age = '1d'\n"
                     "log_rotation_size = '10MB'\nlog_min_error_statement = 'panic'\n"
                     "log_parameter_max_length_on_error = 0\nlog_error_verbosity = 'terse'\n"
                     "log_min_messages = 'fatal'\n")
    start_cluster(registry, first=True)
    with connect(registry) as conn:
        conn.execute("REVOKE CONNECT ON DATABASE postgres FROM PUBLIC")
        conn.execute("REVOKE CONNECT ON DATABASE template1 FROM PUBLIC")


def binary(tools: dict, name: str) -> Path:
    return Path(tools["pg_bin"]) / (name + (".exe" if os.name == "nt" else ""))


def start_cluster(registry: Registry, *, first: bool = False) -> None:
    tools, data = registry.tools(), registry.root / "postgres"
    if not (data / "PG_VERSION").is_file():
        raise Refused("Managed cluster is not initialized")
    status = subprocess.run([str(binary(tools, "pg_ctl")), "-D", str(data), "status"],
                            capture_output=True, check=False)
    if status.returncode:
        import socket
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", tools["postgres_port"]))
            except OSError as exc:
                raise Refused("Cluster port is occupied; do not connect to a substitute server") from exc
        # Windows postmaster inherits handles from pg_ctl. A PIPE can remain open after pg_ctl exits.
        result = subprocess.run([str(binary(tools, "pg_ctl")), "-D", str(data), "-l",
                                 str(registry.root / "postgres-start.log"), "-w", "-t", "30", "start"],
                                env=system_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=40, check=False,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if result.returncode:
            raise Refused("Owned PostgreSQL cluster failed to start; inspect its startup log")
    with connect(registry) as conn:
        identifier = str(conn.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0])
        directory = Path(conn.execute("SHOW data_directory").fetchone()[0]).resolve()
        if directory != data.resolve():
            raise Refused("PostgreSQL data directory identity mismatch")
        if first:
            tools["cluster_id"] = identifier
            write_json(registry.root / "tools.json", tools)
        elif tools.get("cluster_id") != identifier:
            raise Refused("PostgreSQL cluster identity changed")


def register_task(registry: Registry, name: str, code: Path) -> dict:
    if name == "dev":
        raise Refused("The dev environment ID is reserved for explicit public-development adoption")
    branch = git(code, "symbolic-ref", "--short", "HEAD")
    require_task(branch)
    return register(registry, name, code, kind="task", branch=branch)


def register(registry: Registry, name: str, code: Path, *, kind: str, branch: str) -> dict:
    """Internal creation shared by task provisioning and explicit legacy-dev adoption."""
    from psycopg import sql
    with lock(registry.root / "registry.lock"):
        manifest = registry.manifest_path(name)
        if manifest.exists():
            raise Refused("Environment already registered")
        code = code.resolve()
        if registry.root.is_relative_to(code):
            raise Refused("Shared runtime state must live outside disposable task worktrees")
        common = git(code, "rev-parse", "--path-format=absolute", "--git-common-dir")
        for path in (registry.root / "environments").glob("*/environment.json"):
            old = read_json(path)
            if old.get("state") != "deleted" and (old["code_root"] == str(code) or old["branch"] == branch):
                raise Refused("Task code/branch already belongs to another environment")
        private = registry.new_secrets()
        start_cluster(registry)
        token = uuid.uuid4().hex[:12]
        excluded = {registry.tools()["postgres_port"]}
        for path in (registry.root / "environments").glob("*/environment.json"):
            existing = read_json(path)
            if existing.get("state") != "deleted":
                excluded.update(existing["ports"].values())
        value = {
            "format": 1, "id": name, "token": token, "kind": kind, "state": "provisioning",
            "root": str(manifest.parent), "code_root": str(code), "branch": branch,
            "source_sha": git(code, "rev-parse", "HEAD"), "git_common": common,
            "ports": {key: available_port(excluded) for key in ("api", "web", "redis")},
            "database": {"name": "pf_" + token, "app": "pf_" + token + "_app",
                         "migrator": "pf_" + token + "_migrator"},
            "queue_namespace": "pf_" + token, "storage": str(manifest.parent / "storage"),
            "redis_dir": str(manifest.parent / "redis"), "created_at": time.time(),
            "rebuildable": [], "evidence_paths": [], "settings": {},
            "image_sets": (code / "backend/src/productflow_backend/image_set_worker.py").is_file(),
        }
        registry.save(value)
        write_json(manifest.parent / "secrets.json", private)
        try:
            with connect(registry, autocommit=True) as conn:
                for role in ("app", "migrator"):
                    # Password literals are composed by psycopg, never shell arguments or logs.
                    conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE "
                                         "NOREPLICATION NOBYPASSRLS").format(
                        sql.Identifier(value["database"][role]), sql.Literal(private[role])))
                conn.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0 ENCODING 'UTF8'").format(
                    sql.Identifier(value["database"]["name"]), sql.Identifier(value["database"]["migrator"])))
                conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
                    sql.Identifier(value["database"]["name"])))
                conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(value["database"]["name"]), sql.Identifier(value["database"]["app"])))
                conn.execute(sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                    sql.Identifier(value["database"]["name"]),
                    sql.Literal(json.dumps({"environment": name, "token": token,
                                            "cluster": registry.tools()["cluster_id"]}, sort_keys=True))))
            with connect(registry, value, role="migrator") as conn:
                conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
                conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                    sql.Identifier(value["database"]["app"])))
            grant_application(registry, value)
            Path(value["storage"]).mkdir()
            create_redis_config(registry, value)
            value["state"] = "registered"
            registry.save(value)
            registry.audit(value, "registered", source_sha=value["source_sha"])
            return value
        except Exception:
            value["state"] = "provision_failed"
            registry.save(value)
            raise


def grant_application(registry: Registry, value: dict) -> None:
    from psycopg import sql
    app = sql.Identifier(value["database"]["app"])
    with connect(registry, value, role="migrator") as conn:
        for statement in (
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}",
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {}",
        ):
            conn.execute(sql.SQL(statement).format(app))
        if conn.execute("SELECT to_regclass('public.alembic_version')").fetchone()[0]:
            conn.execute(sql.SQL("REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {}").format(app))


def create_redis_config(registry: Registry, value: dict) -> None:
    private, directory = registry.secrets(value), Path(value["redis_dir"])
    directory.mkdir()
    # Dedicated instance; app ACL cannot shut it down, flush databases or read foreign values.
    # Dramatiq dead-worker recovery uses KEYS for its acknowledgement groups.
    lines = [
        "bind 127.0.0.1", "protected-mode yes", f"port {value['ports']['redis']}", "appendonly yes",
        f'dir "{directory.as_posix()}"', "user default off",
        f"user pf_admin on >{private['redis_admin']} ~* &* +@all",
        f"user pf_app on >{private['redis_app']} ~{value['queue_namespace']}* "
        f"&{value['queue_namespace']}* +@all -@dangerous +keys",
    ]
    (directory / "redis.conf").write_text("\n".join(lines) + "\n", encoding="utf-8")


def ensure_redis_worker_acl(registry: Registry, value: dict) -> None:
    """Upgrade this stopped dedicated instance's original ACL for Dramatiq crash recovery.

    Caller owns both service/operation locks and has verified the registered resources.
    Preserve passwords, namespace patterns and all denied administrative commands.
    """
    directory = Path(value["redis_dir"]).resolve()
    if not directory.is_relative_to(Path(value["root"]).resolve()):
        raise RuntimeError("Redis directory is outside the registered environment")
    path = directory / "redis.conf"
    source = path.read_text(encoding="utf-8")
    private = registry.secrets(value)
    old = (f"user pf_app on >{private['redis_app']} ~{value['queue_namespace']}* "
           f"&{value['queue_namespace']}* +@all -@dangerous")
    lines = source.splitlines()
    if old + " +keys" in lines:
        return
    if lines.count(old) != 1:
        raise RuntimeError("Unexpected Redis app ACL; refusing to replace it")
    lines[lines.index(old)] = old + " +keys"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def redis_client(registry: Registry, value: dict, *, admin: bool = False):
    import redis
    role = "redis_admin" if admin else "redis_app"
    return redis.Redis(host="127.0.0.1", port=value["ports"]["redis"], db=0,
                       username="pf_admin" if admin else "pf_app", password=registry.secrets(value)[role],
                       socket_connect_timeout=3, socket_timeout=3, decode_responses=True)


def verify_database(registry: Registry, value: dict) -> str | None:
    with connect(registry, value, role="app") as conn:
        row = conn.execute(
            "SELECT current_database(), session_user, r.rolsuper, r.rolcreatedb, r.rolcreaterole, "
            "r.rolbypassrls, shobj_description(d.oid,'pg_database') FROM pg_roles r, pg_database d "
            "WHERE r.rolname=session_user AND d.datname=current_database()").fetchone()
        expected = {"environment": value["id"], "token": value["token"], "cluster": registry.tools()["cluster_id"]}
        if (row[:2] != (value["database"]["name"], value["database"]["app"])
                or any(row[2:6]) or json.loads(row[6] or "{}") != expected):
            raise Refused("Database/role/ownership identity mismatch")
        # Other managed project databases must be inaccessible with this role.
        for name, can_connect in conn.execute(
            "SELECT datname,has_database_privilege(session_user,oid,'CONNECT') FROM pg_database "
            "WHERE datname LIKE 'pf\\_%' ESCAPE '\\' AND datname <> current_database()"):
            if can_connect:
                raise Refused("Application role can connect to another managed database: " + name)
        if not conn.execute("SELECT to_regclass('public.alembic_version')").fetchone()[0]:
            return None
        versions = conn.execute("SELECT version_num FROM alembic_version").fetchall()
        if len(versions) != 1:
            raise Refused("Database has multiple/absent migration heads")
        if conn.execute("SELECT to_regclass('public.provider_profiles')").fetchone()[0]:
            if conn.execute("SELECT count(*) FROM provider_profiles WHERE enabled AND archived_at IS NULL "
                            "AND provider_type <> 'mock'").fetchone()[0]:
                raise Refused("Mock environment contains an enabled real provider")
        return versions[0][0]


def migration_head(code: Path) -> str:
    import ast
    revisions, parents = set(), set()
    for path in (code / "backend/alembic/versions").glob("*.py"):
        values = {}
        for node in ast.parse(path.read_text(encoding="utf-8-sig")).body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                if node.targets[0].id in {"revision", "down_revision"}:
                    values[node.targets[0].id] = ast.literal_eval(node.value)
        revision = values.get("revision")
        if not revision:
            continue
        if revision in revisions:
            raise Refused("Duplicate migration revision")
        revisions.add(revision)
        parent = values.get("down_revision")
        parents.update((parent,) if isinstance(parent, str) else (parent or ()))
    heads = revisions - parents
    if len(heads) != 1:
        raise Refused("Code must have exactly one Alembic head")
    return heads.pop()


def prepare_dependencies(registry: Registry, value: dict, *, persist: bool = True) -> None:
    tools, code, root = registry.tools(), registry.code(value), Path(value["root"])
    env = system_environment()
    env["UV_PROJECT_ENVIRONMENT"] = str(Path(value.get("python_root", root)) / ".venv")
    execute([tools["uv"], "sync", "--directory", str(code / "backend"), "--python", tools["python"],
             "--frozen", "--extra", "dev", "--no-install-project"], env=env, timeout=300,
            output=registry.root / "evidence" / value["id"] / "python-install.log")
    env["PATH"] = str(Path(tools["node"]).parent) + os.pathsep + env["PATH"]
    before = (code / "web/node_modules").exists()
    execute([tools["node"], tools["pnpm"], "--dir", str(code / "web"), "install", "--frozen-lockfile"],
            env=env, timeout=300, output=registry.root / "evidence" / value["id"] / "web-install.log")
    if not before and "web/node_modules" not in value["rebuildable"]:
        value["rebuildable"].append("web/node_modules")
    value["lockfiles"] = {key: digest(code / key) for key in ("backend/uv.lock", "web/pnpm-lock.yaml")}
    if persist:
        registry.save(value)


def python_for(value: dict) -> Path:
    return Path(value.get("python_root", value["root"])) / ".venv" / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )


def migrate(registry: Registry, value: dict, *, approved: bool = False) -> None:
    if value["kind"] != "task" and not approved:
        raise Refused("Public migration requires verified update evidence")
    verify_database(registry, value)
    run = registry.root / "runs" / value["id"] / ("migration-" + uuid.uuid4().hex)
    env = child_environment(registry, value, "migrate", run)
    execute([str(python_for(value)), "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
            cwd=registry.code(value) / "backend", env=env, timeout=300,
            output=registry.root / "evidence" / value["id"] / f"{run.name}.log")
    grant_application(registry, value)
    if verify_database(registry, value) != migration_head(registry.code(value)):
        raise Refused("Migrated schema differs from code head")
    registry.audit(value, "migrated", revision=migration_head(registry.code(value)))


def busy(registry: Registry, value: dict) -> int:
    from psycopg import sql
    count = 0
    with connect(registry, value, role="app") as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        columns = conn.execute("SELECT table_name,column_name FROM information_schema.columns "
                               "WHERE table_schema='public' AND column_name IN ('status','state')").fetchall()
        for table, column in columns:
            query = sql.SQL("SELECT count(*) FROM {} WHERE lower({}::text) = ANY(%s)").format(
                sql.Identifier(table), sql.Identifier(column))
            count += conn.execute(query, (BUSY_STATES,)).fetchone()[0]
    return count


def backup(registry: Registry, value: dict) -> Path:
    tools, private = registry.tools(), registry.secrets(value)
    path = registry.root / "backups" / value["id"] / (str(time.time_ns()) + ".dump")
    path.parent.mkdir(parents=True, exist_ok=True)
    env = system_environment()
    env["PGPASSWORD"] = private["migrator"]
    execute([str(binary(tools, "pg_dump")), "-h", "127.0.0.1", "-p", str(tools["postgres_port"]),
             "-U", value["database"]["migrator"], "-d", value["database"]["name"], "-Fc", "-f", str(path)],
            env=env)
    execute([str(binary(tools, "pg_restore")), "--list", str(path)])
    write_json(path.with_suffix(".json"), {"sha256": digest(path), "environment": value["id"],
                                         "revision": verify_database(registry, value)})
    return path


def restore_empty_database(registry: Registry, value: dict, dump: Path, expected_sha256: str) -> None:
    if digest(dump) != expected_sha256:
        raise Refused("Backup bytes changed before restore")
    with connect(registry, value, role="migrator") as conn:
        if conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone()[0]:
            raise Refused("Restore requires a new empty database; existing data is never overwritten")
    tools, env = registry.tools(), system_environment()
    env["PGPASSWORD"] = registry.secrets(value)["migrator"]
    execute([str(binary(tools, "pg_restore")), "-h", "127.0.0.1", "-p", str(tools["postgres_port"]),
             "-U", value["database"]["migrator"], "-d", value["database"]["name"], "--no-owner", "--no-privileges",
             "--exit-on-error", "--single-transaction", str(dump)], env=env)
    grant_application(registry, value)


def drop_database(registry: Registry, value: dict) -> None:
    from psycopg import sql
    verify_database(registry, value)
    with connect(registry, autocommit=True) as conn:
        if conn.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=%s",
                        (value["database"]["name"],)).fetchone()[0]:
            raise Refused("Database has live connections; no forced disconnect")
        conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(value["database"]["name"])))
        for key in ("app", "migrator"):
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(value["database"][key])))
