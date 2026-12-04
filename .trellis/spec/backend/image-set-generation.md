# Image-set generation and editable overlays

## 1. Scope / Trigger

Read before changing flexible image-set generation, image dispatch, overlay composition, result history or downloads.
This is the independent 1–10-position workflow. Formal batches, adoption and R0 keep their existing contracts.
Shared verified administrator login remains the current authorization boundary; named-user/team isolation is separate work.
Related contracts: [image-set-analysis.md](image-set-analysis.md), [local-composition.md](local-composition.md).

### 2026-12-03 independent native output

Independent native plans use `render_mode=native`, one shared `style_brief`, and per-image exact copy/visual direction. The image request renders the complete poster; no font, overlay layout or local composition is required. Missing historical modes remain `local_overlay`; the overlay-specific rules below continue for those records and formal production.

Planning v6 retains the native response schema and writes `PlanDocument.native_prompt_version=2` on materialization.
Historical documents default to 1. `native_prompt(..., version=1|2)` preserves v1 bytes; v2 supports actual apparel wear,
type-specific presentation and plausible inferred structure. Unsupported compiler versions fail explicitly.
Preserve this metadata through manual plan saves, generation entries, pending position recompilation and revision
source inheritance. Missing historical slot/revision versions mean v1. Never replace the v1 constant globally: pending
confirmation compares its frozen prompt with recompilation. Only newly planned v6 outputs opt into v2; old accepted
work is not reinterpreted. No change to the database's allowed pending copy/prompt edits is needed.
Tests in `test_image_set_native.py` and `test_image_set_creative.py` cover edits, revisions, pending positions and old
default compilation; source, copy and reference ordering remain unchanged.

Migration0043 permits native CompositeVersion rows without base/text/layout layers, linked to the actual `native_image` artifact and original image attempt. Preserve provider bytes and report actual dimensions. Native text/image edits use an explicit new image revision with selected poster plus original product evidence and optional `copy`; local composition drafts reject native sources. Each local queue consumer owns its broker middleware, separate from the model consumer.

### Legacy compatibility with saved newer plans

Plans recognize `native_prompt_version` 1/2; absent historical metadata defaults to version1 and normal
serialization or plan edits emit that version. Explicit versions survive plan edits. Initial generation, pending-slot edits
and confirmation, and image revisions use the persisted compiler version. The version1 compiler remains
unchanged; version2 is the fixed implementation from the combined candidate. Already accepted operations
execute their frozen prompt without recompilation. Accepted planning snapshots with prompt version6
materialize version2; this combined branch submits new planning at prompt version6. Accepted version5
snapshots still materialize version1, without adding current creative context to their provider payload. Planning
hashes include a non-ID market, matching the newer reader while preserving old ID hashes. Verify both
versions through edits, pending confirmation, revision inheritance and immutable accepted execution.
Accepted text snapshots carrying `creative_context` pass that exact object through to the provider payload;
old snapshots without it retain their old payload. Mock the HTTP transport to verify payload preservation
and zero retries on success, definite refusal and uncertain responses without external requests.

## 2. Signatures

- `POST /api/image-sets/{id}/generations`: `expected_row_version`, `plan_version_id`, `language`,
  `acknowledge_possible_duplicate_charge`, optional `position_key`; returns 202 with an accepted round and independent item operations.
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
- `GET /{id}/generations/active` returns a lightweight active round or null, including an older reactivated round.
- `POST /{id}/composites/{composite}/image-revisions` creates a persistent changed-prompt draft. Its
  `GET/PATCH /{id}/image-revisions/{draft}` saves prompt/selected_asset_ids with `expected_draft_version`;
  `/preflight` freezes its hash, and `/confirm` accepts one image operation with optional duplicate-charge acknowledgement.
- `PUT /{id}/composites/{composite}/feedback` uses `expected_feedback_version`, feedback and optional reason.
  `PUT /{id}/generations/{round}/items/{position}/selection` uses `expected_selection_version` and composite_id or null.
  Their `/feedback-history` and `/selection-history` reads are paginated. No root draft CAS is consumed.
