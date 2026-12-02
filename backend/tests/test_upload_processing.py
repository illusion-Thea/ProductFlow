from __future__ import annotations

import struct
import warnings
import zlib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from random import Random
from threading import Event, current_thread

import pytest
from PIL import Image, ImageOps, PngImagePlugin

from productflow_backend.infrastructure.image.upload_processing import (
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    UploadProcessingError,
    process_upload_image,
)

MAX_PIXELS = 16_000_000


def _encode(image: Image.Image, image_format: str = "PNG", **options: object) -> bytes:
    output = BytesIO()
    image.save(output, format=image_format, **options)
    return output.getvalue()


def _noise(size: tuple[int, int]) -> Image.Image:
    return Image.frombytes("RGB", size, Random(934).randbytes(size[0] * size[1] * 3))


@pytest.mark.parametrize("image_format", ["PNG", "JPEG", "WEBP"])
def test_supported_images_become_pixel_equivalent_png_without_upscaling(image_format: str) -> None:
    with _noise((28, 13)) as source:
        original = _encode(source, image_format)
    result = process_upload_image(original, max_pixels=MAX_PIXELS)
    with Image.open(BytesIO(original)) as before, Image.open(BytesIO(result.content)) as after:
        assert after.format == "PNG"
        assert after.size == before.size == (28, 13)
        assert after.tobytes() == before.convert("RGB").tobytes()
    assert result.mime_type == "image/png"
    assert (result.width, result.height) == (28, 13)
    assert result.original_size == len(original)
    assert result.processed_size == len(result.content)
    assert not result.resized


def test_actual_ten_mib_png_limit_shrinks_without_cropping_or_upscaling() -> None:
    with _noise((2048, 1800)) as image:
        original = _encode(image, compress_level=0)
    assert MAX_OUTPUT_BYTES < len(original) < MAX_INPUT_BYTES
    result = process_upload_image(original, max_pixels=MAX_PIXELS)
    assert result.resized
    assert result.processed_size <= 10 * 1024 * 1024
    assert result.original_size == len(original)
    assert 0 < result.width < 2048
    assert 0 < result.height < 1800
    assert abs(result.height - result.width * 1800 / 2048) <= 1
    with Image.open(BytesIO(result.content)) as processed:
        processed.verify()
        assert processed.size == (result.width, result.height)
        assert processed.format == "PNG"


def test_small_jpeg_is_checked_against_final_png_size() -> None:
    limit = 16_000
    with _noise((256, 128)) as image:
        original = _encode(image, "JPEG", quality=15)
    assert len(original) < limit
    with Image.open(BytesIO(original)) as decoded:
        assert len(_encode(decoded)) > limit
    result = process_upload_image(original, max_pixels=MAX_PIXELS, max_output_bytes=limit)
    assert result.resized
    assert result.processed_size <= limit
    assert result.width < 256
    assert abs(result.height - result.width / 2) <= 1


def test_exact_input_and_output_limits_are_inclusive() -> None:
    with _noise((32, 32)) as image:
        original = _encode(image)
    first = process_upload_image(original, max_pixels=MAX_PIXELS)
    result = process_upload_image(
        original, max_pixels=MAX_PIXELS, max_input_bytes=len(original), max_output_bytes=first.processed_size,
    )
    assert result.content == first.content
    assert not result.resized
    reduced = process_upload_image(original, max_pixels=MAX_PIXELS, max_output_bytes=first.processed_size - 1)
    assert reduced.resized
    assert reduced.processed_size < first.processed_size
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(original, max_pixels=MAX_PIXELS, max_input_bytes=len(original) - 1)
    assert error.value.code == "input_too_large"


def test_runtime_configuration_cannot_raise_the_original_file_ceiling() -> None:
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(b"x" * (MAX_INPUT_BYTES + 1), max_pixels=MAX_PIXELS, max_input_bytes=MAX_INPUT_BYTES * 2)
    assert error.value.code == "input_too_large"


