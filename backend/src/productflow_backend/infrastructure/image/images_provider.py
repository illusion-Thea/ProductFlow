"""OpenAI Images API provider (/v1/images/generations, /v1/images/edits).

Supports any OpenAI-compatible image generation endpoint (DALL-E, SD WebUI, ComfyUI wrappers, etc.).
"""

from __future__ import annotations

import logging
import time
from base64 import b64decode
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from typing import Any

from openai import OpenAI
from PIL import Image

from productflow_backend.application.contracts import PosterGenerationInput
from productflow_backend.application.language_policy import image_visible_text_requirements
from productflow_backend.config import get_runtime_settings
from productflow_backend.domain.enums import PosterKind
from productflow_backend.infrastructure.image.base import (
    GeneratedImagePayload,
    ImageProvider,
    image_dimensions_from_bytes,
    parse_size,
)
from productflow_backend.infrastructure.image.remote_output import MAX_IMAGE_BYTES, download_image
from productflow_backend.infrastructure.image.responses_provider import (
    build_responses_reference_images_from_poster,
    poster_has_reference_input,
)
from productflow_backend.infrastructure.model_gateway import ProviderResponseFailure
from productflow_backend.infrastructure.prompts import render_prompt_template
from productflow_backend.infrastructure.provider_config import (
    ResolvedImageProviderConfig,
    resolve_image_provider_config,
)
from productflow_backend.infrastructure.provider_diagnostics import (
    exception_diagnostics,
    field,
    request_id,
    response_shape,
    safe_headers,
    safe_message,
)
from productflow_backend.infrastructure.provider_transport import single_request_http_client

logger = logging.getLogger(__name__)

PROVIDER_REQUEST_FAILURE_MESSAGE = "图片供应商请求失败，请检查供应商配置后重试"
PROVIDER_MISSING_OUTPUT_MESSAGE = "图片供应商没有返回图片结果，请稍后重试"
OPTIONAL_FIELDS_FALLBACK_NOTE = {
    "kind": "fallback",
    "message": "供应商不支持部分可选参数，已按基础参数完成。",
}
MULTI_IMAGE_FALLBACK_NOTE = {
    "kind": "multi_image_fallback",
    "message": "供应商不支持多张编辑输入，已仅使用基图完成。",
}
IMAGES_API_MAX_N = 10


@dataclass(slots=True)
class ImagesAPIResult:
    bytes_data: bytes
    mime_type: str
    model_name: str
    size: str
    generated_at: datetime
    revised_prompt: str | None
    provider_request_json: dict[str, Any]
    provider_output_json: dict[str, Any]


@dataclass(slots=True)
class ImagesReferenceImage:
    bytes_data: bytes
    mime_type: str
    filename: str


