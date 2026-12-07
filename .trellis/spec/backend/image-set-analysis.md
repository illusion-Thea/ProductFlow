# Independent Image-Set Analysis

## 1. Scope / Trigger

Read when changing flexible image-set drafts, evidence uploads, analysis, planning, or execution delivery.
This is the shared-login functional trial approved in decisions Q1–Q12. It does not implement named
accounts, formal ten-slot production, R0, image generation, composition, or product attachment.

## 2. Signatures

- `POST/GET /api/auth/verified-session`: existing administrator key, signed session, explicit key verification.
- `POST/GET /api/image-sets`; `GET/PATCH /{id}`; `POST /{id}/assets` with multipart `images`,
  `expected_row_version`, optional `replace_asset_id`; `DELETE /{id}/assets/{asset_id}` with version body.
- `GET /{id}/assets/{asset_id}/preview`: authorized original evidence, including retained historical inputs.
- `POST /{id}/analyses` → 202 `{operation_id, status}`; `GET /{id}/status` is lightweight.
- `GET /{id}/analyses` and `GET /{id}/analyses/{analysis_id}` expose immutable results on demand.
- `POST /{id}/operations/{operation_id}/{cancel|retry|close-wait|resume-local|end-local}`.
- `GET /api/image-sets/requests/context`; `GET /requests/{key}?route=...`;
  `POST /requests/{key}/resolve` with `route`, `payload_sha256`, `environment`.
- Migration `20261202_0037`: `image_sets`, `image_set_assets`, `image_set_analyses`, exact
  `execution_operations.image_set_id` owner. Existing execution history is preserved.
- Migration `20261202_0038`: nullable `processed_byte_size`, `original_width`, `original_height`,
  `resized` on assets. Original `byte_size` retains its meaning. Historical unknown values remain null;
  list/detail serialization never reads image files to guess metadata.
- Worker commands: `python -m productflow_backend.image_set_worker worker|publisher|scanner`.

## 3. Contracts

All image-set reads/writes require `is_authenticated` **and** `admin_key_verified`; disabling the
legacy public-access toggle or possessing a settings unlock cannot bypass this. All holders of the
shared key share the same records; there is no individual or team authorization claim.

Mutations use UUID `Idempotency-Key`, `expected_row_version`, and (for actions)
`expected_operation_version`. Same key/payload replays the receipt. Changed payload/stale version
returns 409. Browser writes include `X-Image-Set-Environment`, an opaque HMAC identity bound to
database, storage, environment ID and session secret. Resolving a lost response never resubmits it;
an unused key is transactionally closed so delayed work cannot commit afterwards.

Draft fields are `platform`, `market`, `language`, `product_info_text`, `user_supplementary_input`,
`groups`, `types`, `sizes`. Legacy `info` is accepted for compatibility but excluded from normal serialization.
`market` accepts only `ID/MY/PH`, defaults to `ID`, and appears in normal model dumps, fresh responses and
newly saved records. Reading an old record supplies the default without changing stored JSON. Null and
unknown fields remain invalid (`extra=forbid`). Create/update request `idempotency_payload()` removes
only a market omitted by the caller, preserving deployed legacy request hashes without changing normal
serialization. Explicit market values remain part of the hash. Cached receipts replay their original JSON
verbatim, which may omit market. An update omitting market preserves an existing stored value under the
root lock/CAS transaction after request hashing. Test historical create/update receipt replay, normal
defaults, explicit read/edit/write round trips, omitted save preservation and stale-save rejection.
The fixed PR25 bridge's absence-preserving domain serializer remains a historical compatibility artifact;
this combined version uses the normal defaults above and request-only hash normalization.
Legacy info fields: `name/audience/sellingPoints/profile/craft/experience/styling`.
Languages: `zh/ms/id/fil`; analysis and UI are Chinese. Changing metadata does not call a model.
Effective count can be zero while drafting and cannot exceed ten. Main/detail dimensions are
separate, integer multiples of 16, minimum 512 and within the runtime maximum. No silent resizing.

