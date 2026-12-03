"""Prepare selected delivery variants outside transactions; publish under the source lock."""

import hashlib
import io
from zipfile import ZIP_STORED, ZipFile

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.generation_queries import get_composite
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.image_set_exports import EXPORT_SIZES, ImageSetExportError, unavailable_reason
from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact
from productflow_backend.infrastructure.db.image_set_export_models import ImageSetExportVariant
from productflow_backend.infrastructure.image.exports import TRANSFORM_VERSION, read_export_file, resize_export
from productflow_backend.infrastructure.storage import LocalStorage


def variant_data(row: ImageSetExportVariant) -> dict:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


def filename(composite_id: str, size: int) -> str:
    return f"image-set-{composite_id}-{size}x{size}.png"


def option(data: dict) -> dict:
    prefix = f"/api/image-sets/{data['image_set_id']}/composites/{data['composite_id']}/exports/{data['id']}"
    return {
        "spec_id": data["spec_id"],
        "status": "ready",
        "reason": None,
        "file": {
            "id": data["id"],
            "width": data["width"],
            "height": data["height"],
            "byte_size": data["byte_size"],
            "sha256": data["sha256"],
            "preview_url": prefix + "/content",
            "download_url": prefix + "/download",
            "filename": filename(data["composite_id"], data["spec_id"]),
        },
    }


def snapshot(session: Session, root_id: str, composite_id: str) -> tuple[dict, dict[int, dict]]:
    composite = get_composite(session, root_id, composite_id)
    artifact = session.get(ExecutionArtifact, composite.artifact_id)
    if (
        not artifact
        or artifact.availability != "available"
        or artifact.sha256 != composite.output_sha256
        or not artifact.width
        or not artifact.height
    ):
        raise ImageSetExportError("原图暂不可用，请稍后重新打开。")
    source = {
        "image_set_id": root_id,
        "composite_id": composite_id,
        "source_artifact_id": artifact.id,
        "source_sha256": artifact.sha256,
        "width": artifact.width,
        "height": artifact.height,
        "storage_path": artifact.storage_path,
        "byte_size": artifact.byte_size,
    }
    cached = {
        row.spec_id: variant_data(row)
        for row in session.scalars(
            select(ImageSetExportVariant).where(
                ImageSetExportVariant.composite_id == composite_id,
                ImageSetExportVariant.transform_version == TRANSFORM_VERSION,
            )
        )
    }
    session.rollback()
    return source, cached


def response(source: dict, cached: dict[int, dict], failures: dict[int, str] | None = None) -> dict:
    variants = []
    for size in EXPORT_SIZES:
        reason = unavailable_reason(source["width"], source["height"], size)
        failed = (failures or {}).get(size)
        variants.append(
            {"spec_id": size, "status": "unavailable" if reason else "failed", "reason": reason or failed, "file": None}
            if reason or failed
            else option(cached[size])
            if size in cached
            else {"spec_id": size, "status": "not_prepared", "reason": None, "file": None}
        )
    return {key: source[key] for key in ("image_set_id", "composite_id", "source_sha256")} | {"variants": variants}


def inspect_exports(session: Session, root_id: str, composite_id: str) -> dict:
    source, cached = snapshot(session, root_id, composite_id)
    failures = {}
    for size, data in cached.items():
        try:
            read_export_file(data["storage_path"], data["sha256"], data["byte_size"])
        except ImageSetExportError as exc:
            failures[size] = exc.message
    return response(source, cached, failures)


