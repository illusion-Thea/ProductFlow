"""Completed server transfers, independent of preview/adoption and browser disk persistence."""

from sqlalchemy import select

from productflow_backend.infrastructure.db.base import new_id, utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.image_set_generation_models import (
    CompositeDownloadEvent,
    CompositeDownloadState,
)
from productflow_backend.infrastructure.db.session import get_session_factory


def record_completed_download(root_id: str, composite_id: str, digest: str, size: int, actor: str) -> None:
    with get_session_factory()() as session, session.begin():
        composite = session.scalar(select(CompositeVersion).where(
            CompositeVersion.id == composite_id, CompositeVersion.image_set_id == root_id,
        ).with_for_update())
        if composite is None or composite.output_sha256 != digest:
            return
        now = utcnow()
        event = CompositeDownloadEvent(id=new_id(), created_at=now, composite_id=composite.id,
                                       actor_label=actor, sha256=digest, byte_size=size)
        session.add(event)
        session.flush()
        if session.get(CompositeDownloadState, composite.id) is None:
            session.add(CompositeDownloadState(
                composite_id=composite.id, first_event_id=event.id, first_completed_at=now,
            ))
