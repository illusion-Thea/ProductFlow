import io

import pytest
from PIL import Image, ImageOps

from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.infrastructure.image.masks import compare_result, prepare_inputs
from productflow_backend.presentation.schemas.prototype_masks import MaskPrepareRequest


def encoded(image, fmt="PNG", orientation=None):
    buffer = io.BytesIO()
    options = {}
    if orientation is not None:
        exif = image.getexif()
        exif[274] = orientation
        options["exif"] = exif
    image.save(buffer, format=fmt, **options)
    return buffer.getvalue()


def selection(**values):
    return {"preview_width": 200, "preview_height": 200,
            "rect": {"x": 50, "y": 60, "width": 40, "height": 30}, **values}


@pytest.mark.parametrize("orientation", range(1, 9))
def test_source_orientation_and_alpha_use_same_transform(orientation):
    base = Image.new("RGB", (40, 20), "blue")
    base.paste("red", (0, 0, 10, 10))
    alpha = Image.new("RGBA", base.size, (255, 255, 255, 255))
    alpha.paste((255, 255, 255, 0), (0, 0, 10, 10))
    raw = encoded(base, orientation=orientation)
    normalized, mask, report = prepare_inputs(raw, selection(), mask_png=encoded(alpha))
    expected = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    assert Image.open(io.BytesIO(normalized)).size == expected.size
    out_mask = Image.open(io.BytesIO(mask))
    assert out_mask.size == expected.size and out_mask.mode == "RGBA"
    for y in range(expected.height):
        for x in range(expected.width):
            assert (expected.getpixel((x, y)) == (255, 0, 0)) == (out_mask.getpixel((x, y))[3] == 0)
    assert report["orientation"] == orientation and report["edited_pixels"] == 100


def test_letterbox_to_actual_pixels_and_external_comparison():
    raw = encoded(Image.new("RGB", (400, 200), "blue"))
    base, mask, report = prepare_inputs(raw, selection())
    assert report["pixel_box"] == [100, 20, 180, 80]
    assert report["actual_size"] == [400, 200]
    assert report["preview_transform"]["offset_y"] == 50
    edited = Image.open(io.BytesIO(base))
    edited.putpixel((110, 30), (255, 0, 0, 255))
    edited.putpixel((0, 0), (255, 0, 0, 255))
    comparison = compare_result(base, mask, encoded(edited))
    assert comparison["inside_changed_pixels"] == comparison["outside_changed_pixels"] == 1
    assert comparison["human_review_required"]
    edited.putpixel((0, 1), (0, 0, 255, 0))
    assert compare_result(base, mask, encoded(edited))["outside_changed_pixels"] == 2


@pytest.mark.parametrize("rect", [
    {"x": 0, "y": 0, "width": 10, "height": 10},
    {"x": 100, "y": 100, "width": 101, "height": 10},
    {"x": 100, "y": 100, "width": 0, "height": 10},
    {"x": 0, "y": 50, "width": 200, "height": 100},
])
def test_invalid_empty_full_or_letterbox_rect_rejected(rect):
    with pytest.raises(BusinessValidationError):
        prepare_inputs(encoded(Image.new("RGB", (400, 200))), selection(rect=rect))


@pytest.mark.parametrize("mode,size,alpha,fmt", [
    ("RGB", (400, 200), 0, "PNG"), ("RGBA", (200, 400), 0, "PNG"),
    ("RGBA", (400, 200), 128, "PNG"), ("RGBA", (400, 200), 255, "PNG"),
    ("RGBA", (400, 200), 0, "PNG"), ("RGB", (400, 200), 0, "JPEG"),
])
def test_bad_png_alpha_dimensions(mode, size, alpha, fmt):
    image = Image.new(mode, size, (255, 255, 255, alpha) if mode == "RGBA" else "white")
    with pytest.raises(BusinessValidationError):
        prepare_inputs(encoded(Image.new("RGB", (400, 200))), selection(), mask_png=encoded(image, fmt))


def test_limits_orientation_and_result_size_are_not_silently_fixed():
    raw = encoded(Image.new("RGB", (400, 200)))
    with pytest.raises(BusinessValidationError):
        prepare_inputs(raw, selection(), limit=16)
    with pytest.raises(BusinessValidationError):
        prepare_inputs(encoded(Image.new("RGB", (400, 200)), orientation=9), selection())
    base, mask, _ = prepare_inputs(raw, selection())
    with pytest.raises(BusinessValidationError):
        compare_result(base, mask, encoded(Image.new("RGB", (200, 400))))


def test_request_rejects_ambiguous_selection_and_nonfinite_coordinates(configured_env):
    from pydantic import ValidationError

    request = {"expected_row_version": 1, "parent_composite_id": "p", "base_artifact_id": "b", "prompt": "edit",
               **selection()}
    MaskPrepareRequest.model_validate(request)
    for update in ({"alpha_png_base64": "a"}, {"preview_width": float("nan")}, {"prompt": " "}):
        with pytest.raises(ValidationError):
            MaskPrepareRequest.model_validate({**request, **update})
