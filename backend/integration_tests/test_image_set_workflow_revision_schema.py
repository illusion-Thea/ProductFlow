"""0047 migration preserves every existing row and strengthens only reference revision binding."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.orm import Session
from test_image_set_workflow_schema import add, composite, context, rejected
from workflow_schema_history import history_snapshot

from alembic import command
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.image_set_result_models import ImageSetImageRevisionDraft


@pytest.fixture(scope='module')
def engine():
    path = os.environ.get('PF_WORKFLOW_REVISION_SCHEMA_EVIDENCE')
    if not path:
        pytest.skip('Requires registered mock migration runner')
    contract = json.loads(Path(os.environ['PF_RUNTIME_CONTRACT']).read_text())
    assert contract['mock_only'] and contract['role'] == 'migrate'
    database = sa.create_engine(get_settings().database_url)
    assert database.url.database == contract['database']['name']
    columns, before = history_snapshot(database)
    config = Config(str(Path(__file__).resolve().parents[1] / 'alembic.ini'))
    config.set_main_option('script_location', str(Path(__file__).resolve().parents[1] / 'alembic'))
    command.upgrade(config, '20261211_0047')
    _, after = history_snapshot(database, columns)
    assert before == after
    with database.connect() as conn:
        assert conn.scalar(sa.text('SELECT version_num FROM alembic_version')) == '20261211_0047'
    (Path(path)/'migration.json').write_text(json.dumps({'before': before, 'after': after, 'head': '20261211_0047',
                                                       'model_calls_added': 0}, indent=2))
    yield database
    database.dispose()


def test_revision_input_changes_invalidate_preflight(engine):
    with Session(engine) as session:
        _, ctx, _, _, drafts = context(session)
        first = composite(session, ctx, drafts[0])
        revision = add(session, ImageSetImageRevisionDraft, image_set_id=ctx.image_set_id,
                       source_composite_id=first.id, context_id=ctx.id, image_set_item_id=drafts[0].item_id,
                       prompt='保留商品', copy_override='', selected_asset_ids_json=[])
        revision.preflight_input_sha256 = 'a'*64
        revision.preflight_result_json = {'ready': True}
        revision.preflight_input_summary_json = {'image_count': 2}
        session.flush()
        changes = [('prompt', '新修改'), ('copy_override', '新文案'), ('selected_asset_ids_json', ['another'])]
        for field, value in changes:
            with rejected(session, 'image_set_workflow_revision_stale'):
                session.execute(sa.update(ImageSetImageRevisionDraft)
                                .where(ImageSetImageRevisionDraft.id == revision.id)
                                .values(**{field: value}, row_version=revision.row_version+1))
        revision.prompt = '新修改'
        revision.row_version += 1
        revision.preflight_input_sha256 = revision.preflight_result_json = revision.preflight_input_summary_json = None
        session.flush()  # ORM JSON null and SQL NULL both mean a cleared preflight.
        assert revision.prompt == '新修改'
        session.rollback()