`image_set_max_assets` defaults to 6 and `image_set_info_max_length` to 16000. Runtime DTOs expose
these and `image_set_upload_max_pixels` (default and maximum 80,000,000). The legacy
`upload_max_pixels` remains independent for other upload paths. Original image-set files have no byte-size ceiling (user update,
2026-12-02). Retired `image_set_upload_max_bytes` environment/DB values are ignored; settings imports
accept and omit that legacy key. It is absent from current settings/runtime/export DTOs.
Only the image-set asset route calls `read_validated_image_upload(..., enforce_byte_limit=False,
max_pixels=settings.image_set_upload_max_pixels)`;
all other callers retain their raw-byte limits. `process_upload_image(content, max_pixels=...,
max_output_bytes=...)` has no raw-byte limit argument. The Compose Nginx exception is scoped to
`/api/image-sets/{id}/assets`; other paths retain the existing 20m request cap.
PNG/JPEG/WebP must match actual format, be single-frame, and satisfy pixel limits. Keep immutable
original bytes and EXIF-normalized PNG bytes/hashes. The upload processor limits the final PNG to
10 MiB. Encode at original dimensions first; do not downscale merely for exceeding the old 16 MP
ceiling. Preserve alpha; proportionally downscale only when PNG bytes exceed the cap, without cropping.
Within the eight-encode work bound, refine toward the cap and keep the largest passing dimensions found;
every resize samples the original pixels. Avoid redundant full-resolution copies when normalizing.
Old settings exports without the new pixel key preserve its current effective value on import. Persist
actual original/processed byte sizes, dimensions and resized flag. Do not re-encode processor output:
preview, hash and analysis must use these exact final bytes. Replacing/removing an active input retains its
historical record and bytes. Provider limits also apply to the normalized input and total request.

Python 3.12 warning filters are process-global. Concurrent upload processing must not temporarily
change `warnings.catch_warnings`, warning filters or Pillow globals. Enforce runtime/Pillow pixel
ceilings explicitly; the pure processor leaves global settings and filters unchanged.

Analysis freezes original/angle order, hashes, complete product text and supplement, source provenance,
literal instructions/response format, provider/model/limits, credential revision, revision number and hash.
`info_provenance` distinguishes manual input, edited suggestions, and unchanged previous analysis.
Neither user editing nor AI output confirms facts. An unchanged AI-only suggestion cannot become
`user_input`; image sources must reference this accepted input set.

### 2026-12-07 free-text analysis contract

1. **Scope / trigger:** flexible image-set analysis, draft storage/history and the necessary downstream
   planning input adaptation. UI implementation is a separate task; no database migration is needed because
   drafts, analysis results and accepted snapshots use existing JSON columns.
2. **Signatures:** both draft text fields default to empty strings. Each has its own runtime
   `image_set_info_max_length` limit (default 16000 Unicode code points); no truncation. `POST /{id}/analyses`
   additionally accepts optional `user_supplementary_input`. Omission uses the saved value; explicit `""`
   clears it; null is invalid. Accept the supplied supplement in the same locked/CAS/idempotent transaction
   as the operation. Invalid/stale requests cannot modify it. Config and images remain saved-root inputs.
3. **Contracts:** analysis prompt v5 requests Chinese plain text with seven `[分类名称]` headings and blank
   lines, no JSON/fences. The actual Responses request uses `text.format.type=text`. User supplement has
   priority over visible facts and inferred suggestions; retain explicit materials, benefits and negative
   constraints. User claims remain attributed; inference stays a suggestion. Preserve identity, adult fictional
   models, no copied faces, no regional appearance stereotypes and no fabricated measured/medical claims.
   The model still receives original image bytes, platform and frozen creative context. Free text is never
   parsed back into seven fields, including user-defined/reordered/no-title paragraphs.
4. **History / compatibility:** schema-v2 results store both texts. Analysis responses expose both at the
   top level for all versions. Legacy schema-v1 `result` keeps its sections and evidence; adapt its nonempty
   sections to `[标题]\n内容` in historical order for display, with empty supplement. Explicit new text,
   including empty text, wins over legacy `info`. Read adaptation never mutates stored JSON. New saves
   persist unified fields; omitted supplements on legacy saves preserve the existing value. Preserve old
   omitted-field request hashes and exact cached receipts. Frozen old analysis operations still parse JSON,
   validate per-section evidence and count their accepted limit without new display headings.
