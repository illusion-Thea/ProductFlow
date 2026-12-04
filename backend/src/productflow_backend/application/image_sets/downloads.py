"""Completed server transfers, independent of preview/adoption and browser disk persistence."""

from sqlalchemy import select

from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact
from productflow_backend.infrastructure.db.image_set_export_models import ImageSetExportVariant
from productflow_backend.infrastructure.db.image_set_generation_models import (
    CompositeDownloadEvent,
    CompositeDownloadState,
)
from productflow_backend.infrastructure.db.session import get_session_factory


def record_completed_download(
    root_id: str, composite_id: str, digest: str, size: int, actor: str, transfer_id: str | None = None,
) -> None:
    record_completed_transfer(root_id, composite_id, [(None, digest, size)], actor, transfer_id or new_id())


def record_completed_transfer(
    root_id: str, composite_id: str, members: list[tuple[str | None, str, int]], actor: str, transfer_id: str,
) -> None:
    with get_session_factory()() as session, session.begin():
        composite = session.scalar(select(CompositeVersion).where(
            CompositeVersion.id == composite_id, CompositeVersion.image_set_id == root_id,
        ).with_for_update())
        if composite is None:
            return
        for variant_id, digest, size in members:
            source = session.get(ImageSetExportVariant, variant_id) if variant_id else session.get(
                ExecutionArtifact, composite.artifact_id,
            )
            if (source is None or source.sha256 != digest or source.byte_size != size
                    or (variant_id and source.composite_id != composite.id)
                    or (not variant_id and composite.output_sha256 != digest)):
                raise ValueError("Completed transfer does not match immutable file evidence")
            existing = session.scalar(select(CompositeDownloadEvent.id).where(
                CompositeDownloadEvent.composite_id == composite.id, CompositeDownloadEvent.transfer_id == transfer_id,
                CompositeDownloadEvent.export_variant_id == variant_id,
            ))
            if existing:
                continue
            now = utcnow()
            event = CompositeDownloadEvent(id=new_id(), created_at=now, composite_id=composite.id,
                                           export_variant_id=variant_id, transfer_id=transfer_id,
                                           actor_label=actor, sha256=digest, byte_size=size)
            session.add(event)
            session.flush()
            if session.get(CompositeDownloadState, composite.id) is None:
                session.add(CompositeDownloadState(
                    composite_id=composite.id, first_event_id=event.id, first_completed_at=now,
                ))
                session.flush()
