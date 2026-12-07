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
from productflow_backend.infrastructure.model_gateway import ProviderResponseFailure, UnknownProviderOutcome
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
from productflow_backend.infrastructure.provider_diagnostics import exception_diagnostics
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


def read_generation_references(snapshot: dict) -> list[ImagesReferenceImage]:
    limits, assets = snapshot["provider"]["limits"], snapshot["assets"]
    base = snapshot.get("source_base")
    if not assets or len(assets) + bool(base) > limits["image_input_max_count"]:
        raise ExecutionConflict("底图和商品原图的总数量超出图片供应商限制，请明确选择补充原图")
    result = []
    inputs = ([{"normalized_path": base["storage_path"], "normalized_sha256": base["sha256"],
                "mime_type": base["mime_type"], "width": base["width"], "height": base["height"]}] if base else [])
    inputs += assets
    for index, asset in enumerate(inputs):
        try:
            content = LocalStorage().resolve(asset["normalized_path"]).read_bytes()
        except OSError:
            raise ExecutionConflict("已确认的商品原图不可用，请核对素材") from None
        if hashlib.sha256(content).hexdigest() != asset["normalized_sha256"]:
            raise ExecutionConflict("已确认的商品原图校验失败")
        if len(content) > limits["image_input_max_bytes"]:
            raise ExecutionConflict("商品原图工作副本超过当前模型的单图字节限制")
        try:
            with Image.open(io.BytesIO(content)) as image:
                mime = Image.MIME.get(image.format)
                extension = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(mime)
                if (extension is None or image.size != (asset["width"], asset["height"])
                        or getattr(image, "is_animated", False)
                        or (base and index == 0 and mime != base["mime_type"])):
                    raise ValueError("input_format")
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise ExecutionConflict("底图或商品原图格式与已确认记录不一致") from None
        name = "source-base" if base and index == 0 else f"original-{index + 1 - bool(base)}"
        result.append(ImagesReferenceImage(bytes_data=content, mime_type=mime, filename=f"{name}.{extension}"))
    if sum(len(image.bytes_data) for image in result) + len(json.dumps(snapshot).encode()) + 64 * 1024 > (
        limits["image_request_max_bytes"]
    ):
        raise ExecutionConflict("商品原图总大小超过当前图片供应商的请求限制")
    return result


def read_generation_images(snapshot: dict) -> list[bytes]:
    return [image.bytes_data for image in read_generation_references(snapshot)]


class ImageSetImageTransport:
    def __init__(self, snapshot: dict) -> None:
        self.snapshot_hash = canonical_hash(snapshot)
        self.provider = provider = snapshot["provider"]
        self.references = read_generation_references(snapshot)
        self.images = [image.bytes_data for image in self.references]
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
                image=self.references,
                prompt=permit.snapshot["base_prompt"], size=permit.snapshot["size"], n=1,
            )
        except ProviderResponseFailure:
            raise
        except RuntimeError as error:
            cause = error.__cause__
            if isinstance(cause, APIStatusError) and 400 <= cause.status_code < 500 and cause.status_code != 408:
                # Keep the same private response evidence as text analysis. A status code
                # alone cannot distinguish invalid inputs from a content-policy refusal.
                body = cause.response.text
                if self.api_key:
                    body = body.replace(self.api_key, "[redacted]")
                envelope = {
                    "status": "failed", "http_status": cause.status_code,
                    "provider_response": {"body": body[:65536], "truncated": len(body) > 65536},
                }
                return TransportResult(
                    (getattr(error, "diagnostics", None) or {}).get("provider_request_id") or cause.request_id,
                    json.dumps(envelope).encode(), "application/json",
                )
            raise UnknownProviderOutcome(
                "image_provider_outcome_unknown",
                cause=error, diagnostics=getattr(error, "diagnostics", None),
            ) from error
        if len(results) != 1:
            metadata = results[0].provider_output_json if results else {}
            diagnostics = exception_diagnostics(
                ValueError("image_set_requires_one_result"), provider_request_id=metadata.get("request_id"),
                http_status=metadata.get("http_status", 200), response_headers=metadata.get("response_headers"),
                transport_phase="response_parse",
            )
            diagnostics["response_structure"] = metadata.get("response_structure", {})
            raise ProviderResponseFailure("image_set_requires_one_result", diagnostics=diagnostics)
        result = results[0]
        metadata = result.provider_output_json or {}
        return TransportResult(metadata.get("request_id") or metadata.get("response_id"),
                               result.bytes_data, result.mime_type, metadata.get("usage") or {})
