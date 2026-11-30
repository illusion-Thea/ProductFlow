from __future__ import annotations

import hashlib
import unicodedata
from io import BytesIO

from fontTools.ttLib import TTFont, TTLibError
from PIL import ImageFont

from productflow_backend.domain.composition import CompositionError


def checked_font(data: bytes, snapshot: dict, size: int, blocks: list[dict]) -> ImageFont.FreeTypeFont:
    if hashlib.sha256(data).hexdigest() != snapshot["sha256"]:
        raise CompositionError("font_hash_mismatch", "font_version")
    try:
        with TTFont(BytesIO(data), fontNumber=snapshot["face_index"]) as source:
            cmap = source.getBestCmap() or {}
            for block in blocks:
                for character in block["text"]:
                    if character == "\n":
                        continue
                    category = unicodedata.category(character)
                    # BASIC cannot promise complex shaping. Reject instead of changing text/engine.
                    if category.startswith("C") or category.startswith("M"):
                        raise CompositionError(
                            "unsupported_text_layout", block["id"], codepoint=f"U+{ord(character):04X}"
                        )
                    if cmap.get(ord(character)) in {None, ".notdef"}:
                        raise CompositionError("missing_glyph", block["id"], codepoint=f"U+{ord(character):04X}")
        return ImageFont.truetype(
            BytesIO(data), size=size, index=snapshot["face_index"], layout_engine=ImageFont.Layout.BASIC
        )
    except CompositionError:
        raise
    except (OSError, TTLibError, ValueError, IndexError) as exc:
        raise CompositionError("font_invalid", "font_version") from exc