5. **Downstream / provenance:** planning prompt v7 consumes complete text plus supplement. Allow the two
   names in `PlanSource.info_fields` while keeping legacy source names. Freeze previous analysis text and
   legacy section evidence; unchanged AI output cannot become manual input. Whole-document editing does
   not confirm all claims. Both texts participate in new plan hashes. Untouched old records retain their
   old hash/provenance form; saving a unified draft upgrades its input contract. Accepted old operations
   continue with their frozen inputs. Candidate selection, local editing and metadata changes add no calls.
6. **Errors / tests:** reject blank/fenced/JSON analysis responses and results above the accepted limit;
   retain raw evidence/usage with no automatic retry. Autofill only replaces `product_info_text` under the
   existing cancellation and revision guards. Cover these in `test_image_set_free_text.py`, legacy receipt
   fixtures and analysis/planning SDK MockTransport tests. Stub output cannot establish real model quality.
7. **Wrong / correct:** changing only the snapshot loses text at the transport whitelist. Forward both texts
   to the actual request. Reconstructing seven fields from edited text loses custom content; pass it verbatim.
   Converting stored historical results in-place destroys provenance; adapt only their read representation.

### 2026-12-03 creative direction for independent image sets

1. **Scope / trigger:** applies to this flexible image-set trial's analysis and planning. The user's permissive
   category/function/hidden-structure inference decision does not change formal garment fact-version contracts.
2. **Signatures:** `ImageSetDraft.market: ID|MY|PH = ID`; analysis prompt v4, planning prompt v6; frozen
   `creative_context` carries category, market and built-in platform/model direction to the actual multimodal payload.
   Regions and copy languages remain independent. Existing JSON columns persist these fields without a migration.
3. **Contracts:** seven sections distinguish buyer benefits, appearance anchors, construction, experience and scene
   direction. Planning uses one call to assign distinct subjects/actions/framing/scenes/focal details/layouts before
   writing each complete prompt. Apparel selling/scene images require actual adult-model wear; detail images vary
   their focal part and shot type; white images remain single products. Common experiences, plausible style functions,
   backs and interiors may be inferred as `ai_suggestion`, preserving visible identity. Numerical claims, certifications,
   exact composition and medical effects still require support. Built-in context never claims live market research.
   v4 demotes an unsupported `user_input` attribution to `ai_suggestion`, with an explicit explanation, before normal
   validation. It never upgrades a suggestion to evidence. Raw responses remain immutable; pre-v4 snapshots still
   reject the unsupported attribution. Foreign/missing visible-image references always fail.
4. **Validation / errors:** unsupported market → 422; changing market → plan input stale with zero model calls;
   switching back to unchanged inputs restores hash equality. Default ID omits the extra hash member to preserve old
   accepted hashes. Changing platform/region never triggers model requests or translation.
5. **Cases:** good: posture demonstrates a purchase benefit, followed by a distinct lifestyle shot and a local detail;
   base: blank seven-section inputs still permit direct planning; bad: ten identical product cutouts with different text.
6. **Tests:** `test_image_set_creative.py` covers default/hash compatibility, region-language independence and source
   downgrade boundaries. Real-payload tests in analysis/planning assert frozen context reaches the SDK. Source downgrades
   must retain raw evidence and preserve strict historic behavior; mock output cannot establish creative quality.
7. **Wrong / correct:** adding context only to an Operation snapshot is insufficient: the text transport has an explicit
   payload whitelist. Send the frozen context through that whitelist. Rejecting empty-field human attribution should
   not discard usable v4 suggestions; lower its trust, while rejecting invalid image evidence.

