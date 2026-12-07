"""Bounded, deterministic PNG delivery; each size is resized directly from its source."""

import hashlib
import io

from PIL import Image, ImageOps
from PIL import __version__ as pillow_version

from productflow_backend.domain.composition import MAX_COMPOSITION_PIXELS, MAX_IMAGE_BYTES
from productflow_backend.domain.image_set_exports import EXPORT_SIZES, ImageSetExportError, unavailable_reason
from productflow_backend.infrastructure.storage import LocalStorage

TRANSFORM_VERSION = hashlib.sha256(f"square-png-v1|{pillow_version}|exif|lanczos|compress=6".encode()).hexdigest()


def read_export_file(path: str, digest: str, size: int) -> bytes:
    if not 0 < size <= MAX_IMAGE_BYTES:
        raise ImageSetExportError("图片文件大小超出允许范围。")
    try:
        with LocalStorage().resolve(path).open("rb") as stream:
            content = stream.read(size + 1)
    except OSError as exc:
        raise ImageSetExportError("图片文件不可用，请重新准备导出文件。") from exc
    if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
        raise ImageSetExportError("图片文件校验失败，请检查原图或导出文件。")
    return content


def resize_export(content: bytes, size: int, source_size: tuple[int, int]) -> bytes:
    if size not in EXPORT_SIZES or not 0 < len(content) <= MAX_IMAGE_BYTES:
        raise ImageSetExportError("导出规格或图片文件大小无效。")
    try:
        with Image.open(io.BytesIO(content)) as source:
            if source.width * source.height > MAX_COMPOSITION_PIXELS or getattr(source, "n_frames", 1) != 1:
                raise ImageSetExportError("原图像素过大或包含多帧，暂不支持导出。")
            if source.size != source_size:
                raise ImageSetExportError("原图实际尺寸与记录不一致，请检查原图。")
            orientation = source.getexif().get(274, 1)
            if orientation not in range(1, 9):
                raise ImageSetExportError("原图方向信息无效。")
            if reason := unavailable_reason(*source.size, size):
                raise ImageSetExportError(reason)
            image = ImageOps.exif_transpose(source)
            icc = image.info.get("icc_profile")
            image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
            image.info.clear()
            result = image.resize((size, size), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            result.save(buffer, format="PNG", compress_level=6, **({"icc_profile": icc} if icc else {}))
            output = buffer.getvalue()
            if len(output) > MAX_IMAGE_BYTES:
                raise ImageSetExportError("导出文件超过 25 MB，请下载原图。")
            return output
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ImageSetExportError("无法读取或转换原图，请检查图片文件。") from exc
