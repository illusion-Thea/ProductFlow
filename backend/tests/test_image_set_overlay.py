import copy
import hashlib
import io

import pytest
from PIL import Image
from pydantic import ValidationError
from test_composition_rendering import render_input as render_input

from productflow_backend.domain.composition import CompositionError
from productflow_backend.domain.image_set_layouts import OverlayLayout
from productflow_backend.infrastructure.poster.overlay import (
    compose_overlay,
    overlay_renderer_config,
    preflight_overlay,
)


@pytest.fixture
def overlay_input(render_input):
    original, base, font = render_input
    snapshot = {
        "renderer": overlay_renderer_config(),
        "font": original["font"],
        "base": original["base"],
        "output_spec": {"width": 800, "height": 800},
        "parameters": OverlayLayout(x=210, y=530, box_width=380, box_height=240, font_size=32).model_dump(),
        "copy": "中文 Hello café",
    }
    return snapshot, base, font


def test_overlay_is_deterministic_and_full_canvas(overlay_input):
    snapshot, base, font = overlay_input
    before = copy.deepcopy(snapshot)
    output, report = compose_overlay(snapshot, base, font)
    assert output == compose_overlay(snapshot, base, font)[0]
    assert snapshot == before
    assert report["base_box"] == [0, 0, 800, 800]
    assert report["text_box"] == [210, 530, 590, 770]
    assert "".join(line["text"] for line in report["lines"]) == snapshot["copy"]
    assert report["fitted_size"] == [400, 800]
    assert report["base_transform"]["scale_x"] == report["base_transform"]["scale_y"] == 800 / 180
    with Image.open(io.BytesIO(output)) as image:
        assert image.size == (800, 800)
        assert image.getpixel((200, 0)) == (128, 80, 128)
        assert image.getpixel((599, 799)) == (128, 80, 128)
        assert image.getpixel((199, 0)) == (255, 255, 255)


def test_empty_layer_reserves_no_text_band_and_can_gain_copy(overlay_input):
    snapshot, base, font = overlay_input
    snapshot["copy"] = ""
    output, report = compose_overlay(snapshot, base, font)
    assert report["lines"] == []
    with Image.open(io.BytesIO(output)) as image:
        assert image.getpixel((400, 799)) == (128, 80, 128)
    snapshot["copy"] = "新"  # Missing glyphs still reject adding text, even after an empty composite.
    with pytest.raises(CompositionError, match="missing_glyph"):
        compose_overlay(snapshot, base, font)
    snapshot["copy"] = "中文"
    assert compose_overlay(snapshot, base, font)[0] != output


def test_position_and_size_edits_only_change_text(overlay_input):
    snapshot, base, font = overlay_input
    output, report = compose_overlay(snapshot, base, font)
    snapshot["parameters"].update(x=220, y=40, font_size=48)
    moved, moved_report = compose_overlay(snapshot, base, font)
    assert moved != output
    assert moved_report["base_transform"] == report["base_transform"]
    assert moved_report["text_box"] == [220, 40, 600, 280]
    with Image.open(io.BytesIO(moved)) as after, Image.open(io.BytesIO(output)) as before:
        assert after.crop((0, 300, 800, 500)).tobytes() == before.crop((0, 300, 800, 500)).tobytes()


@pytest.mark.parametrize("size", [(1600, 800), (200, 100), (173, 97)])
def test_contain_never_crops_or_stretches_aspect(overlay_input, size):
    snapshot, _, font = overlay_input
    source = Image.new("RGB", size, "#804020")
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    base = encoded.getvalue()
    snapshot["base"]["sha256"] = hashlib.sha256(base).hexdigest()
    snapshot["copy"] = ""
    output, report = compose_overlay(snapshot, base, font)
    width, height = report["fitted_size"]
    assert max(width, height) == 800
    assert abs(height - size[1] * width / size[0]) <= 0.5
    with Image.open(io.BytesIO(output)) as image:
        y = report["base_transform"]["y"]
        assert image.getpixel((0, y)) == (128, 64, 32)
        assert image.getpixel((799, y + height - 1)) == (128, 64, 32)
        assert image.getpixel((400, 0)) == (255, 255, 255)


def test_orientation_and_alpha_are_applied_before_fit(overlay_input):
    snapshot, _, font = overlay_input
    source = Image.new("RGBA", (180, 90), (128, 80, 128, 128))
    exif = Image.Exif()
    exif[274] = 6
    encoded = io.BytesIO()
    source.save(encoded, format="PNG", exif=exif)
    base = encoded.getvalue()
    snapshot["base"]["sha256"] = hashlib.sha256(base).hexdigest()
    snapshot["copy"] = ""
    output, report = compose_overlay(snapshot, base, font)
    assert report["original_size"] == [180, 90]
    assert report["oriented_size"] == [90, 180]
    assert report["fitted_size"] == [400, 800]
    with Image.open(io.BytesIO(output)) as image:
        assert image.mode == "RGB"
        assert image.getpixel((400, 400)) == (191, 167, 191)


@pytest.mark.parametrize(
    ("changes", "code"),
    [({"x": 600}, "invalid_layout"), ({"y": 700}, "invalid_layout"), ({"box_width": 1}, "text_overflow")],
)
def test_invalid_layout_is_not_repaired_implicitly(overlay_input, changes, code):
    snapshot, _, font = overlay_input
    snapshot["parameters"].update(changes)
    with pytest.raises(CompositionError, match=code):
        preflight_overlay(snapshot, font)


@pytest.mark.parametrize("changes", [{"font_size": True}, {"x": 0.5}, {"font_size": 7}, {"text_color": "red"}])
def test_layout_contract_is_strict(overlay_input, changes):
    snapshot, _, _ = overlay_input
    with pytest.raises(ValidationError):
        OverlayLayout.model_validate({**snapshot["parameters"], **changes})


@pytest.mark.parametrize("text", ["A" * 10000, "A\t", "😀", "e\u0301"])
def test_text_errors_retain_exact_input(overlay_input, text):
    snapshot, _, font = overlay_input
    snapshot["copy"] = text
    with pytest.raises(CompositionError):
        preflight_overlay(snapshot, font)
    assert snapshot["copy"] == text


def test_frozen_font_base_and_renderer_are_enforced(overlay_input):
    snapshot, base, font = overlay_input
    with pytest.raises(CompositionError, match="font_hash_mismatch"):
        compose_overlay(snapshot, base, font + b"x")
    with pytest.raises(CompositionError, match="base_unavailable"):
        compose_overlay(snapshot, base + b"x", font)
    snapshot["renderer"]["version"] = "m102-v1"
    with pytest.raises(CompositionError, match="render_config_mismatch"):
        compose_overlay(snapshot, base, font)