@pytest.mark.parametrize("transparent_mode", ["RGBA", "LA", "P", "RGB", "L"])
def test_transparency_survives_normalization(transparent_mode: str) -> None:
    if transparent_mode == "P":
        image = Image.new("P", (3, 2), 0)
        image.putpalette([240, 40, 10, 20, 180, 200] + [0] * (768 - 6))
        image.putpixel((1, 1), 1)
        image.info["transparency"] = bytes([0, 137])
    elif transparent_mode == "RGB":
        image = Image.new("RGB", (3, 2), (10, 20, 30))
        image.putpixel((1, 1), (50, 60, 70))
        image.info["transparency"] = (10, 20, 30)
    elif transparent_mode == "L":
        image = Image.new("L", (3, 2), 8)
        image.putpixel((1, 1), 30)
        image.info["transparency"] = 8
    else:
        image = Image.new(transparent_mode, (3, 2), (240, 40, 10, 0) if transparent_mode == "RGBA" else (100, 0))
        image.putpixel((1, 1), (20, 180, 200, 137) if transparent_mode == "RGBA" else (150, 137))
    with image:
        original = _encode(image)
    result = process_upload_image(original, max_pixels=MAX_PIXELS)
    with Image.open(BytesIO(original)) as before, Image.open(BytesIO(result.content)) as after:
        assert after.mode == "RGBA"
        assert after.tobytes() == before.convert("RGBA").tobytes()


def test_resize_keeps_alpha_instead_of_flattening() -> None:
    with _noise((180, 90)) as image:
        image.putalpha(127)
        original = _encode(image)
    result = process_upload_image(original, max_pixels=MAX_PIXELS, max_output_bytes=6000)
    assert result.resized
    with Image.open(BytesIO(result.content)) as image:
        assert image.mode == "RGBA"
        assert image.getchannel("A").getextrema() == (127, 127)


@pytest.mark.parametrize("orientation", [2, 3, 6, 8])
def test_exif_is_applied_once_and_all_metadata_is_removed(orientation: int) -> None:
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", "private camera details")
    exif = Image.Exif()
    exif[274] = orientation
    exif[271] = "private camera name"
    with _noise((28, 13)) as image:
        original = _encode(image, exif=exif, pnginfo=metadata, icc_profile=b"private profile")
    result = process_upload_image(original, max_pixels=MAX_PIXELS)
    with Image.open(BytesIO(original)) as before, Image.open(BytesIO(result.content)) as after:
        with ImageOps.exif_transpose(before) as expected:
            assert after.size == expected.size
            assert after.tobytes() == expected.convert("RGB").tobytes()
        assert after.info == {}
        assert not after.getexif()
    assert not result.resized  # Orientation correction is not a downscale.
    again = process_upload_image(result.content, max_pixels=MAX_PIXELS)
    assert again.content == result.content


@pytest.mark.parametrize("image_format", ["PNG", "WEBP"])
def test_animated_images_are_rejected(image_format: str) -> None:
    with Image.new("RGB", (10, 10), "red") as first, Image.new("RGB", (10, 10), "blue") as second:
        original = _encode(first, image_format, save_all=True, append_images=[second], duration=100, loop=0)
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(original, max_pixels=MAX_PIXELS)
    assert error.value.code == "animated_image"


@pytest.mark.parametrize("image_format", ["BMP", "GIF", "TIFF"])
def test_supported_format_is_detected_from_bytes(image_format: str) -> None:
    with Image.new("RGB", (2, 2)) as image:
        original = _encode(image, image_format)
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(original, max_pixels=MAX_PIXELS)
    assert error.value.code == "unsupported_format"


@pytest.mark.parametrize("content,code", [(b"", "empty_image"), (b"not an image", "invalid_image")])
def test_empty_and_invalid_content_have_typed_errors(content: bytes, code: str) -> None:
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(content, max_pixels=MAX_PIXELS)
    assert error.value.code == code
    assert str(error.value)