Acceptance saves Operation/Attempt/Stage/Outbox in one short transaction. Redis only delivers;
source-specific actor/queue/protocol cannot consume another execution source. The request is outside
transactions. SDK/HTTP/queue retries are zero. Actual request accounting reserves under the shared
execution capacity lock. `IMAGE_SET_REAL_REQUEST_LIMIT` defaults to zero; it counts retained real
ModelCall rows in this database, including unknown calls and other ledger sources. This does not
retrofit accounting into unrelated legacy provider paths.

Runtime opt-in requires `IMAGE_SET_EXECUTION_ENABLED=true`, a non-disabled execution environment,
queue and Redis namespace, and all three background roles using the API's DB/storage/configuration.
`IMAGE_SET_ANALYSIS_TIMEOUT_SECONDS` defaults to 180. Real dispatch additionally requires
`PROTOTYPE_EXECUTION_ENABLED=false`, `EXECUTION_STUB_ONLY=false`, an explicit request budget and
a configured multimodal Responses text binding. Verification runs remain mock-only.

Raw response bytes, response ID, HTTP request ID and usage survive structure validation failure.
Unknown costs are `unconfirmed`/null. Received refusals and invalid structured outputs are distinct
from an externally unknown request. Auto-fill only applies to the current noncancelled operation
and its accepted draft revision. Cancel serializes with dispatch/materialization, unlocks editing
after acknowledgement, retains possible charges and archives late results without auto-fill.
Local recovery uses the original raw bytes/attempt and a finite deadline; it adds zero model calls.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Anonymous/public-only cookie | 401, no record/image access |
| Same key + changed payload, stale row version, active analysis edit | 409; preserve UI draft |
| Invalid structure/dimensions/count/source | 400/422; no implicit normalization |
| Valid original exceeds 25 MiB | Accept and process to PNG <=10 MiB; retain original bytes |
| Invalid format, animation, empty or excessive pixels | Reject; the raw-byte exemption does not bypass image validation |
| Missing/changed provider, image hash mismatch, quota exhausted before dispatch | No model call; actionable blocked status |
| 429 / 401–403 / other received rejection | Retained response, failed operation, safe Chinese explanation |
| Possible dispatch followed by timeout/5xx | Unknown, no automatic paid retry/refund |
| Cancel then late result | Historical analysis only; newer draft remains unchanged |
| Local storage fails after receipt | Bounded local recovery; same request and attempt |
| Environment mismatch during receipt resolution | 409; keep original pending key |

## 5. Good / Base / Bad Cases

- Good: save manual input, accept frozen analysis, cancel, edit, explicitly analyze again; late old response stays historical.
- Base: mock uses the same queue/ledger path and visibly labels output as unverified simulation.
- Bad: using the old `has_product_image` boolean-only brief request as evidence of multimodal analysis.
- Bad: replacing an unknown request with an automatic new call or inferring zero cost from missing usage.

## 6. Tests Required

- `tests/test_image_sets.py`: verified auth, contracts, idempotency/version conflicts, uploads/EXIF/history;
  JPEG expansion past 10 MiB and real encoded PNG input above 25 MiB must yield a bounded PNG shared
  byte-for-byte by storage, preview and analysis. Retired env/DB caps must not affect uploads;
  unrelated product uploads still return 413 at their configured byte limit.
  Actual 17 MP and exact 80 MP inputs whose PNG fits retain full dimensions; a smaller independent
  image-set pixel setting is enforced without changing other paths. Above-limit headers fail before decoding.
- `tests/test_upload_processing.py`: pure processor formats, metadata/alpha/orientation, bounded resizing
  and concurrent global-setting invariants; synchronize this upload-owned module by its published hash.
- `tests/test_image_set_analysis.py`: single dispatch, cancel races, provenance, raw/usage retention,
  no implicit SDK retry, quota, provider rotation and finite zero-model local recovery.
- `integration_tests/test_image_set_postgres.py`: real PG concurrent writers, Redis duplicate delivery,
  immutable analysis/evidence and cross-root pointer guards.
- `integration_tests/test_image_set_migration.py`: populated 0036 history, files, unknown costs/ledger
  unchanged after 0037; existing 0037 assets/files unchanged after 0038, with new metadata null.
  Never reset an unrecorded fixture to make a test pass.