def _mime_type_from_image_bytes(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


class OpenAIImagesClient:
    """Thin wrapper around the OpenAI Images API (generations + edits)."""

    provider_name = "openai-images"

    def __init__(self, provider_config: ResolvedImageProviderConfig | None = None) -> None:
        resolved_config = provider_config or resolve_image_provider_config()
        self.api_key = resolved_config.api_key
        self.base_url = resolved_config.base_url
        self.model = resolved_config.model
        self.quality = resolved_config.images_quality
        self.style = resolved_config.images_style
        self.request_timeout_seconds = resolved_config.request_timeout_seconds

    def _client(self, default_timeout_seconds: float = 300.0) -> OpenAI:
        if not self.api_key:
            raise RuntimeError("图片供应商档案缺少 API Key")
        http_client = single_request_http_client(self.request_timeout_seconds or default_timeout_seconds)
        kwargs: dict[str, Any] = {
            "api_key": self.api_key, "max_retries": 0, "http_client": http_client, "timeout": http_client.timeout,
        }
        if self.base_url:
            kwargs["base_url"] = self.base_url
        return OpenAI(**kwargs)

    def _request_images(
        self, client: OpenAI, method: str, params: dict, *, model: str, size: str,
        provider_request_json: dict, provider_output_json: dict,
    ) -> list[ImagesAPIResult]:
        started = time.monotonic()
        raw = None
        try:
            raw_api = getattr(client.images, "with_raw_response", None)
            try:
                raw = getattr(raw_api or client.images, method)(**params)
            except Exception as exc:
                diagnostics = exception_diagnostics(
                    exc, elapsed_ms=int((time.monotonic() - started) * 1000),
                    secrets=(self.api_key or "",),
                )
                if diagnostics["http_status"] is not None and 200 <= diagnostics["http_status"] < 300:
                    diagnostics["transport_phase"] = "response_parse"
                    raise ProviderResponseFailure(PROVIDER_MISSING_OUTPUT_MESSAGE, diagnostics=diagnostics) from exc
                error = RuntimeError(PROVIDER_REQUEST_FAILURE_MESSAGE)
                error.diagnostics = diagnostics
                raise error from exc
            headers = raw.headers if raw_api else {}
            status = raw.status_code if raw_api else 200
            try:
                response = raw.parse() if raw_api else raw
            except Exception as exc:
                diagnostics = exception_diagnostics(
                    exc, http_status=status, response_headers=headers,
                    elapsed_ms=int((time.monotonic() - started) * 1000), transport_phase="response_parse",
                    secrets=(self.api_key or "",),
                )
                diagnostics["response_structure"] = {"body": "unparseable"}
                raise ProviderResponseFailure(PROVIDER_MISSING_OUTPUT_MESSAGE, diagnostics=diagnostics) from exc
            return self._parse_response(
                response, model=model, size=size, provider_request_json=provider_request_json,
                provider_output_json=provider_output_json, response_headers=headers,
                http_status=status, started=started,
            )
        finally:
            if hasattr(client, "close"):
                client.close()

    def _parse_response(
        self,
        response: Any,
        *,
        model: str,
        size: str,
        provider_request_json: dict[str, Any],
        provider_output_json: dict[str, Any] | None = None,
        response_headers: Any = None,
        http_status: int = 200,
        started: float | None = None,
    ) -> list[ImagesAPIResult]:
        started = started if started is not None else time.monotonic()
        results: list[ImagesAPIResult] = []
        usage = field(response, "usage")
        receipt_metadata = {
            "request_id": request_id(response, response_headers, (self.api_key or "",)),
            "response_id": (safe_message(field(response, "id"), (self.api_key or "",))[:255]
                            if isinstance(field(response, "id"), str) else None),
            "http_status": http_status,
            "response_headers": safe_headers(response_headers, (self.api_key or "",)),
            "response_structure": response_shape(response),
        }
        provider_output_json = {**(provider_output_json or {}),
                                **{key: value for key, value in receipt_metadata.items() if value is not None}}
        now = datetime.now(UTC)
        phase = "response_parse"
        try:
            provider_output_json["usage"] = usage.model_dump(mode="json") if hasattr(usage, "model_dump") else usage
            if provider_output_json["usage"] is not None and not isinstance(provider_output_json["usage"], dict):
                raise ValueError("image_response_usage_invalid")
            data = field(response, "data")
            if not isinstance(data, list) or not data:
                raise ValueError("image_response_data_missing_or_invalid")
            for item in data:
                phase = "image_decode"
                b64, url = field(item, "b64_json"), field(item, "url")
                if b64 is not None and b64 != "":
                    if not isinstance(b64, str):
                        raise ValueError("image_base64_type_invalid")
                    if len(b64) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
                        raise ValueError("image_output_too_large")
                    image_bytes = b64decode(b64, validate=True)
                elif isinstance(url, str) and url:
                    phase = "image_download"
                    image_bytes = download_image(url)
                else:
                    raise ValueError("image_response_output_missing")
                phase = "image_validation"
                if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
                    raise ValueError("image_output_size_invalid")
                with Image.open(BytesIO(image_bytes)) as image:
                    if image.format not in {"PNG", "JPEG", "WEBP"} or getattr(image, "is_animated", False):
                        raise ValueError("image_output_format_invalid")
                    mime_type = Image.MIME[image.format]
                    image.verify()
                results.append(
                    ImagesAPIResult(
                        bytes_data=image_bytes, mime_type=mime_type, model_name=model, size=size, generated_at=now,
                        revised_prompt=field(item, "revised_prompt"), provider_request_json=provider_request_json,
                        provider_output_json=provider_output_json,
                    )
                )
        except Exception as exc:
            diagnostics = exception_diagnostics(
                exc, provider_request_id=receipt_metadata["request_id"], http_status=http_status,
                response_headers=response_headers, elapsed_ms=int((time.monotonic() - started) * 1000),
                transport_phase=phase, secrets=(self.api_key or "",),
            )
            diagnostics["response_structure"] = receipt_metadata["response_structure"]
            raise ProviderResponseFailure(PROVIDER_MISSING_OUTPUT_MESSAGE, diagnostics=diagnostics) from exc
        return results

    def _with_productflow_metadata(
        self,
        provider_output_json: dict[str, Any] | None,
        *,
        notes: list[dict[str, Any]],
        requested_image_count: int | None = None,
        effective_image_count: int | None = None,
    ) -> dict[str, Any]:
        output = dict(provider_output_json or {})
        metadata = dict(output.get("_productflow") or {})
        if notes:
            metadata["notes"] = notes
        if requested_image_count is not None:
            metadata["requested_image_count"] = requested_image_count
        if effective_image_count is not None:
            metadata["effective_image_count"] = effective_image_count
        if metadata:
            output["_productflow"] = metadata
        return output

    def _should_retry_without_optional_fields(self, request_params: dict[str, Any]) -> bool:
        return any(key in request_params for key in ("quality", "style"))

    def generate(
        self,
        *,
        prompt: str,
        size: str,
        model: str | None = None,
        quality: str | None = None,
        style: str | None = None,
        n: int = 1,
    ) -> list[ImagesAPIResult]:
        client = self._client()
        req_model = model or self.model
        req_quality = quality or self.quality
        req_style = style or self.style

        request_params: dict[str, Any] = {
            "model": req_model,
            "prompt": prompt,
            "size": size,
            "n": n,
        }
        # GPT Image models always return base64 and reject response_format.
        if not req_model.startswith("gpt-image-"):
            request_params["response_format"] = "b64_json"
        if req_quality:
            request_params["quality"] = req_quality
        if req_style:
            request_params["style"] = req_style

        provider_output_json = self._with_productflow_metadata(None, notes=[])
        return self._request_images(
            client, "generate", request_params,
            model=req_model,
            size=size,
            provider_request_json={k: v for k, v in request_params.items() if k != "response_format"},
            provider_output_json=provider_output_json,
        )

    def edit(
        self,
        *,
        image: bytes | Sequence[ImagesReferenceImage],
        prompt: str,
        size: str,
        mask: bytes | None = None,
        model: str | None = None,
        quality: str | None = None,
        n: int = 1,
    ) -> list[ImagesAPIResult]:
        client = self._client(240.0)
        req_model = model or self.model
        req_quality = quality or self.quality

        image_files, image_metadata = self._build_image_files(image)

        request_params: dict[str, Any] = {
            "model": req_model,
            "image": image_files[0] if len(image_files) == 1 else image_files,
            "prompt": prompt,
            "size": size,
            "n": n,
        }
        # GPT Image models always return base64 and reject response_format.
        if not req_model.startswith("gpt-image-"):
            request_params["response_format"] = "b64_json"
        if req_quality:
            request_params["quality"] = req_quality
        if mask is not None:
            mask_file = BytesIO(mask)
            mask_file.name = "mask.png"
            request_params["mask"] = mask_file

        log_params = self._sanitize_edit_request_params(
            request_params,
            image_count=len(image_files),
            image_metadata=image_metadata,
            has_mask=mask is not None,
        )

        provider_output_json = self._with_productflow_metadata(
            None, notes=[], requested_image_count=len(image_files), effective_image_count=len(image_files),
        )
        return self._request_images(
            client, "edit", request_params,
            model=req_model,
            size=size,
            provider_request_json=log_params,
            provider_output_json=provider_output_json,
        )

    def _build_image_files(
        self,
        image: bytes | Sequence[ImagesReferenceImage],
    ) -> tuple[list[BytesIO], list[dict[str, str]]]:
        if isinstance(image, bytes):
            image_file = BytesIO(image)
            image_file.name = "image.png"
            return [image_file], [{"filename": "image.png", "mime_type": _mime_type_from_image_bytes(image)}]

        files: list[BytesIO] = []
        metadata: list[dict[str, str]] = []
        for index, reference in enumerate(image, start=1):
            image_file = BytesIO(reference.bytes_data)
            image_file.name = reference.filename or f"image-{index}.png"
            files.append(image_file)
            metadata.append({"filename": image_file.name, "mime_type": reference.mime_type})
        if not files:
            raise RuntimeError("图片供应商缺少编辑输入图片")
        return files, metadata

    def _sanitize_edit_request_params(
        self,
        request_params: dict[str, Any],
        *,
        image_count: int,
        image_metadata: list[dict[str, str]],
        has_mask: bool,
    ) -> dict[str, Any]:
        log_params = {k: v for k, v in request_params.items() if k not in {"image", "mask", "response_format"}}
        log_params["image_count"] = image_count
        log_params["images"] = image_metadata
        log_params["has_mask"] = has_mask
        return log_params


class OpenAIImagesImageProvider(ImageProvider):
    """ImageProvider implementation backed by the standard OpenAI Images API."""

    provider_name = "openai-images"
    prompt_version = "images-api-v1"

    def __init__(self, provider_config: ResolvedImageProviderConfig | None = None) -> None:
        self.provider_config = provider_config or resolve_image_provider_config()

    def generate_poster_image(
        self,
        poster: PosterGenerationInput,
        kind: PosterKind,
    ) -> tuple[GeneratedImagePayload, str]:
        return self.generate_poster_images(poster=poster, kind=kind, count=1)[0]

    def generate_poster_images(
        self,
        poster: PosterGenerationInput,
        kind: PosterKind,
        count: int,
    ) -> list[tuple[GeneratedImagePayload, str]]:
        if count <= 0:
            return []
        settings = get_runtime_settings()
        client = OpenAIImagesClient(self.provider_config)

        size = poster.image_size or (
            settings.image_main_image_size if kind == PosterKind.MAIN_IMAGE else settings.image_promo_poster_size
        )
        prompt = self._build_prompt(poster, kind, size, settings)
        reference_images = self._build_reference_images_from_poster(poster)
        request_options = self._request_options_from_tool_options(poster.tool_options)
        results: list[ImagesAPIResult] = []
        remaining = count

        while remaining > 0:
            batch_count = min(remaining, IMAGES_API_MAX_N)
            if reference_images:
                batch_results = client.edit(
                    image=reference_images,
                    prompt=prompt,
                    size=size,
                    n=batch_count,
                    **request_options,
                )
            else:
                batch_results = client.generate(prompt=prompt, size=size, n=batch_count, **request_options)
            results.extend(batch_results)
            if len(batch_results) < batch_count:
                break
            remaining -= batch_count

        if len(results) < count:
            raise RuntimeError(PROVIDER_MISSING_OUTPUT_MESSAGE)

        return [
            (self._payload_from_images_result(result, kind=kind, size=size, index=index), result.model_name)
            for index, result in enumerate(results[:count], start=1)
        ]

    def _request_options_from_tool_options(self, tool_options: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(tool_options, dict):
            return {}
        options: dict[str, Any] = {}
        model = self._optional_tool_text(tool_options.get("model"))
        quality = self._optional_tool_text(tool_options.get("quality"))
        if model:
            options["model"] = model
        if quality:
            options["quality"] = quality
        return options

    def _optional_tool_text(self, value: Any) -> str | None:
        normalized = "" if value is None else str(value).strip()
        return normalized or None

    def _payload_from_images_result(
        self,
        result: ImagesAPIResult,
        *,
        kind: PosterKind,
        size: str,
        index: int,
    ) -> GeneratedImagePayload:
        width, height = parse_size(size)
        dims = image_dimensions_from_bytes(result.bytes_data)
        if dims:
            width, height = dims

        return GeneratedImagePayload(
            kind=kind,
            bytes_data=result.bytes_data,
            mime_type=result.mime_type,
            width=width,
            height=height,
            variant_label=f"v{index}",
            provider_output_json=result.provider_output_json,
        )

    def _build_prompt(self, poster: PosterGenerationInput, kind: PosterKind, size: str, settings: Any) -> str:
        copy_mode = poster.copy_prompt_mode == "copy"
        template = settings.prompt_poster_image_template if copy_mode else settings.prompt_poster_image_edit_template
        return render_prompt_template(
            template,
            {
                "product_name": poster.product_name,
                "category": poster.category or "",
                "price": poster.price or "",
                "source_note": poster.source_note or "",
                "instruction": poster.instruction or "Free image generation.",
                "context_block": self._build_context_block(poster),
                "reference_policy": (
                    settings.prompt_poster_image_reference_policy if poster_has_reference_input(poster) else ""
                ),
                "visible_text_language_hint": poster.visible_text_language_hint or "",
                "size": size,
                "kind": kind.value,
                "kind_label": "main image" if kind == PosterKind.MAIN_IMAGE else "promotional poster",
                "kind_requirements": self._build_kind_requirements(
                    kind,
                    visible_text_language_hint=poster.visible_text_language_hint,
                ),
            },
        )

    def _build_context_block(self, poster: PosterGenerationInput) -> str:
        lines: list[str] = []
        if poster.product_name:
            lines.append(f"- Subject: {poster.product_name}")
        if poster.category:
            lines.append(f"- Category/type: {poster.category}")
        if poster.price:
            lines.append(f"- Price: {poster.price}")
        if poster.source_note:
            lines.append(f"- Additional notes: {poster.source_note}")
        if poster.copy_prompt_mode == "copy" and poster.structured_copy_context:
            lines.append(
                "- Available copy text (use only when visible text is requested or clearly useful; "
                "do not render field names, labels, or context notes):\n"
                f"{poster.structured_copy_context}"
            )
        if poster.reference_images or poster.source_image is not None:
            reference_paths = {str(reference.path.resolve()) for reference in poster.reference_images}
            if poster.source_image is not None:
                reference_paths.add(str(poster.source_image.resolve()))
            lines.append(f"- Reference image count: {len(reference_paths)}")
            if poster.source_image is not None:
                lines.append("- Source product image: input image 1")
            reference_labels = [
                f"{reference.label or reference.filename} (role: {reference.role or 'reference'})"
                for reference in poster.reference_images
            ]
            if reference_labels:
                lines.append(f"- Reference images: {'; '.join(reference_labels)}")
        return "\n".join(lines) if lines else "- No explicit upstream context."

    def _build_kind_requirements(self, kind: PosterKind, *, visible_text_language_hint: str | None = None) -> str:
        return image_visible_text_requirements(kind, visible_text_language_hint=visible_text_language_hint)

    def _build_reference_images_from_poster(self, poster: PosterGenerationInput) -> list[ImagesReferenceImage]:
        return [
            ImagesReferenceImage(
                bytes_data=reference.bytes_data,
                mime_type=reference.mime_type,
                filename=reference.filename or f"reference-{index}.png",
            )
            for index, reference in enumerate(build_responses_reference_images_from_poster(poster), start=1)
        ]
