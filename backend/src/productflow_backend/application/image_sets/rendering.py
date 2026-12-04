"""Frozen font/template resources and layers for independently owned image sets."""

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from productflow_backend.config import get_runtime_settings
from productflow_backend.domain.composition import CompositionError
from productflow_backend.domain.image_set_layouts import OverlayLayout, overlay_blocks
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.composition_models import (
    CompositionTemplateVersion,
    FontVersion,
    LayoutVersion,
    TextLayerVersion,
)
from productflow_backend.infrastructure.poster.overlay import overlay_renderer_config
from productflow_backend.infrastructure.storage import LocalStorage

COPY_LANGUAGES = {"zh": "zh-CN", "ms": "ms-MY", "id": "id-ID", "fil": "fil-PH"}


def prepare_font() -> tuple[dict, bytes]:
    path = get_runtime_settings().poster_font_path
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise CompositionError("font_missing", "font_version") from exc
    digest = hashlib.sha256(content).hexdigest()
    storage_path, _ = LocalStorage().save_execution_bytes(f"artifacts/fonts/{digest}/font.bin", content)
    return {"sha256": digest, "storage_path": storage_path, "byte_size": len(content), "face_index": 0}, content


def register_template(session: Session, font: dict) -> dict:
    insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    session.execute(insert(FontVersion).values(
        id=new_id(), created_at=utcnow(), **font, format="sfnt", source_ref="configured-image-set-font",
    ).on_conflict_do_nothing(index_elements=["sha256", "face_index"]))
    saved_font = session.scalar(select(FontVersion).where(
        FontVersion.sha256 == font["sha256"], FontVersion.face_index == font["face_index"],
    ))
    schema = OverlayLayout.model_json_schema()
    digest = canonical_hash({"font": font["sha256"], "schema": schema, "renderer": overlay_renderer_config()})
    key = f"overlay-{digest}"
    session.execute(insert(CompositionTemplateVersion).values(
        id=new_id(), created_at=utcnow(), template_key=key, version=1, schema_version=1,
        font_version_id=saved_font.id, defaults_json={}, parameter_schema_json=schema, sha256=digest,
    ).on_conflict_do_nothing(index_elements=["template_key", "version"]))
    template = session.scalar(select(CompositionTemplateVersion).where(CompositionTemplateVersion.template_key == key))
    return {
        "template": {"id": template.id, "sha256": template.sha256},
        "font": {key: getattr(saved_font, key) for key in ("id", "sha256", "storage_path", "byte_size", "face_index")},
        "renderer": overlay_renderer_config(), "schema_version": 1,
    }


def image_set_owner(operation) -> dict:
    return {key: getattr(operation, key) for key in (
        "image_set_id", "image_set_item_id", "image_set_generation_id", "image_set_generation_item_id",
    )}


def create_overlay_layers(session: Session, operation, snapshot: dict, actor: str) -> tuple[str, str]:
    owner = image_set_owner(operation)
    text = TextLayerVersion(
        **owner, content_language=snapshot["content_language"],
        source_copy_json={"content": {"kind": "freeform", "text": snapshot["copy"]}},
        printable_blocks_json=overlay_blocks(snapshot["copy"]), content_sha256=canonical_hash(snapshot["copy"]),
        confirmed_at=utcnow(), confirmed_by_label=actor,
        parent_id=snapshot.get("parent_text_layer_id"),
    )
    layout = LayoutVersion(
        **owner, template_version_id=snapshot["template"]["id"], output_spec_json=snapshot["output_spec"],
        resolved_params_json=snapshot["parameters"], renderer_config_json=snapshot["renderer"],
        sha256=canonical_hash({key: snapshot[key] for key in ("template", "parameters", "output_spec", "renderer")}),
        parent_id=snapshot.get("parent_layout_id"),
    )
    session.add_all([text, layout])
    session.flush()
    return text.id, layout.id