- `scripts/image_set_ui_regression.mjs`: desktop interaction against isolated API/PG/Redis.

## 7. Wrong vs Correct

Wrong: HTTP route calls the provider, then overwrites current draft fields when the response arrives.

Correct: HTTP accepts immutable work and returns 202; worker stores evidence and materializes under
the root lock only when the accepted operation/revision is still current. Cancelled results remain history.

Wrong: remove only the uploader's 25 MiB label while the controller, HTTP reader, processor or proxy rejects it.
Correct: admit originals end-to-end and apply the size cap to the final normalized PNG before preview/model use.

## 8. Language-specific candidates and explicit selection

`domain/image_set_plans.py` owns active kind/number/dimension matching and snapshot-specific merge rules.
`application/image_sets/plans.py` owns immutable saves/heads; `planning.py` accepts and materializes AI plans.
Migration `20261202_0039` adds `image_set_plan_versions`, `image_set_plan_heads` and
`image_sets.active_planning_operation_id`. Parent/head composite foreign keys require the same root and
language. PostgreSQL rejects version updates/deletes, mismatched execution/artifact provenance, and
simultaneous analysis/planning pointers. Existing 0038 records remain unchanged.

- `GET /{id}/plans?language=zh|ms|id|fil` returns current head, root row version and staleness.
- `POST /{id}/plans` takes `expected_row_version`, required nullable `expected_plan_id`, and
  `edits: {language, items:[{kind,number,purpose,copy,prompt,release_fields:[]}]}`.
  Both root CAS and expected head must match. A newer root read cannot authorize overwriting an old plan.
- `GET /{id}/plans/history?language=...` is paginated; `GET /{id}/plans/{version_id}` checks ownership.
- `POST /{id}/plan-selection` takes `selected_version_id`, `expected_row_version`, and required nullable
  `expected_plan_id`. Under the root lock, require editable state, same root/language and matching current
  head, then only advance the head and root row_version. UUID receipts retain the actor and selected ID.
  Selection never calls a model, rewrites a version, changes product inputs, or refreshes old evidence.
- `POST /{id}/planning` accepts `expected_row_version` and duplicate-charge acknowledgement, returns 202.
  These writes use the existing UUID intent/receipt and digest-only resolution protocol.

Each plan stores up to 40 retained positions (four kinds × ten), while AI output must match exactly the
current 1–10 active positions, accepted dimensions and language. Reducing/disabling positions retains drafts.
Each purpose/copy/prompt field stores text, manual lock, origin, sources and unknowns. Python uses the
`copy_text` attribute with JSON alias `copy` to avoid shadowing Pydantic's inherited method.
The latest Q10 decision supersedes field protection for new work: every newly accepted plan uses
`planning_mode=candidate`, prompt version 4 with overlay layout, and produces a complete new candidate containing exactly
the active positions. Existing fields are context, not locks. Materialization appends the version and
`image_set_plan_candidate_created` event without advancing the head, including the first AI result.
The user explicitly selects a candidate or an older version. Manual saves keep provenance and empty
values, clear legacy lock flags only in the new immutable document, and never rewrite old versions.
Unchanged AI text never becomes manual merely by saving. Purpose/prompt must be nonempty in a new
AI candidate; copy may be empty (for example, a white-background view).

Keep `user_locked` and `release_fields` in the schemas for old records/clients. Frozen snapshots without
`planning_mode`, or explicitly using `preserve_manual`, retain the old merge/manual-lock/conditional
head-advance behavior; unknown modes fail closed. New saves send empty release lists. Never reinterpret
accepted work or bulk-edit history to implement a changed user decision. Raw suggestions remain separate.

