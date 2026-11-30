from uuid import UUID

from pydantic import Field

from productflow_backend.application.composition.contracts import CompositionParameters
from productflow_backend.application.contracts import CopyPayloadV2
from productflow_backend.domain.prototype import ContentLanguage
from productflow_backend.presentation.schemas.prototype_tasks import VersionRequest


class CompositionDraftRequest(VersionRequest):
    base_artifact_id: UUID
    parent_composite_id: UUID | None = None
    content_language: ContentLanguage
    copy_payload: CopyPayloadV2
    template_version_id: UUID
    parameters: CompositionParameters


class CompositionUpdateRequest(VersionRequest):
    copy_payload: CopyPayloadV2
    parameters: CompositionParameters


class CompositionConfirmRequest(VersionRequest):
    expected_draft_row_version: int = Field(ge=1)
    content_language: ContentLanguage
    input_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
