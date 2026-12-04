"""One writer per process stream, bounded files, conservative diagnostic redaction."""
from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import quote

SENSITIVE = re.compile(
    r"(?i)(authorization|api[_-]?key|password|secret|token|admin_key|prompt|request_body|"
    r"input_text|input_value|parameters|image_base64|data:image)[\s\"':=]"
)
URL_QUERY = re.compile(r"(https?://[^\s?]+)\?[^\s]+")
URL_AUTH = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+:[^/@\s]+@")
HTTP_QUERY = re.compile(r"(\b(?:GET|POST|PUT|PATCH|DELETE)\s+[^\s?]+)\?[^\s]+")
DATA = re.compile(r"[A-Za-z0-9+/]{160,}={0,2}")


def redact(text: str, secrets: list[str] = ()) -> str:
    for secret in sorted(set(secrets), key=len, reverse=True):
        if secret:
            text = text.replace(secret, "[redacted]").replace(quote(secret, safe=""), "[redacted]")
    if SENSITIVE.search(text) or "data:image/" in text.lower():
        # Drop entire diagnostic payload, rather than relying on JSON/traceback punctuation.
        return "[redacted sensitive diagnostic]"
    text = URL_AUTH.sub(r"\1[redacted]@", text)
    text = URL_QUERY.sub(r"\1?[redacted]", text)
    text = HTTP_QUERY.sub(r"\1?[redacted]", text)
    return DATA.sub("[redacted encoded content]", text).replace("\x00", "")


class ProcessLog:
    def __init__(self, path: Path, identity: str, secrets: list[str], *, max_bytes: int = 10 * 1024 * 1024):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=5, encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(asctime)sZ %(message)s"))
        self.handler.formatter.converter = time.gmtime
        self.identity, self.secrets = identity, secrets

    def write(self, line: str) -> None:
        message = self.identity + " " + redact(line.rstrip(), self.secrets)
        self.handler.emit(logging.LogRecord("runtime", logging.INFO, "", 0, message, (), None))
        try:
            print(message, flush=True)
        except (UnicodeEncodeError, OSError):
            pass  # A detached/legacy console must not stop draining the child's bounded file log.

    def close(self) -> None:
        self.handler.close()

    def expire(self, now: float) -> None:
        path = Path(self.handler.baseFilename)
        if path.exists() and log_time(path) < now - 14 * 86400:
            self.handler.doRollover()


def log_time(path: Path) -> float:
    """Age from the first record, so low-volume active files cannot retain old content forever."""
    modified = path.stat().st_mtime
    try:
        with path.open(encoding="utf-8") as stream:
            prefix = stream.readline(32)[:24]
        first = datetime.strptime(prefix, "%Y-%m-%d %H:%M:%S,%fZ").replace(tzinfo=UTC).timestamp()
        return min(first, modified)
    except (ValueError, OSError):
        return modified


def expire_logs(root: Path, active_runs: set[str], now: float | None = None) -> int:
    """Only this controller's stream files; never dependencies, backups or evidence."""
    cutoff = (time.time() if now is None else now) - 14 * 86400
    removed = 0
    for path in root.glob("*/*/streams/*.log*"):
        if path.is_symlink() or (path.parent.parent.name in active_runs and path.suffix == ".log"):
            continue
        if path.is_file() and log_time(path) < cutoff:
            path.unlink()
            removed += 1
    return removed


def expire_cluster_logs(root: Path, now: float | None = None) -> None:
    cutoff = (time.time() if now is None else now) - 14 * 86400
    files = sorted((p for p in (root / "cluster-logs").glob("postgres-*.log") if not p.is_symlink()),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for index, path in enumerate(files):
        # The latest collector file stays open; PostgreSQL rotates it daily or at 10 MiB.
        if index and (index >= 6 or path.stat().st_mtime < cutoff):
            path.unlink(missing_ok=True)
