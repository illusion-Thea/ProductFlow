"""Resolve uncertain image-set writes without replaying model work."""

from __future__ import annotations

import hashlib
import hmac
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.submission_resolution import request_outcome, resolve_submission
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import RequestIdempotency
from productflow_backend.presentation.deps import get_session, require_verified_admin

router = APIRouter(prefix="/api/image-sets/requests", tags=["image-sets"],
                   dependencies=[Depends(require_verified_admin)])


def environment_identity() -> str:
    settings = get_settings()
    value = f"{settings.database_url}|{settings.storage_root.resolve()}|{settings.execution_environment_id}"
    return hmac.new(settings.session_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def require_matching_environment(x_image_set_environment: str | None = Header(default=None)) -> None:
    if x_image_set_environment is not None and x_image_set_environment != environment_identity():
        raise HTTPException(409, "套图运行环境已变化，请返回原环境核验提交")


def check_route(route: str) -> None:
    parts = route.split(":")
    try:
        if route == "image_sets:create":
            return
        if parts[0] != "image_sets":
            raise ValueError
        UUID(parts[1])
        if len(parts) == 6 and parts[2] == "slots" and parts[5] in {"save", "confirm"}:
            UUID(parts[3])
            UUID(parts[4])
            return
        if len(parts) == 6 and parts[2] == "workflow" and parts[5] in {
            "save", "analyses", "prompt-selection", "plan-confirmations", "generate",
        }:
            UUID(parts[3])
            UUID(parts[4])
            return
        if len(parts) == 5 and parts[2] == "workflow-operations" and parts[4] in {
            "cancel", "retry", "close-wait", "resume-local", "end-local",
        }:
            UUID(parts[3])
            return
        if len(parts) == 5 and ((parts[2] == "image-revisions" and parts[4] in {"prompt-rewrites", "prompt-selection"})
                               or (parts[2] == "composites" and parts[4] == "reviews")):
            UUID(parts[3])
            return
        if len(parts) == 3 and parts[2] in {
            "update", "assets", "analyses", "plans", "planning", "plan-selection", "generations",
            "workflow-contexts", "reference-assets",
        }:
            return
        if len(parts) == 4 and parts[3] in {"cancel", "retry", "close-wait", "resume-local", "end-local"}:
            UUID(parts[2])
            return
        if len(parts) == 5 and parts[2] == "assets" and parts[4] == "remove":
            UUID(parts[3])
            return
        if len(parts) == 5 and parts[2] == "generations" and parts[4] == "cancel":
            UUID(parts[3])
            return
        if len(parts) == 5 and ((parts[2] == "composites" and parts[4] in {
            "edit", "feedback", "image-revisions", "exports",
        }) or (
            parts[2] in {"compositions", "image-revisions"} and parts[4] in {"update", "preflight", "confirm"}
        )):
            UUID(parts[3])
            return
        if len(parts) == 7 and parts[2] == "generations" and parts[4] == "items" and parts[6] == "selection":
            UUID(parts[3])
            UUID(parts[5])
            return
        if len(parts) == 6 and parts[2] == "generations" and parts[5] in {
            "cancel", "retry", "close-wait", "resume-local", "end-local",
        }:
            UUID(parts[3])
            UUID(parts[4])
            return
    except (ValueError, IndexError):
        pass
    raise HTTPException(422, "无效的套图请求范围")


class ResolveRequest(BaseModel):
    route: str = Field(max_length=220)
    payload_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    environment: str


@router.get("/context")
def context() -> dict:
    return {"environment": environment_identity()}


@router.get("/{key}")
def lookup_request(
    key: UUID, route: str = Query(max_length=220), actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> dict:
    check_route(route)
    row = session.scalar(select(RequestIdempotency).where(
        RequestIdempotency.actor_scope == actor, RequestIdempotency.route_scope == route,
        RequestIdempotency.idempotency_key == str(key),
    ))
    return request_outcome(row)


@router.post("/{key}/resolve")
def resolve_request(
    key: UUID, payload: ResolveRequest, actor: str = Depends(require_verified_admin),
    session: Session = Depends(get_session),
) -> dict:
    check_route(payload.route)
    if payload.environment != environment_identity():
        raise HTTPException(409, "套图运行环境已变化，请返回原环境核验提交")
    return resolve_submission(session, actor=actor, route=payload.route, key=str(key),
                              client_digest=payload.payload_sha256)
