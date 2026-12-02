# Independent Image-Set Analysis

## 1. Scope / Trigger

Read when changing flexible image-set drafts, evidence uploads, analysis, or execution delivery.
This is the shared-login functional trial approved in decisions Q1–Q7. It does not implement named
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

Draft fields remain `platform`, `language`, `info`, `groups`, `types`, `sizes`.
Seven info fields: `name/audience/sellingPoints/profile/craft/experience/styling`.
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

Analysis freezes original/angle order, hashes, all seven existing fields, source provenance,
literal instructions/schema, provider/model/limits, credential revision, revision number and hash.
`info_provenance` distinguishes manual input, edited suggestions, and unchanged previous analysis.
Neither user editing nor AI output confirms facts. An unchanged AI-only suggestion cannot become
`user_input`; image sources must reference this accepted input set.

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