- Migration 0041 adds image revision drafts, feedback/selection states and immutable events; generations gain
  whole/single_revision kind and a source_composite_id. It preserves previous rows and prototype trigger definitions.

- Migration 0042 adds `confirmation_mode=all|per_slot` (old rounds remain all) and positive position row_version.
- With `position_key=kind-number`, first confirmation creates all positions but dispatches only that one.
- `PATCH /{id}/generations/{round}/items/{position}` takes `expected_item_version`, `copy`, `prompt`.
  `POST` to the same path plus `/confirm` takes `expected_item_version` and duplicate-charge acknowledgement.
  Both return the full round; confirmation is 202. UUID receipts use the `slots` route family.

## 3. Contracts

New planning snapshots use prompt version 4 with a required per-position overlay layout in the same text request.
Earlier snapshots retain their original schema. Per-slot confirmation initializes a missing layout with
`manual_overlay_layout`; existing AI layouts are preserved. The legacy all-position endpoint still requires layouts.
Opening or editing a plan never calls a model. Complete AI candidates still
require explicit selection. The layout records coordinates, box size, font size, line spacing, alignment, text/background
colors and negative-space guidance. Copy may be empty, producing a real wordless composite with an empty text layer.

Per-slot rounds retain pending positions without an operation. Only copy, user_prompt and its deterministic
base_prompt may change before acceptance; preserve all other snapshot fields, font, evidence and release.
The root lock serializes CAS/save/confirm/cancellation. Accepted positions, including cancelled operations, cannot
become editable again by clearing pointers. PostgreSQL guards enforce immutable evidence, +1 edit versions and
exact operation/input hashes on first binding. Confirmation re-derives the base prompt and validates the frozen
font/provider/evidence outside T1, then rechecks the position/provider/release in T1. Pending positions keep the
round active until accepted and settled, or explicit cancellation. No implicit dispatch or skipped-slot success.

`acknowledged_unknowns` queries real ModelCall outcomes, including unknown requests whose operation was cancelled.
Exclude another position's ordinary running/pending request. Store acknowledged operation IDs on both first and
subsequent admissions so later zero-model local composition preserves the explicit acknowledgement.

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

Changed-prompt revisions resolve composite → base artifact → image attempt → image operation. Never read originals
from a later local-composition snapshot or today's root draft. Freeze the historical original pool separately from
selected_asset_ids; its first entry remains mandatory even after current uploads are removed/reordered. The selected
composite supplies actual copy, language, font, layout and canvas. Future revisions replace one source_base, without
accumulating earlier generated bases as evidence. Only known schema-1 prompt prefixes/suffixes may be removed for editing.

Revision preflight reads hashes, actual image formats/dimensions and byte limits outside T1. Send source_base first,
primary original second, then explicitly selected supplemental originals in historical order, with real MIME/filenames.
The provider capacity includes the base; fewer than two inputs is unsupported. Six originals require an explicit subset.
Confirmation rechecks the draft, provider snapshot and source under the root lock. Never silently drop references.
The prompt distinguishes generated composition from product evidence. Each confirmation adds one accounted image request;
preflight, feedback, selection and local overlay editing add none.

Ready positions may revise while other initial positions run. Finished rounds reactivate on image revision, local edit,
retry or local resume; any other active round blocks that admission. A cancelled source instead creates one new
single_revision round, preserving original cancellation and using an empty current selection. The stable position remains
exclusive across rounds. Closed unknown operations require explicit duplicate-charge acknowledgement; preserve their IDs
in acceptance authorization, including later local edits, and never exempt an open unknown operation.
A valid late composite from a cancelled source operation can also seed an explicit new single_revision round. Do not
require that cancelled operation to become succeeded: validate the composite and source lineage, retain cancellation,
and enforce the same stable-position/active-round guards. A late base alone cannot start cancelled-round composition.

Feedback defaults to undecided/version 0 when no state exists; do not backfill fictional human events. Multiple versions
may be adopted. A current selection must be an adopted composite in exactly the same root/round/position. Revoke selected
adoption by clearing its selection/event first, then updating feedback, in one root-locked transaction. New, local and late
results never choose a current composite. Cancelled rounds still permit feedback and selection. These records do not count
as downloads, formal R0 results, deletion or model requests. SQL guards require ordered audit events and matching states.