Planning sources include `info_fields` and `plan_fields` references. A `user_input` source must identify
actual manual fields in the accepted input. An empty manual field may reference itself only when
the suggested value for that same position/field is also empty; it records an editing decision, not a fact.
Empty references from another position/field and nonempty claims based on empty inputs are rejected.
Legacy `preserve_manual` additionally requires its original manual lock; released empty legacy fields
cannot supply evidence. Regression coverage must include a provider echoing the empty field's manual source,
not only a mock that returns different AI text for every field. Prompt version 3 states the candidate rule;
accepted earlier snapshots and responses remain unchanged. The presence of an unrelated manual product name
does not permit relabelling an untouched AI material/performance suggestion as user evidence. Image sources
must reference accepted assets; edits still do not confirm facts. Schema language validation only checks
the language identifier; it does not prove translation accuracy or factual correctness.

Freeze `text_task=planning`, `planning_mode`, literal planning prompt/schema, positions, existing plan, parent
plan ID, product evidence/provenance, and the configured text binding's **copy_model**. Analysis continues
using **brief_model**. Missing task markers in old snapshots mean analysis; unknown markers fail closed.
Dispatch, local result materialization, cancellation, retry and lightweight status discriminate the task.
Reuse the same multimodal transport, ledger, quotas, Outbox and zero-implicit-retry rules. No route calls a model.

Manual plan saves advance root row_version but not product draft_revision. They preserve inherited AI
input hashes rather than claiming refreshed evidence. Staleness compares canonical actual inputs, including
language/evidence/provenance/active dimensions, excluding UI ratio-lock preferences and revision counters.
A language round trip with unchanged actual inputs restores the original head without permanent staleness.
Plan acceptance locks product inputs, assets and plan edits until cancellation is acknowledged. Late results
after cancellation or wait closure stay historical. Retrying an old operation after the plan head changes
conflicts; explicit replanning snapshots the current manual fields. Local recovery adds zero model calls.

Required checks: `test_image_set_plans.py` (complete candidates, legacy empty locks/release, provenance, input hashes),
`test_image_set_planning.py` (HTTP/CAS/receipts, direct planning, language heads, cancel/late, unknown,
local recovery and mocked HTTP SDK accounting), `test_image_set_plan_selection.py` (selection receipts,
ownership/language/stale input, duplicate materialization and legacy accepted snapshot compatibility),
and `integration_tests/test_image_set_planning_postgres.py` (concurrent saves/selections,
immutable/same-root-language constraints and real Redis duplicate delivery without auto-selection).
The migration fixture also compares every existing 0038 column across the 0039 upgrade.
Prompt version 4 adds initial overlay layout in that same request; prior accepted snapshots keep their original schema.
See [image-set-generation.md](image-set-generation.md) for layout validation, explicit generation and local composition.

### Strict planning schema and rejected-response evidence

1. **Scope:** layouts have local defaults, but the strict provider schema must require every output property.
2. **Signature:** `planning_response_schema() -> dict` in `infrastructure/text/image_set_planning.py`
   uses the installed SDK's `to_strict_json_schema(OverlayPlanSuggestions)`, as existing text adapters do.
3. **Contract:** `prepare_planning` freezes that schema in `input_snapshot.response_schema`; transport sends it
   unchanged with `strict=true`. Never rebuild an already accepted schema at dispatch or rewrite old snapshots.
4. **Errors:** a definite 4xx rejection except 408 remains failed with no retry. Retain the response body under
   `provider_response.body` in the private response artifact, replacing the configured API key with `[redacted]`
   and limiting it to 65,536 characters; `truncated` reports clipping. Do not surface the body in UI or logs.
   HTTP 408/5xx remain unknown under the existing dispatch rules.
5. **Cases:** a valid object requires all properties and `additionalProperties=false`, including nested layout
   definitions. Local defaults still support old/manual records. A missing required layout property can cause
   HTTP 400; a status code without the original error body does not establish its unique cause.
6. **Tests:** the planning SDK fixture must inspect the actual transmitted schema recursively and reject invalid
   strict objects. Assert equality with the accepted snapshot and one request. Analysis SDK 400/429 cases assert
   failed accounting, retained error details and key redaction. Mock success alone does not prove gateway acceptance.
7. **Wrong / correct:** sending `OverlayPlanSuggestions.model_json_schema()` directly with `strict=true` leaves
   defaulted fields optional. Normalize before acceptance with the existing SDK helper; retain the frozen result.
