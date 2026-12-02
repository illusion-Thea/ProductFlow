# Image-set generation and editable overlays

## 1. Scope / Trigger

Read before changing flexible image-set generation, image dispatch, overlay composition, result history or downloads.
This is the independent 1–10-position workflow. Formal batches, adoption and R0 keep their existing contracts.
Shared verified administrator login remains the current authorization boundary; named-user/team isolation is separate work.
Related contracts: [image-set-analysis.md](image-set-analysis.md), [local-composition.md](local-composition.md).

## 2. Signatures

- `POST /api/image-sets/{id}/generations`: `expected_row_version`, `plan_version_id`, `language`,
  `acknowledge_possible_duplicate_charge`; returns 202 with an accepted round and independent item operations.
- `GET /{id}/generations[?offset&limit]`, `GET /{id}/generations/{round}[/status]` provide paginated rounds,
  one round's details and lightweight progress respectively. Status defers full accepted snapshots.
- `POST /{id}/generations/{round}/cancel`: `expected_generation_version`.
- `POST /{id}/generations/{round}/operations/{operation}/{cancel|retry|close-wait|resume-local|end-local}`:
  `expected_operation_version` and optional duplicate-charge acknowledgement.
- `POST /{id}/composites/{composite}/edit` creates a server composition draft. `PATCH /{id}/compositions/{draft}`
  takes `expected_draft_version`, `copy` and `layout`; `/preflight` takes its version; `/confirm` additionally
  takes `input_sha256` and `language`; `/preview` renders the supplied edit without persisting a new version.
- `GET /{id}/items/{item}/composites`, `GET /{id}/composites/{composite}[/content|/download]` bind immutable versions.
- All state-changing routes use the existing UUID receipt/environment protocol. Preview is a read-like POST.
- Migration 0040 adds `image_set_items`, `image_set_generations`, `image_set_generation_items`,
  `composite_download_events` and `composite_download_states`, and extends execution/composition ownership.

## 3. Contracts

New planning snapshots use prompt version 4 with a required per-position overlay layout in the same text request.
Earlier snapshots retain their original schema. Layoutless historical plans remain readable and require explicit
manual layout or new planning before generation; opening them does not call a model. Complete AI candidates still
require explicit selection. The layout records coordinates, box size, font size, line spacing, alignment, text/background
colors and negative-space guidance. Copy may be empty, producing a real wordless composite with an empty text layer.

Generation preparation validates original working-copy hashes, provider capabilities/limits, plan evidence, language,
fonts and every layout outside the accepting transaction. T1 locks the image-set root, rechecks versions/configuration,
then saves the immutable round, N item operations and Outbox rows. Every image uses the same frozen original evidence;
never chain another generated position as product evidence. Next-draft edits cannot rewrite accepted inputs.
Round progress has its own status version and must not invalidate the next-draft root row version on every tick.

One whole round may be active per root; one unresolved operation may own a stable position. Cancellation stops the round,
not the image-set root. New explicit rounds are permitted after completion/cancellation; cancelled work is never revived.
Dispatch, cancellation and local-stage admission serialize under the same root lock. Late results stay under their original
Attempt. Unknown requests retain quota/cost uncertainty, with no implicit resend. Successful existing composites remain readable.

The image path supports configured `mock` and `openai_images` bindings and calls Images edits with all originals and `n=1`.
Other provider kinds fail before acceptance. `images_style` is rejected for this path rather than silently ignored.
`IMAGE_SET_GENERATION_TIMEOUT_SECONDS` defaults to 180 (1–600). Provider snapshots freeze limits, endpoint, quality,
model, credential revision and timeout, never raw credentials. `IMAGE_SET_REAL_REQUEST_LIMIT` and execution gates also
apply to image requests. SDK/HTTP/queue retries are disabled. Known rejection status/request IDs and successful usage are
recorded; 408/5xx/lost transport outcomes are unknown, not zero-cost failures.

