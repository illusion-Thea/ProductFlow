import hashlib
import io

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from PIL import Image
from pydantic import ValidationError

from productflow_backend.application.composition.contracts import CompositionParameters
from productflow_backend.domain.composition import CompositionError, printable_blocks
from productflow_backend.infrastructure.poster.compositor import compose, preflight_composition, renderer_config


@pytest.fixture
def render_input():
    # Original synthetic font: no OS/license dependency, deliberately no emoji.
    chars = " ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789éñ中文案，。!?-"
    font = FontBuilder(1000, isTTF=True)
    names = [".notdef", *[f"uni{ord(char):04X}" for char in chars]]
    font.setupGlyphOrder(names)
    glyphs = {}
    for name in names:
        pen = TTGlyphPen(None)
        if name != "uni0020":
            pen.moveTo((50, 0))
            pen.lineTo((450, 0))
            pen.lineTo((450, 700))
            pen.lineTo((50, 700))
            pen.closePath()
        glyphs[name] = pen.glyph()
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics({name: (500, 0) for name in names})
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupCharacterMap({ord(char): f"uni{ord(char):04X}" for char in chars})
    font.setupNameTable({"familyName": "Synthetic M102", "styleName": "Regular"})
    font.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    font.setupPost()
    font_bytes = io.BytesIO()
    font.save(font_bytes)
    data = font_bytes.getvalue()
    base = io.BytesIO()
    Image.new("RGB", (90, 180), "#805080").save(base, format="PNG")
    copy = {"summary": "metadata never printed", "content": {"kind": "freeform", "text": "中文 Hello café"}}
    snapshot = {
        "renderer": renderer_config(),
        "font": {"sha256": hashlib.sha256(data).hexdigest(), "face_index": 0},
        "base": {"sha256": hashlib.sha256(base.getvalue()).hexdigest()},
        "parameters": CompositionParameters(font_size=24, text_height=180).model_dump(),
        "output_spec": {"width": 800, "height": 800},
        "blocks": printable_blocks(copy),
    }
    return snapshot, base.getvalue(), data


@pytest.mark.parametrize("text", ["中文 文案", "Baju selesa", "Pakaian nyaman", "Magandang damit café piñata"])
def test_deterministic_complete_text_and_proportions(render_input, text):
    snapshot, base, font = render_input
    snapshot["blocks"] = [{"id": "content.text", "text": text}]
    output, report = compose(snapshot, base, font)
    assert output == compose(snapshot, base, font)[0]
    assert "".join(line["text"] for line in report["lines"]) == text
    with Image.open(io.BytesIO(output)) as image:
        assert image.size == (800, 800)
    transform = report["base_transform"]
    assert transform["scale_x"] == transform["scale_y"]


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Hello 😀", "missing_glyph"),
        ("e\u0301", "unsupported_text_layout"),
        ("Hello\t", "unsupported_text_layout"),
        ("A" * 10000, "text_overflow"),
    ],
)
def test_errors_never_substitute_or_truncate(render_input, text, code):
    snapshot, _, font = render_input
    snapshot["blocks"] = [{"id": "content.text", "text": text}]
    with pytest.raises(CompositionError) as caught:
        preflight_composition(snapshot, font)
    assert caught.value.diagnostic.code == code
    assert caught.value.diagnostic.field == "content.text"


def test_font_hash_and_engine_are_frozen(render_input):
    snapshot, _, font = render_input
    with pytest.raises(CompositionError, match="font_hash_mismatch"):
        preflight_composition(snapshot, font + b"x")
    snapshot["renderer"]["version"] = "another-build"
    with pytest.raises(CompositionError, match="render_config_mismatch"):
        preflight_composition(snapshot, font)


def test_all_printable_fields_have_stable_pointers():
    block = {"id": "b", "label": "标签", "text": "正文", "note": "hidden", "visual_hint": "hidden"}
    assert [b["text"] for b in printable_blocks({"content": {"kind": "blocks", "blocks": [block]}})] == ["标签", "正文"]
    result = printable_blocks(
        {
            "content": {
                "kind": "layout_brief",
                "sections": [
                    {"title": "标题", "body": "说明", "items": [block], "visual_hint": "hidden"},
                ],
            }
        }
    )
    assert [b["text"] for b in result] == ["标题", "说明", "标签", "正文"]
    assert [b["id"] for b in result] == [
        "content.sections.0.title",
        "content.sections.0.body",
        "content.sections.0.items.0.label",
        "content.sections.0.items.0.text",
    ]


def test_newlines_and_spaces_are_not_rewritten(render_input):
    snapshot, _, font = render_input
    snapshot["parameters"].update(font_size=100, text_height=400)
    snapshot["blocks"] = [{"id": "content.text", "text": "A  B\n\nC"}]
    report = preflight_composition(snapshot, font)
    assert [line["text"] for line in report["lines"]] == ["A  B", "", "C"]


@pytest.mark.parametrize(
    ("parameters", "width", "code", "reason"),
    [
        ({"font_size": 256, "padding": 32}, 100, "text_overflow", "width"),
        ({"font_size": 256, "text_height": 32}, 800, "text_overflow", "height"),
        ({"padding": 400}, 800, "invalid_layout", None),
    ],
)
def test_layout_rejects_insufficient_space_with_diagnostic(render_input, parameters, width, code, reason):
    snapshot, _, font = render_input
    snapshot["parameters"].update(parameters)
    snapshot["output_spec"]["width"] = width
    snapshot["blocks"] = [{"id": "content.text", "text": "A"}]
    with pytest.raises(CompositionError) as caught:
        preflight_composition(snapshot, font)
    assert caught.value.diagnostic.code == code
    assert caught.value.diagnostic.field == ("content.text" if reason else "parameters")
    if reason:
        assert caught.value.diagnostic.context["reason"] == reason


@pytest.mark.parametrize("parameters", [{"font_size": 0}, {"text_color": "red"}, {"auto_shrink": True}])
def test_invalid_parameters_do_not_silently_fallback(parameters):
    with pytest.raises(ValidationError):
        CompositionParameters.model_validate(parameters)


def test_exif_normalized_base_and_hash_failure(render_input):
    snapshot, _, font = render_input
    buffer = io.BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (90, 180), "#805080").save(buffer, format="JPEG", exif=exif)
    base = buffer.getvalue()
    snapshot["base"]["sha256"] = hashlib.sha256(base).hexdigest()
    _, report = compose(snapshot, base, font)
    assert report["original_size"] == [90, 180] and report["oriented_size"] == [180, 90]
    assert report["base_transform"]["scale_x"] == report["base_transform"]["scale_y"]
    with pytest.raises(CompositionError, match="base_unavailable"):
        compose(snapshot, base + b"changed", font)
