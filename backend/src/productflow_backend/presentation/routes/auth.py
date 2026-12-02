from __future__ import annotations

import secrets

from fastapi import APIRouter, HTTPException, Request, Response, status

from productflow_backend.config import get_runtime_settings, get_settings
from productflow_backend.presentation.schemas.auth import (
    SessionCreateRequest,
    SessionResponse,
    SessionStateResponse,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/verified-session", response_model=SessionResponse)
def create_verified_session(payload: SessionCreateRequest, request: Request) -> SessionResponse:
    if not secrets.compare_digest(payload.admin_key.encode(), get_settings().admin_access_key.encode()):
        raise HTTPException(status_code=401, detail="管理员密钥不正确")
    request.session.clear()
    request.session["is_authenticated"] = True
    request.session["admin_key_verified"] = True
    return SessionResponse()


@router.get("/verified-session", response_model=SessionStateResponse)
def get_verified_session_state(request: Request) -> SessionStateResponse:
    return SessionStateResponse(
        authenticated=bool(request.session.get("is_authenticated") and request.session.get("admin_key_verified")),
        access_required=True,
    )


@router.post("/session", response_model=SessionResponse)
def create_session(payload: SessionCreateRequest, request: Request) -> SessionResponse:
    if not get_runtime_settings().admin_access_required:
        request.session.pop("admin_key_verified", None)
        request.session["is_authenticated"] = True
        return SessionResponse()
    settings = get_settings()
    if payload.admin_key != settings.admin_access_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="管理员密钥不正确")
    request.session.clear()
    request.session["is_authenticated"] = True
    request.session["admin_key_verified"] = True
    return SessionResponse()


@router.get("/session", response_model=SessionStateResponse)
def get_session_state(request: Request) -> SessionStateResponse:
    access_required = get_runtime_settings().admin_access_required
    return SessionStateResponse(
        authenticated=not access_required or bool(request.session.get("is_authenticated")),
        access_required=access_required,
    )


@router.delete("/session", response_model=SessionResponse)
def destroy_session(request: Request, response: Response) -> SessionResponse:
    request.session.clear()
    response.delete_cookie(get_settings().session_cookie_name)
    return SessionResponse()