def prepare_exports(session: Session, root_id: str, composite_id: str, sizes: list[int]) -> dict:
    source, cached = snapshot(session, root_id, composite_id)
    failures, prepared = {}, {}
    original = None
    for size in sizes:
        if reason := unavailable_reason(source["width"], source["height"], size):
            failures[size] = reason
            continue
        try:
            if size in cached and LocalStorage().resolve(cached[size]["storage_path"]).exists():
                read_export_file(cached[size]["storage_path"], cached[size]["sha256"], cached[size]["byte_size"])
                prepared[size] = cached[size]
                continue
            if original is None:
                original = read_export_file(source["storage_path"], source["source_sha256"], source["byte_size"])
            content = resize_export(original, size, (source["width"], source["height"]))
            digest = hashlib.sha256(content).hexdigest()
            if size in cached and (digest != cached[size]["sha256"] or len(content) != cached[size]["byte_size"]):
                raise ImageSetExportError("导出文件与历史记录不一致，请检查转换环境。")
            path, digest = LocalStorage().save_execution_bytes(
                f"artifacts/image-set-exports/{composite_id}/{TRANSFORM_VERSION}/{size}.png",
                content,
            )
            data = {
                "id": new_id(),
                "created_at": utcnow(),
                "image_set_id": root_id,
                "composite_id": composite_id,
                "source_artifact_id": source["source_artifact_id"],
                "source_sha256": source["source_sha256"],
                "spec_id": size,
                "width": size,
                "height": size,
                "transform_version": TRANSFORM_VERSION,
                "storage_path": path,
                "sha256": digest,
                "byte_size": len(content),
            }
            prepared[size] = cached.get(size, data)
        except ImageSetExportError as exc:
            failures[size] = exc.message
        except (OSError, ValueError):
            failures[size] = "导出文件保存失败，请检查存储空间后重试。"
    return {"source": source, "cached": cached, "prepared": prepared, "failures": failures}


def accept_exports(session: Session, prepared: dict) -> dict:
    source = prepared["source"]
    composite = session.scalar(
        select(CompositeVersion)
        .where(
            CompositeVersion.id == source["composite_id"],
            CompositeVersion.image_set_id == source["image_set_id"],
        )
        .with_for_update()
    )
    artifact = session.get(ExecutionArtifact, source["source_artifact_id"])
    if (
        not composite
        or composite.artifact_id != source["source_artifact_id"]
        or composite.output_sha256 != source["source_sha256"]
        or not artifact
        or artifact.availability != "available"
    ):
        raise ImageSetExportError("原图状态已变化，请重新打开导出面板。")
    cached = prepared["cached"].copy()
    for size, data in prepared["prepared"].items():
        existing = session.scalar(
            select(ImageSetExportVariant).where(
                ImageSetExportVariant.composite_id == composite.id,
                ImageSetExportVariant.spec_id == size,
                ImageSetExportVariant.transform_version == TRANSFORM_VERSION,
            )
        )
        if existing:
            cached[size] = variant_data(existing)
        else:
            session.add(ImageSetExportVariant(**data))
            cached[size] = data
    session.flush()
    return response(source, cached, prepared["failures"])


def variant_bytes(
    session: Session, root_id: str, composite_id: str, variant_ids: list[str]
) -> list[tuple[dict, bytes]]:
    get_composite(session, root_id, composite_id)
    rows = list(
        session.scalars(
            select(ImageSetExportVariant).where(
                ImageSetExportVariant.image_set_id == root_id,
                ImageSetExportVariant.composite_id == composite_id,
                ImageSetExportVariant.id.in_(variant_ids),
            )
        )
    )
    if len(rows) != len(variant_ids):
        raise NotFoundError("导出文件不存在或不属于当前图片版本。")
    data = sorted((variant_data(row) for row in rows), key=lambda row: row["spec_id"])
    session.rollback()
    return [(row, read_export_file(row["storage_path"], row["sha256"], row["byte_size"])) for row in data]


def zip_exports(files: list[tuple[dict, bytes]]) -> bytes:
    if len(files) != 2 or {row["spec_id"] for row, _ in files} != set(EXPORT_SIZES):
        raise ImageSetExportError("打包下载需要同一图片版本的 800 和 1200 两个规格。")
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for row, content in files:
            archive.writestr(filename(row["composite_id"], row["spec_id"]), content)
    return output.getvalue()
