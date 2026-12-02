"""Frozen, single-request Images binding for independent image-set positions."""

from __future__ import annotations

import hashlib
import io
import json
from urllib.parse import urlsplit

from openai import APIStatusError
from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from productflow_backend.application.execution.ports import DispatchPermit, TransportResult
from productflow_backend.config import get_runtime_settings, get_settings
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash
from productflow_backend.infrastructure.db.models import ProviderProfile
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.image.images_provider import ImagesReferenceImage, OpenAIImagesClient
from productflow_backend.infrastructure.model_gateway import UnknownProviderOutcome
from productflow_backend.infrastructure.provider_config import (
    CAPABILITY_IMAGE_IMAGES,
    IMAGE_PURPOSE,
    ResolvedImageProviderConfig,
    _require_active_profile,
    _require_binding,
    _require_capability,
    _require_text_value,
    text_credential_revision,
)
from productflow_backend.infrastructure.storage import LocalStorage


def snapshot_image_set_provider(session: Session) -> dict:
    binding = _require_binding(session, IMAGE_PURPOSE)
    if binding.provider_kind not in {"mock", "openai_images"}:
        raise ExecutionConflict("当前套图逐图执行支持 Images API 或模拟供应商，请在设置中选择对应图片绑定")
    profile = _require_active_profile(binding) if binding.provider_kind != "mock" else None
    if profile:
        _require_capability(profile, CAPABILITY_IMAGE_IMAGES)
        address = urlsplit(profile.base_url or "https://api.openai.com/v1")
        if (address.scheme not in {"http", "https"} or not address.netloc
                or address.username or address.password or address.query or address.fragment or not profile.api_key):
            raise ExecutionConflict("图片供应商需要有效密钥和不含凭据的接口地址")
        if (binding.config_json or {}).get("images_style"):
            raise ExecutionConflict(
                "套图使用带原图的 Images 编辑接口，不支持 images_style 参数，请清除此参数后重新确认",
            )
    config = profile.config_json or {} if profile else {}
    limits = {}
    for key, default, maximum in (
        ("image_input_max_count", 6, 6),
        ("image_input_max_bytes", 25 * 1024 * 1024, 25 * 1024 * 1024),
        ("image_request_max_bytes", 64 * 1024 * 1024, 512 * 1024 * 1024),
    ):
        value = config.get(key, default)
        if type(value) is not int or not 1 <= value <= maximum:
            raise ExecutionConflict(f"供应商 {key} 配置无效")
        limits[key] = value
    allowed_sizes = config.get("image_allowed_sizes")
    if allowed_sizes is not None and (
        not isinstance(allowed_sizes, list) or not allowed_sizes
        or any(not isinstance(value, str) for value in allowed_sizes)
    ):
        raise ExecutionConflict("供应商允许的图片尺寸配置无效")
    return {
        "binding_id": binding.id, "provider_kind": binding.provider_kind,
        "model": _require_text_value(binding.model_settings_json, "model", "图片模型未配置",
                                     fallback_values=profile.default_models_json if profile else None,
                                     fallback_key="image_model"),
        "profile_id": profile.id if profile else None, "base_url": profile.base_url if profile else None,
        "credential_revision_ref": text_credential_revision(profile) if profile else None,
        "transport_kind": "real" if profile else "stub", "n": 1,
        "quality": binding.config_json.get("images_quality"),
        "style": binding.config_json.get("images_style"),
        "limits": limits, "allowed_sizes": allowed_sizes,
        "prompt_max_length": get_runtime_settings().image_session_prompt_max_length,
        "request_timeout_seconds": get_settings().image_set_generation_timeout_seconds,
    }