The worker must route both `model_text` and `model_image` to dispatch, `local_compose` to `execute_compose`, and storage to
the existing result handler. Actor registration alone does not prove that an image or local stage is executed.
After changing `latest_operation_id`, flush before a joined response query: sessions disable autoflush, so the response
otherwise still joins the previous operation even though the transaction later commits the new pointer.

Overlay rendering uses its own `image-set-overlay-v1` fingerprint, immutable font bytes/face/hash and exact glyph checks.
Contain adaptation may upscale/downscale and pads the requested canvas; no crop/stretch or separate text band is introduced.
The report stores actual oriented dimensions and transform. Empty copy does not reserve a blank band. Overflow, missing
glyphs/fonts and renderer changes block confirmation; no truncation, automatic rewriting/shrinking or silent fallback.
The old composition renderer and its accepted snapshots retain their original output.

Local edits append text/layout/composite versions and reuse the base. Resuming bounded local recovery retains the original
Attempt. After explicitly ending a local failure, a new retry must still be `local_composition` with explicit local stages
and the original provider provenance; it cannot re-enter `model_image` or relabel a real base as a mock output.
Database owner XOR/same-root/item/round/Attempt guards and immutable versions apply to both ownership families.
Migration 0040 adds image-set guards alongside the existing `m102_composition_guard` function, preserving its definition.

Preview and download read the same stored PNG and verify its hash/size. Only the download Response's completed body-send
callback appends a download event and first-completion marker. Preview and failed sends do not count; server transmission
completion does not prove browser disk persistence. The system retains independent layers while the downloaded PNG is flat.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Stale root/head/evidence, wrong language or active round/item | 409; no request accepted |
| Same receipt and payload | Original response; no duplicate operation |
| Changed receipt payload or wrong environment/owner | Conflict/rejection; no cross-root write |
| Layout missing/outside canvas, glyph/font/overflow failure | Actionable diagnostics; retain input; zero model calls |
| Definite provider 4xx except 408 | Failed call with known request ID; explicit retry only |
| 408, 5xx or ambiguous transport | Unknown call/cost, no implicit retry |
| Local rendering/storage failure | Finite local recovery then explicit resume/end; no model fallback |
| Cancelled round | No new generation/composition; old and late artifacts retain original provenance |
| Missing/changed composite bytes | Reject content/download; do not create a download marker |

## 5. Good / Base / Bad Cases

Good: save next-draft product information while the accepted round finishes from its frozen plan.
Base: edit copy, font size and position; confirm a new composite while retaining the previously viewed version.
Bad: treat `generation_count=10` as ten planned positions, repair local overflow with a paid image call, or infer adoption.

## 6. Tests Required

`test_image_set_generation.py` covers admission/CAS/receipts, separate rounds, local edits and same-file downloads.
`test_image_set_generation_recovery.py` covers unknown outcomes, explicit retries, cancellation/late bases,
original-attempt local resume and local-only retry after end. `test_image_set_image_provider.py` exercises the SDK using
an HTTP mock: multipart originals, `n=1`, timeout, request IDs, usage, definite rejection/unknown and no implicit retries.
`test_image_set_overlay.py` covers determinism, containment/upscaling, empty copy, glyph/overflow and immutable fonts.
Real PG/Redis `integration_tests/test_image_set_generation.py` verifies concurrent admission, duplicate delivery,
ownership/immutable guards and download markers. The populated migration fixture compares all old 0039 columns and the
pre-existing composition trigger definition across 0040. Existing prototype composition/lineage tests remain required.
The desktop browser regression is `scripts/verify_image_sets.py ui-generation`; it complements upload and planning runs.
Mock evidence does not establish real model fidelity, translation quality, R0 or capacity acceptance.

## 7. Wrong vs Correct

Wrong: a local-composition retry defaults to model stages, or its snapshot drops the original provider metadata.
Correct: retain provider provenance and pass `stage_kinds=[("compose", "local_compose")]`; assert unchanged ModelCall count.

Wrong: return a newly assigned latest operation before flushing with autoflush disabled.
Correct: flush the pointer under the transaction, then serialize the joined round response.
