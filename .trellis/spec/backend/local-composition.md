# Local composition (M1-02, verification only)

## 1. Scope / Trigger

Read before changing `application/composition`, `infrastructure/poster/{fonts,layout,compositor}.py`,
composition versions, prototype composition endpoints, or local-stage recovery. This slice is enabled by
the existing isolated prototype gate. Named accounts, production adoption/R0 and retention remain separate work.
M1-03 mask input and exact-layer recomposition contracts are in [mask-editing.md](mask-editing.md).

## 2. Signatures

- `template_config(session, template_id, output_spec, parameters=None)` freezes a template/font/renderer snapshot.
- `printable_blocks(copy)` returns ordered `{id, text}` fields without rewriting confirmed text.
- `preflight_composition(snapshot, font_bytes)` measures all text; `compose(snapshot, base_bytes, font_bytes)` returns PNG/report.
- `accept_operation(kind="local_composition", stage_kinds=[("compose", "local_compose")], ...)` is local only.
- `execute_compose(stage_id, generation)` publishes a durable render bundle before scheduling `store:compose`.
- `POST /api/prototype-tasks/{task}/items/{item}/composition-drafts`, `PATCH .../{draft}`,
  `POST .../{draft}/preflight`, `POST .../{draft}/confirm` use UUID `Idempotency-Key`.
- `GET .../composites/{composite}/content|download` bind a single immutable composite PNG.
- Migration 0035 registers six tables on the existing Base: font/template/text/layout versions, composition drafts,
  and composite versions. PostgreSQL triggers enforce immutable versions and item/base/output/attempt ownership.

## 3. Contracts

New prototype drafts opt in with `composition_template_id`; older accepted plans retain their base-only semantics.
Plan confirmation preflights each slot outside the accepting transaction and then checks the accepted plan hash.
The model snapshot keeps text-free base instructions; base storage, composition and final storage share the original Attempt.
A base-only historical Attempt is never rewritten into an original composite success; explicit composition creates a revision.

All printable `freeform.text`, block labels/text, section titles/bodies and item labels/text appear in the preview and renderer.
Summary, role, note and visual guidance remain metadata. Source field pointers survive wrapping. No truncation, font fallback,
text rewriting or automatic shrinking is allowed. The fixed template contains the base above the text area without cropping;
its report records original/oriented dimensions and the contain transform used by mask integration.

The font snapshot includes immutable bytes/hash and face index. Pillow, FreeType, engine and platform are recorded in the
renderer fingerprint. BASIC is explicit: combining/control characters are rejected; precomposed Latin accents and CJK are
checked against the font cmap. Fonts copied from the local machine stay in private verification storage, not the repository.
PNG output is bounded by 25 MB and canvas/base pixels by 16 million. Same accepted inputs/build produce the same PNG hash.

Create requires the task row version; draft updates/preflight require the draft row version; confirm requires both plus
`input_sha256` and `content_language`. Confirmation rechecks file/font readiness outside T1, then versions/hash under the task lock.
Recovery lookup uses `composition:{item}:create` or `composition:{draft}:update|preflight|confirm`. Replay precedes stale-version checks.

Composition admission locks the task/item, verifies the base source Attempt has ended successfully (or its local recovery was
explicitly ended), then calls `has_blocking_item_operation` anchored to that source. Never exempt an unresolved source merely
because the shared query excludes its own operation ID. Only closed unknown ancestors in this source's retry chain are historical;
newer or separate unknowns still block, including closed waits. Local revisions link their previous Attempt to the source so that
later local resume/retry retains the same ancestry guard. None of these steps changes unknown costs or quotas.

Render/store I/O occurs outside DB transactions. `spool/{attempt}/{compose-stage}/composition.json` stores PNG bytes, input/output
hashes and the layout report atomically. A subsequent delivery consumes this bundle, including after a process dies before DB acknowledgement.
Recovery retains the original Attempt and advances a finite LocalRecoveryExecution epoch. Deadline expiry waits for explicit resume/end.
New local attempts also use local stages. Generic retry after an ended composition must never default to model_image.
Cancellation invalidates queued/running local epochs under the same root lock; an already-rendering stale result is archived as late,
without scheduling new composition or reviving the root. No request or quota is refunded or inferred from local retries.

Ten initial composites yield `awaiting_output_confirmation`; this does not adopt them, complete a formal task, or settle R0.
Preview and attachment responses verify the same immutable file hash/size. They do not write a successful-download/retention marker.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Font absent/hash changed/invalid face | `font_missing`, `font_hash_mismatch`, `font_invalid` |
| Unsupported glyph or shaping | `missing_glyph`, `unsupported_text_layout`, field + codepoint |
| Text exceeds box | `text_overflow`, field + box/required space; preserve draft |
| Base missing/hash changed | `base_unavailable` |
| Renderer fingerprint changed | `render_config_mismatch`; no silent new renderer |
| Preflight invalid | Persist `ready=false` and diagnostics; no operation/model request |
| Stale draft/language/input or unresolved sibling | 409; keep local edits |
| Commit outcome uncertain | 503; query/replay original idempotency key |
| Transient local I/O | Bounded local redelivery until deadline; never model fallback |
| Cancelled root | Reject new draft confirmation/retry/recovery; historical files remain readable |

## 5. Good / Base / Bad Cases

Good: restore the exact font and resume the original compose Attempt; a storage retry consumes the durable PNG bundle.
Base: add a revised text/layout/composite version while retaining the selected old preview and original base bytes.
Bad: reuse the legacy poster renderer's default font/truncation, or call an image provider to repair local layout failure.

## 6. Tests Required

`test_composition_rendering.py` covers complete text projection, determinism, four copy languages, accents, missing glyphs,
overflow, font hashes and renderer mismatch. `integration_tests/test_composition_{api,constraints,execution}.py` cover
PostgreSQL immutable ownership, replay after ambiguous commit, base-only compatibility, original Attempt provenance,
process death after receipt, explicit resume/end, cancellation during render, and duplicate local delivery to two Redis workers.
Compare ModelCall rows and the independent stub transport journal before/after edits. SQLite migration compatibility is
regression evidence only. Use `scripts/m102_ui_regression.mjs` for actual React actions, errors and byte-identical browser downloads.
`test_composition_lineage.py` covers a nonterminal source, a successful successor of a closed unknown, zero-request local resume,
and a newer open/closed unknown branch. The dedicated migration fixture must bootstrap provider bindings before creating accepted
plans, and derive ledger table names from the actual ORM contracts. Failed fixtures/logs are retained, never reset to hide failure.

## 7. Wrong vs Correct

Wrong: `accept_operation(kind="local_composition", snapshot=...)` with default model stages.
Correct: pass explicit `[("compose", "local_compose")]`; acceptance, worker routing and model dispatch each reject the wrong kind.

Wrong: write a new text image over the base and keep the same preview URL.
Correct: append TextLayerVersion/LayoutVersion/CompositeVersion and bind preview/download to its immutable artifact.
