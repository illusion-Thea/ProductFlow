"""Bounded, payload-free evidence for provider receipts and transport failures."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REQUEST_ID_HEADERS = (
    "x-request-id", "request-id", "x-requestid", "x-oneapi-request-id",
    "x-amzn-requestid", "x-ms-request-id", "apim-request-id", "x-correlation-id",
)
SAFE_HEADERS = (*REQUEST_ID_HEADERS, "content-type", "content-length", "date", "retry-after")


def safe_message(value: object, secrets: tuple[str, ...] = ()) -> str:
    text = str(value)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    # Do not persist signed URLs, authorization values, or inline image/prompt data.
    text = re.sub(r"https?://[^\s\"'<>]+", "[url]", text, flags=re.I)
    text = re.sub(r"(?i)bearer\s+\S+", "Bearer [redacted]", text)
    text = re.sub(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*[^\s,;]+", r"\1=[redacted]", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]+", "[redacted]", text)
    text = re.sub(r"[A-Za-z0-9+/=_-]{128,}", "[data]", text)
    if re.search(r"(?i)(b64_json|data:image|prompt|authorization|cookie)\s*[\"']?\s*[:=]", text):
        return "[redacted payload diagnostic]"
    return " ".join(text.split())[:1000]


def field(value: Any, name: str, default: Any = None) -> Any:
    return value.get(name, default) if isinstance(value, Mapping) else getattr(value, name, default)


def request_id(
    response: Any = None, headers: Mapping | None = None, secrets: tuple[str, ...] = (),
) -> str | None:
    values = [field(response, "_request_id")]
    normalized = {str(key).lower(): value for key, value in (headers or {}).items()}
    values.extend(normalized.get(key) for key in REQUEST_ID_HEADERS)
    values.append(field(response, "id"))
    return next((safe_message(value, secrets)[:255] for value in values
                 if isinstance(value, str) and value.strip()), None)


def safe_headers(headers: Mapping | None, secrets: tuple[str, ...] = ()) -> dict[str, str]:
    return {str(key).lower(): safe_message(value, secrets)[:255] for key, value in (headers or {}).items()
            if str(key).lower() in SAFE_HEADERS}


def response_shape(value: Any, depth: int = 0) -> Any:
    """Only keys/types/counts; never field values, images, URLs or error bodies."""
    if depth > 2:
        return type(value).__name__
    if hasattr(value, "__dict__") and not isinstance(value, type):
        value = vars(value)
    if isinstance(value, Mapping):
        return {safe_message(key)[:64]: response_shape(item, depth + 1)
                for key, item in list(value.items())[:24] if not str(key).startswith("_")}
    if isinstance(value, (list, tuple)):
        return {"type": "array", "count": len(value),
                "item": response_shape(value[0], depth + 1) if value else None}
    return type(value).__name__


def exception_diagnostics(
    error: BaseException, *, provider_request_id: str | None = None, http_status: int | None = None,
    response_headers: Mapping | None = None, elapsed_ms: int | None = None,
    transport_phase: str = "request", secrets: tuple[str, ...] = (),
) -> dict[str, Any]:
    chain = [error]
    while (cause := chain[-1].__cause__ or chain[-1].__context__) is not None and cause not in chain:
        chain.append(cause)
    root = chain[-1]
    response = next((getattr(exc, "response", None) for exc in chain
                     if getattr(exc, "response", None) is not None), None)
    headers = response_headers if response_headers is not None else getattr(response, "headers", None)
    status = http_status if http_status is not None else getattr(response, "status_code", None)
    # SDK status/validation exceptions embed arbitrary response bodies in str(exc).
    evidence = [
        {"type": type(exc).__name__,
         "message": (f"HTTP response error ({getattr(exc.response, 'status_code', None)})"
                     if getattr(exc, "response", None) is not None else safe_message(exc, secrets))}
        for exc in chain
    ]
    code = next((getattr(exc, "errno", None) or getattr(exc, "code", None)
                 for exc in reversed(chain) if getattr(exc, "errno", None) or getattr(exc, "code", None)), None)
    return {
        "exception_type": type(error).__name__, "exception_message": evidence[0]["message"],
        "exception_chain": evidence,
        "cause_type": type(root).__name__ if len(chain) > 1 else None,
        "cause_code": safe_message(code, secrets) if code is not None else None,
        "http_status": status, "provider_request_id": (
            safe_message(provider_request_id, secrets)[:255] if provider_request_id
            else request_id(headers=headers, secrets=secrets)
        ),
        "response_headers": safe_headers(headers, secrets), "elapsed_ms": elapsed_ms,
        "transport_phase": transport_phase,
    }


def safe_exc_info(error: BaseException, diagnostics: dict) -> tuple:
    """Retain stack locations while avoiding the original unsanitized exception chain."""
    messages = {entry["type"]: entry["message"] for entry in diagnostics.get("exception_chain", [])}
    seen: set[int] = set()

    def copy_exception(exc: BaseException) -> RuntimeError:
        seen.add(id(exc))
        message = messages.get(type(exc).__name__, diagnostics["exception_message"])
        safe = RuntimeError(f"{type(exc).__name__}: {message}").with_traceback(exc.__traceback__)
        cause = exc.__cause__ or exc.__context__
        if cause is not None and id(cause) not in seen:
            safe.__cause__ = copy_exception(cause)
        safe.__suppress_context__ = True
        return safe

    safe = copy_exception(error)
    return RuntimeError, safe, safe.__traceback__
