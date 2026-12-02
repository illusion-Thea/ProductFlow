"""One-time, explicit legacy development copy into the dedicated mock cluster."""
from __future__ import annotations

import copy
import shutil
import socket
import time
from pathlib import Path

from git_governance.policy import Refused, allowed_remote

from . import resources, services
from .cleanup import file_inventory
from .configuration import local_settings
from .state import Registry, digest, git, lock, read_json, system_environment, write_json


def legacy_connection(source: dict):
    import psycopg
    database = source["database"]
    if (source.get("kind") != "develop" or database.get("host") != "127.0.0.1"
            or database.get("name") != "productflow_dev"):
        raise Refused("Only explicitly identified legacy productflow_dev can be adopted")
    return psycopg.connect(host=database["host"], port=database["port"], dbname=database["name"],
                           user=database["user"], password=database["password"], connect_timeout=5)


def verify_source_stopped(source: dict, evidence: dict) -> dict[str, int]:
    from psycopg import sql
    if (evidence.get("source_sha") != source["source_sha"]
            or evidence.get("cluster_id") != source["cluster_id"]
            or not evidence.get("processes") or not evidence.get("ports")):
        raise Refused("Explicit legacy process/port/cluster stop evidence is required")
    if any(services.alive(record) for record in evidence["processes"]):
        raise Refused("An identified legacy process is still running")
    for port in evidence["ports"]:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as exc:
                raise Refused("A legacy service port is still occupied") from exc
    with legacy_connection(source) as conn:
        if str(conn.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0]) != source["cluster_id"]:
            raise Refused("Legacy cluster identity mismatch")
        if conn.execute("SELECT version_num FROM alembic_version").fetchall() != [(source["revision"],)]:
            raise Refused("Legacy schema changed since inventory")
        if conn.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                        "AND pid<>pg_backend_pid() AND backend_type='client backend'").fetchone()[0]:
            raise Refused("Legacy database still has clients; stop them explicitly first")
        counts = {}
        tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()
        for (table,) in tables:
            counts[table] = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))).fetchone()[0]
        columns = conn.execute("SELECT table_name,column_name FROM information_schema.columns "
                               "WHERE table_schema='public' AND column_name IN ('state','status')").fetchall()
        for table, column in columns:
            count = conn.execute(sql.SQL("SELECT count(*) FROM {} WHERE lower({}::text)=ANY(%s)").format(
                sql.Identifier(table), sql.Identifier(column)), (resources.BUSY_STATES,)).fetchone()[0]
            if count:
                raise Refused("Legacy database still contains accepted work")
        return counts