@pytest.mark.parametrize("image_format", ["PNG", "JPEG", "WEBP"])
def test_truncated_image_is_rejected(image_format: str) -> None:
    with _noise((40, 20)) as image:
        original = _encode(image, image_format)
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(original[:len(original) // 2], max_pixels=MAX_PIXELS)
    assert error.value.code == "invalid_image"


def _with_dimensions(content: bytes, width: int, height: int) -> bytes:
    header = struct.pack(">II", width, height) + content[24:29]
    checksum = struct.pack(">I", zlib.crc32(b"IHDR" + header))
    return content[:16] + header + checksum + content[33:]


def test_pixel_limit_is_checked_before_image_decode(monkeypatch: pytest.MonkeyPatch) -> None:
    with Image.new("RGB", (2, 2)) as image:
        original = _with_dimensions(_encode(image), 4001, 4000)

    def forbidden_load(*args: object, **kwargs: object) -> None:
        pytest.fail("Oversize image must not be decoded")

    monkeypatch.setattr(Image.Image, "load", forbidden_load)
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(original, max_pixels=MAX_PIXELS)
    assert error.value.code == "pixel_limit"


def test_pixel_limit_accepts_exact_boundary() -> None:
    with Image.new("RGB", (20, 10)) as image:
        original = _encode(image)
    assert process_upload_image(original, max_pixels=200).width == 20
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(original, max_pixels=199)
    assert error.value.code == "pixel_limit"


@pytest.mark.parametrize("side", [10_000, 20_000])
@pytest.mark.parametrize("warning_action", ["ignore", "error"])
def test_pillow_bomb_warning_and_error_are_rejected_without_changing_global_limit(
    side: int, warning_action: str,
) -> None:
    global_limit = Image.MAX_IMAGE_PIXELS
    with Image.new("RGB", (2, 2)) as image:
        original = _with_dimensions(_encode(image), side, side)
    with warnings.catch_warnings():
        warnings.simplefilter(warning_action, Image.DecompressionBombWarning)
        with pytest.raises(UploadProcessingError) as error:
            process_upload_image(original, max_pixels=side * side)
    assert error.value.code == "pixel_limit"
    assert Image.MAX_IMAGE_PIXELS == global_limit


def test_concurrent_uploads_do_not_change_process_warning_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    with Image.new("RGB", (2, 2)) as image:
        content = _encode(image)
    transpose = ImageOps.exif_transpose
    first_entered, second_entered, first_finished = Event(), Event(), Event()

    def interleaved_transpose(image: Image.Image) -> Image.Image:
        if current_thread().name.endswith("_0"):
            first_entered.set()
            assert second_entered.wait(10)
        else:
            second_entered.set()
            assert first_finished.wait(10)
        return transpose(image)

    def first_upload() -> None:
        try:
            process_upload_image(content, max_pixels=100)
        finally:
            first_finished.set()

    monkeypatch.setattr(ImageOps, "exif_transpose", interleaved_transpose)
    # Keep any failing implementation's leaked filters isolated from the remaining test suite.
    with warnings.catch_warnings():
        warnings.simplefilter("default", Image.DecompressionBombWarning)
        before = warnings.filters.copy()
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="upload-review") as pool:
            first = pool.submit(first_upload)
            assert first_entered.wait(10)
            second = pool.submit(process_upload_image, content, max_pixels=100)
            first.result()
            second.result()
        assert warnings.filters == before


def test_impossibly_small_output_limit_reports_failure() -> None:
    with Image.new("RGB", (2, 2)) as image:
        original = _encode(image)
    with pytest.raises(UploadProcessingError) as error:
        process_upload_image(original, max_pixels=MAX_PIXELS, max_output_bytes=1)
    assert error.value.code == "output_too_large"


@pytest.mark.parametrize("limit", [0, -1, True, 1.5])
def test_invalid_runtime_limits_are_rejected(limit: int) -> None:
    with pytest.raises(ValueError, match="正整数"):
        process_upload_image(b"irrelevant", max_pixels=limit)
