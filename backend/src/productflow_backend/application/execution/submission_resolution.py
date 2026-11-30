"""Explicitly resolve a lost browser intent under its original idempotency key."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from productflow_backend.domain.model_execution import ExecutionUnavailable
from productflow_backend.infrastructure.db.base import new_id
from productflow_backend.infrastructure.db.execution_models import ExecutionEvent, RequestIdempotency
from productflow_backend.infrastructure.db.execution_repository import request_is_closed


def request_outcome(row: RequestIdempotency | None) -> dict:
    if row is None or row.response_json is None:
        return {"status": "not_found"}
    if request_is_closed(row):
        return {"status": "closed"}
    return {
        "status": "committed",
        "resource_id": row.resource_id,
        "response_status": row.response_status,
        "response": row.response_json,
    }


def resolve_submission(session: Session, *, actor: str, route: str, key: str, client_digest: str) -> dict:
    """The unique insert waits for acceptance, or permanently rejects a later one.

    Do not overwrite an unfinished existing receipt: only our own fresh insert
    proves that no accepted transaction owns this key. No business operation is
    cancelled or created here, and no lookup miss grants permission to resubmit.
    """
    insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    try:
        inserted = session.scalar(
            insert(RequestIdempotency)
            .values(
                id=new_id(),
                actor_scope=actor,
                route_scope=route,
                idempotency_key=key,
                payload_sha256=client_digest,
                response_status=409,
                response_json={"detail": "submission_closed"},
            )
            .on_conflict_do_nothing(index_elements=["actor_scope", "route_scope", "idempotency_key"])
            .returning(RequestIdempotency.id)
        )
        row = session.scalar(
            select(RequestIdempotency)
            .where(
                RequestIdempotency.actor_scope == actor,
                RequestIdempotency.route_scope == route,
                RequestIdempotency.idempotency_key == key,
            )
            .with_for_update()
        )
        if row.response_json is None:
            raise ExecutionUnavailable("submission_unresolved_retry_same_key")
        result = request_outcome(row)
        if inserted is None:
            session.rollback()
            return result
        session.add(
            ExecutionEvent(
                event_type="submission_closed",
                dedupe_key=f"submission_closed:{row.id}",
                actor_label=actor,
                payload_json={"key": key, "route_scope": route, "client_payload_sha256": client_digest},
            )
        )
        session.flush()
    except DBAPIError as error:
        session.rollback()
        if getattr(error.orig, "sqlstate", None) in {"55P03", "57014", "40001", "40P01"}:
            raise ExecutionUnavailable("transaction_conflict_retry_same_idempotency_key") from None
        raise
    except Exception:
        session.rollback()
        raise
    try:
        session.commit()
    except DBAPIError:
        session.rollback()
        raise ExecutionUnavailable("commit_result_unknown_query_or_retry_the_same_idempotency_key") from None
    return result
