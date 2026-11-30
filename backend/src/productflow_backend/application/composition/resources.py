from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.composition.contracts import CompositionParameters
from productflow_backend.domain.composition import CompositionError, printable_blocks
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.base import new_id
from productflow_backend.infrastructure.db.composition_models import CompositionTemplateVersion, FontVersion
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.poster.compositor import renderer_config
from productflow_backend.infrastructure.storage import LocalStorage


def register_verification_template(font_path: Path) -> str:
    """Explicit seed action: freeze local font bytes before the short DB transaction."""
    content = font_path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    storage_path, _ = LocalStorage().save_execution_bytes(f"artifacts/fonts/{digest}/font.bin", content)
    defaults = CompositionParameters().model_dump()
    with get_session_factory()() as session, session.begin():
        font = session.scalar(select(FontVersion).where(FontVersion.sha256 == digest, FontVersion.face_index == 0))
        if font is None:
            font = FontVersion(
                id=new_id(),
                storage_path=storage_path,
                sha256=digest,
                byte_size=len(content),
                face_index=0,
                format=font_path.suffix.lower().lstrip("."),
                source_ref="local-verification-font",
            )
            session.add(font)
            session.flush()
        template = session.scalar(
            select(CompositionTemplateVersion).where(CompositionTemplateVersion.template_key == f"fixed-{digest[:12]}")
        )
        if template is None:
            schema = CompositionParameters.model_json_schema()
            template = CompositionTemplateVersion(
                id=new_id(),
                template_key=f"fixed-{digest[:12]}",
                version=1,
                schema_version=1,
                font_version_id=font.id,
                defaults_json=defaults,
                parameter_schema_json=schema,
                sha256=canonical_hash({"font": digest, "defaults": defaults, "schema": schema}),
            )
            session.add(template)
            session.flush()
        return template.id


def template_config(session: Session, template_id: str, output_spec: dict, parameters: dict | None = None) -> dict:
    template = session.get(CompositionTemplateVersion, template_id)
    if template is None:
        raise NotFoundError("composition_template_not_found")
    font = session.get(FontVersion, template.font_version_id)
    return {
        "schema_version": 1,
        "template": {"id": template.id, "sha256": template.sha256},
        "font": {
            "id": font.id,
            "sha256": font.sha256,
            "storage_path": font.storage_path,
            "byte_size": font.byte_size,
            "face_index": font.face_index,
        },
        "parameters": CompositionParameters.model_validate(parameters or template.defaults_json).model_dump(),
        "output_spec": output_spec,
        "renderer": renderer_config(),
    }


def text_snapshot(config: dict, copy: dict, language: str) -> dict:
    return {**config, "content_language": language, "copy_payload": copy, "blocks": printable_blocks(copy)}


def read_font(snapshot: dict) -> bytes:
    try:
        return LocalStorage().resolve(snapshot["font"]["storage_path"]).read_bytes()
    except OSError as exc:
        raise CompositionError("font_missing", "font_version") from exc


def read_base(snapshot: dict) -> bytes:
    try:
        content = LocalStorage().resolve(snapshot["base"]["storage_path"]).read_bytes()
    except OSError as exc:
        raise CompositionError("base_unavailable", "base_artifact_id") from exc
    if hashlib.sha256(content).hexdigest() != snapshot["base"]["sha256"]:
        raise CompositionError("base_unavailable", "base_artifact_id")
    return content
