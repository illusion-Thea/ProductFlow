"""Local composition invariants, independent of providers and persistence."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from productflow_backend.domain.errors import BusinessValidationError

COMPOSITION_SCHEMA = 1
MAX_TEXT_CHARACTERS = 10_000
MAX_TEXT_BLOCKS = 100
MAX_COMPOSITION_PIXELS = 16_000_000
MAX_IMAGE_BYTES = 25 * 1024 * 1024


@dataclass(frozen=True)
class CompositionDiagnostic:
    code: str
    field: str = ""
    context: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class CompositionError(BusinessValidationError):
    def __init__(self, code: str, field: str = "", **context: Any) -> None:
        super().__init__(code)
        self.diagnostic = CompositionDiagnostic(code, field, context or None)


def printable_blocks(copy: dict[str, Any]) -> list[dict[str, str]]:
    """Project every printable field, preserving its text and source pointer."""
    blocks: list[dict[str, str]] = []

    def add(pointer: str, text: str | None) -> None:
        if text is not None and text != "":
            blocks.append({"id": pointer, "text": text})

    content = copy["content"]
    match content["kind"]:
        case "freeform":
            add("content.text", content["text"])
        case "blocks":
            for index, block in enumerate(content["blocks"]):
                add(f"content.blocks.{index}.label", block.get("label"))
                add(f"content.blocks.{index}.text", block["text"])
        case "layout_brief":
            for index, section in enumerate(content["sections"]):
                prefix = f"content.sections.{index}"
                add(prefix + ".title", section.get("title"))
                add(prefix + ".body", section.get("body"))
                for item_index, block in enumerate(section.get("items", [])):
                    add(f"{prefix}.items.{item_index}.label", block.get("label"))
                    add(f"{prefix}.items.{item_index}.text", block["text"])
        case _:
            raise CompositionError("unsupported_copy_kind", "content.kind")
    if not blocks:
        raise CompositionError("printable_text_required", "content")
    if len(blocks) > MAX_TEXT_BLOCKS or sum(len(b["text"]) for b in blocks) > MAX_TEXT_CHARACTERS:
        raise CompositionError("composition_text_limit", "content")
    return blocks
