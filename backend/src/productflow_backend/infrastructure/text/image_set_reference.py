"""Load only reviewed, hashed repository resources; no runtime developer skill dependency."""

from __future__ import annotations

import hashlib
import json
from importlib.resources import files


def reference_instructions() -> tuple[str, str]:
    root = files("productflow_backend").joinpath("infrastructure/text/prompts/image_set_reference")
    manifest = json.loads(root.joinpath("manifest.json").read_text(encoding="utf-8"))
    parts = []
    for name, digest in manifest["files"].items():
        if name not in {"rebuild.md", "preflight.md", "examples.json"}:
            raise ValueError("reference_rules_unknown_resource")
        content = root.joinpath(name).read_bytes()
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError("reference_rules_resource_hash_mismatch")
        parts.append(content.decode("utf-8"))
    if len(parts) != 3:
        raise ValueError("reference_rules_resource_missing")
    return manifest["version"], "\n\n".join(parts)