Cross-base composite parents are allowed only for image/revision inputs naming the exact source composite and source base.
Cross-round text/layout parents additionally require an explicit cancelled-source single_revision relationship. Ordinary
local composition retains the same-base rule; prototype `m102_composition_guard` is unchanged.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Stale root/head/evidence, wrong language or active round/item | 409; no request accepted |
| Same receipt and payload | Original response; no duplicate operation |
| Changed receipt payload or wrong environment/owner | Conflict/rejection; no cross-root write |
| Pending position CAS / accepted or cancelled edit | 409; retain draft, no operation |
| Layout outside canvas, glyph/font/overflow failure | Actionable diagnostics; retain input; zero model calls |
| Definite provider 4xx except 408 | Failed call with provider request ID when supplied; retain private error response evidence; explicit retry only |
| 408, 5xx or ambiguous transport | Unknown call/cost, no implicit retry |
| Local rendering/storage failure | Finite local recovery then explicit resume/end; no model fallback |
| Cancelled round | No new generation/composition; old and late artifacts retain original provenance |
| Missing/changed composite bytes | Reject content/download; do not create a download marker |
| Stale feedback/selection/draft revision | 409; keep editor and original receipt identity |
| Foreign original, missing primary, over-capacity or changed provider after preflight | Reject before dispatch |
| Unadopted or cross-round current selection | Reject without changing existing choice |
| Selected adoption revoked concurrently with selection | Serialize; no selected non-adopted result can commit |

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

`test_image_set_provider_diagnostics.py` verifies that definite HTTP refusals retain the provider response body
in the existing private response spool, with the configured API key redacted and a 65,536-character limit plus
an explicit truncation marker. Preserve error codes/messages instead of retaining only the HTTP status.
Do not expose this raw evidence in public status responses or ordinary logs. HTTP 408/5xx remain unknown,
and neither diagnostics nor repeated delivery may trigger another provider request.

`test_image_set_image_revisions.py`, `test_image_set_results.py` and the HTTP SDK fixtures cover inherited input lineage,
reference subsets, one-position admission, unknown acknowledgement, JPEG base-first transport and feedback/choice CAS.
PG result tests cover concurrent revoke/select, protected audits, owner guards and cross-base/cross-round lineage.
The cancelled-source unit case covers a valid late composite whose original operation remains cancelled.
The registered `_result_actions` fixture verifies a fresh chain plus populated 0040 rounds; the retained `_image_sets`
fixture separately verifies all earlier business/accounting rows through 0041. Neither fixture is reset on reruns.

## 7. Wrong vs Correct

Wrong: a local-composition retry defaults to model stages, or its snapshot drops the original provider metadata.
Correct: retain provider provenance and pass `stage_kinds=[("compose", "local_compose")]`; assert unchanged ModelCall count.

Wrong: return a newly assigned latest operation before flushing with autoflush disabled.
Correct: flush the pointer under the transaction, then serialize the joined round response.

Per-slot tests: `test_image_set_slots.py` in unit and integration suites cover one-operation admission, pending
rounds, CAS conflicts, cancellation, immutable originals, Redis delivery, unknown accounting and accepted input guards.
Wrong: dropping null-operation positions from a joined query or marking the round finished after its first image.
Correct: outer join all positions and keep pending positions active until explicit confirmation/cancellation.

Native pending positions retain `copy` at the snapshot top level; overlay positions retain `composition.copy`.
Both save and confirmation compile from the visible copy/prompt. PostgreSQL migration 0043 permits the corresponding
unaccepted copy field without permitting evidence changes or edits after acceptance. Unit `test_image_set_native.py`
and PostgreSQL/Redis `test_image_set_native_postgres.py` cover first-position generation, pending copy changes,
idempotent confirmation and byte-identical native preview/download, with no fabricated local layers.
Managed `scripts/runtime_service.py` and standalone `image_set_worker.main` must use the same `start_workers` factory.
Starting only the remote queue leaves local-store deliveries unconsumed even when model calls succeed. Managed startup
retains a single-queue fallback only for older registered code snapshots that do not expose the factory.