def read_generation_images(snapshot: dict) -> list[bytes]:
    limits, assets = snapshot["provider"]["limits"], snapshot["assets"]
    if not 1 <= len(assets) <= limits["image_input_max_count"]:
        raise ExecutionConflict("商品原图数量超出图片供应商限制")
    result = []
    for asset in assets:
        try:
            content = LocalStorage().resolve(asset["normalized_path"]).read_bytes()
        except OSError:
            raise ExecutionConflict("已确认的商品原图不可用，请核对素材") from None
        if hashlib.sha256(content).hexdigest() != asset["normalized_sha256"]:
            raise ExecutionConflict("已确认的商品原图校验失败")
        if len(content) > limits["image_input_max_bytes"]:
            raise ExecutionConflict("商品原图工作副本超过当前模型的单图字节限制")
        result.append(content)
    if sum(map(len, result)) + len(json.dumps(snapshot).encode()) + 64 * 1024 > limits["image_request_max_bytes"]:
        raise ExecutionConflict("商品原图总大小超过当前图片供应商的请求限制")
    return result


class ImageSetImageTransport:
    def __init__(self, snapshot: dict) -> None:
        self.snapshot_hash = canonical_hash(snapshot)
        self.provider = provider = snapshot["provider"]
        self.images = read_generation_images(snapshot)
        self.api_key = None
        if provider["transport_kind"] == "real":
            if get_settings().prototype_execution_enabled or get_settings().execution_stub_only:
                raise ExecutionConflict("当前实例仅允许模拟图片请求")
            with get_session_factory()() as session:
                profile = session.get(ProviderProfile, provider["profile_id"])
                if (profile is None or not profile.enabled or profile.archived_at or not profile.api_key
                        or text_credential_revision(profile) != provider["credential_revision_ref"]):
                    raise ExecutionConflict("已确认的图片供应商凭据已变化，请取消本轮后重新确认")
                _require_capability(profile, CAPABILITY_IMAGE_IMAGES)
                self.api_key = profile.api_key

    def send(self, permit: DispatchPermit) -> TransportResult:
        from productflow_backend.application.execution.dispatch import transport_permit_is_current

        if canonical_hash({k: v for k, v in permit.snapshot.items() if k != "stage_key"}) != self.snapshot_hash:
            raise UnknownProviderOutcome("image_set_dispatch_snapshot_mismatch")
        if not transport_permit_is_current(permit):
            raise UnknownProviderOutcome("image_set_dispatch_cancelled_or_expired")
        if self.provider["transport_kind"] == "stub":
            # Deliberately synthetic; the UI labels the transport. Never represent this as model quality evidence.
            with Image.open(io.BytesIO(self.images[0])) as original:
                image = ImageOps.exif_transpose(original).convert("RGB")
                image.thumbnail((800, 800), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="PNG")
            return TransportResult(f"mock-{permit.call_id}", output.getvalue(), "image/png")
        provider = self.provider
        client = OpenAIImagesClient(ResolvedImageProviderConfig(
            provider_kind="openai_images", model=provider["model"], api_key=self.api_key,
            base_url=provider["base_url"], provider_profile_id=provider["profile_id"],
            images_quality=provider["quality"], images_style=provider["style"],
            request_timeout_seconds=provider["request_timeout_seconds"],
        ))
        try:
            results = client.edit(
                image=[ImagesReferenceImage(bytes_data=data, mime_type="image/png",
                                            filename=f"original-{index + 1}.png")
                       for index, data in enumerate(self.images)],
                prompt=permit.snapshot["base_prompt"], size=permit.snapshot["size"], n=1,
            )
        except RuntimeError as error:
            cause = error.__cause__
            if isinstance(cause, APIStatusError) and 400 <= cause.status_code < 500 and cause.status_code != 408:
                # Store a sanitized, definite rejection with its actual request id. Never retry the call here.
                envelope = {"status": "failed", "http_status": cause.status_code}
                return TransportResult(cause.request_id, json.dumps(envelope).encode(), "application/json")
            raise UnknownProviderOutcome(
                "image_provider_outcome_unknown",
                request_id=cause.request_id if isinstance(cause, APIStatusError) else None,
            ) from None
        if len(results) != 1:
            raise UnknownProviderOutcome("image_set_requires_one_result")
        result = results[0]
        metadata = result.provider_output_json or {}
        return TransportResult(metadata.get("request_id") or metadata.get("response_id"),
                               result.bytes_data, result.mime_type, metadata.get("usage") or {})