def adopt_develop(registry: Registry, source_path: Path, code: Path, stopped_path: Path,
                  migration_evidence: Path | None = None) -> dict:
    from psycopg import sql

    from .updates import auto_cleanup, migration_approval, record_deployment, verify_receipt
    source, stopped = read_json(source_path), read_json(stopped_path)
    settings = local_settings(source.get("settings", {}))
    with lock(registry.root / "adoption.lock"):
        if registry.manifest_path("dev").exists():
            raise Refused("Public dev is already registered; use controlled updates")
        if not allowed_remote(git(code, "remote", "get-url", "origin")):
            raise Refused("Unexpected source repository")
        git(code, "fetch", "origin", "develop")
        sha = git(code, "rev-parse", "HEAD")
        if sha != git(code, "rev-parse", "origin/develop") or git(code, "status", "--porcelain"):
            raise Refused("First public runtime must use a clean current remote develop checkout")
        if git(code, "symbolic-ref", "--quiet", "HEAD", check=False):
            raise Refused("Use a detached develop snapshot for public runtime adoption")
        config_source = (code / "backend/src/productflow_backend/config.py").read_text(encoding="utf-8")
        if "PF_RUNTIME_CONTRACT" not in config_source:
            raise Refused("Merge the reviewed runtime support before the first public cutover")
        receipt_path = registry.root / "receipts" / (sha + ".json")
        if not receipt_path.is_file():
            raise Refused("First public cutover requires this version's controlled merge receipt")
        receipt = verify_receipt(registry, read_json(receipt_path))
        counts = verify_source_stopped(source, stopped)
        storage = Path(source["storage_root"]).resolve()
        if not storage.is_dir():
            raise Refused("Legacy storage is missing")
        storage_hashes = file_inventory(storage)
        evidence = registry.root / "backups/dev" / ("adoption-" + str(time.time_ns()))
        evidence.mkdir(parents=True)
        env = system_environment()
        env["PGPASSWORD"] = source["database"]["password"]
        dump = evidence / "legacy.dump"
        tools = registry.tools()
        resources.execute([str(resources.binary(tools, "pg_dump")), "-h", "127.0.0.1", "-p",
                           str(source["database"]["port"]), "-U", source["database"]["user"],
                           "-d", "productflow_dev", "-Fc", "-f", str(dump)], env=env)
        resources.execute([str(resources.binary(tools, "pg_restore")), "--list", str(dump)])
        write_json(evidence / "source.json", {"source_sha": source["source_sha"], "cluster_id": source["cluster_id"],
                                             "revision": source["revision"], "counts": counts,
                                             "storage": storage_hashes, "dump_sha256": digest(dump), "stop": stopped})
        value = resources.register(registry, "dev", code, kind="develop", branch="develop")
        try:
            value["settings"] = settings
            value["ports"].update({key: source["ports"][key] for key in ("api", "web")})
            value["image_sets"] = (code / "backend/src/productflow_backend/image_set_worker.py").is_file()
            registry.save(value)
            registry.load("dev")  # Port collision checks before restore/start.
            value["state"] = "adopting"
            registry.save(value)
            private = registry.secrets(value)
            for key in ("admin_access", "settings_access", "session"):
                if source.get("credentials", {}).get(key):
                    private[key] = source["credentials"][key]
            if private["admin_access"] == private["settings_access"]:
                raise Refused("Login and settings credentials must differ")
            write_json(Path(value["root"]) / "secrets.json", private)
            resources.restore_empty_database(registry, value, dump, read_json(evidence / "source.json")["dump_sha256"])
            if resources.verify_database(registry, value) != source["revision"]:
                raise Refused("Restored schema differs from source")
            with resources.connect(registry, value, role="app") as conn:
                for table, expected in counts.items():
                    query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
                    actual = conn.execute(query).fetchone()[0]
                    if actual != expected:
                        raise Refused("Restored database row counts differ")
            shutil.copytree(storage, value["storage"], dirs_exist_ok=True)
            if file_inventory(Path(value["storage"])) != storage_hashes or file_inventory(storage) != storage_hashes:
                raise Refused("Storage copy differs or source changed")
            if verify_source_stopped(source, stopped) != counts:
                raise Refused("Legacy source changed while copying")
            resources.prepare_dependencies(registry, value)
            old = copy.deepcopy(value)
            old["source_sha"] = source["source_sha"]
            migration_approval(registry, old, value, migration_evidence)
            resources.migrate(registry, value, approved=True)
            with lock(Path(value["root"]) / "operation.lock"):
                value["state"] = "registered"
                registry.save(value)
                result = services.start(registry, value)
            deployment = record_deployment(registry, value, result, receipt)
            write_json(evidence / "result.json", {"state": result["state"], "source_sha": sha,
                                                  "environment": value["id"], "counts_verified": True,
                                                  "deployment": str(deployment)})
            registry.audit(value, "legacy_dev_adopted", source_sha=sha, backup=str(evidence))
            auto_cleanup(registry, deployment)
            return result
        except Exception:
            registry.audit(value, "adoption_needs_attention", backup=str(evidence))
            raise  # Preserve target evidence and the untouched legacy source for deliberate recovery.
