# Mask editing (M1-03, verification only)

## 1. Scope / Trigger

Read before changing `application/mask_edit.py`, `infrastructure/image/masks.py`, mask routes, migration 0036,
or the mask branch of controlled image execution. Real adapters and M2 acceptance remain disabled.

## 2. Signatures

- `prepare_inputs(content, selection, mask_png=None, limit=MAX_IMAGE_BYTES)` returns normalized base PNG, Alpha PNG and transform report.
- `POST /api/prototype-tasks/{task}/items/{item}/masks`: expected task version, source base/composite, prompt,
  preview width/height and exactly one rectangle or source-oriented RGBA PNG in base64. Uses `mask:{item}:prepare` idempotency scope.
- `POST .../masks/{mask}/confirm`: expected task version and input SHA-256; scope `mask:{mask}:confirm`.
- Register `mask` with `prepare|confirm` in the execution-request lookup allowlist and resolution schema too.
  Verify both post-commit response loss and digest-only closure; write-route idempotency alone does not prove recovery.
- `GET .../bases/{base}/mask-preview` returns normalized text-free bytes. `GET .../masks/{mask}/base|alpha` verifies saved hashes.
- `MaskAsset` is registered on the existing Base. Migration 0036 adds immutable source ownership and a constrained
  cross-base exception to the composite parent guard. Downgrade is refused.

## 3. Contracts

The selected composite identifies the exact base, confirmed text and layout versions. Admission anchors to the composite's
completed source operation and its retry ancestry, retaining M1-02's blocking rules for unresolved/newer unknown attempts.
Preparation performs font/file work outside accepting transactions, then rechecks version/ownership under the task lock.
Confirmation creates one `image/revision` operation and keeps original first-attempt pointers. Same key replays before preflight.

Apply EXIF 1–8 before mapping contain/letterbox preview coordinates to actual pixels. For uploaded masks, pixels must match
the source raster and undergo the source orientation exactly once. Canonical output is RGBA PNG, Alpha 0 edits and 255 protects.
Reject soft Alpha, empty/full selections, animated input, invalid orientation, out-of-image rectangles and oversized input.
Product byte/pixel limits are shared with composition. Only the explicit mock capability is enabled; unknown/real providers fail.

`resolved_input` excludes `composition`, `copy_payload` and content language for mask requests. The normalized base is first;
product evidence remains separate. Accepted local composition retains the original text/layout IDs, parent composite and mask ID.
The stub transport records independent base/mask hashes and input order. It uses the ordinary single-use permit and shared quota.

Output is a separate base artifact. Composition checks PNG/orientation/actual dimensions without resizing a mismatched response,
and records changed RGBA pixel counts inside/outside the mask. This report requires human review and proves no real-model fidelity.
Unchanged local retries consume the same immutable render bundle/Attempt; ended recovery creates a local-only repair.
Cancelled responses are stored as late, never start composition, and cannot leave a still-running operation after storage ends.
Unknown outcomes/costs/quota remain historical. Old bases, masks and composites remain protected by immutable references.

## 4. Validation & Error Matrix

| Condition | Result |
| --- | --- |
| Invalid request shape/ambiguous selection/configured prompt length | 422, no model request |
| Invalid PNG/Alpha/selection/orientation/size | 400, retain input |
| Cross owner, wrong asset kind, stale version/hash, active source or duplicate confirmation | 409/404 |
| Missing/changed immutable input | 409 before acceptance; consumed dispatch remains conservative unknown if detected later |
| Response dimensions/format invalid | Local decision; original receipt retained, no paid fallback |
| Lost acceptance response | Recover/replay the original key; never silently submit later input |
| Cancellation before send / after send | No send / late history only; original quota retained |

## 5. Good / Base / Bad Cases

Good: edit the base of a revised-text composite and reuse its exact text and layout IDs.
Base: one rectangular change leaves the other nine slots and all old file hashes unchanged.
Bad: send a flattened composite, crop letterboxing without a recorded transform, reset quota or regenerate on local failure.

## 6. Tests Required

`test_mask_inputs.py` covers all EXIF orientations, letterboxing, PNG/Alpha validation and RGBA outside-mask differences.
`integration_tests/test_mask_edit.py` covers source/version preservation, idempotency, two-connection confirmation,
two Redis workers, early slot edits, request 12/13, unknown acknowledgement, cancellation and local resume/repair.
`test_mask_migration.py` snapshots every pre-existing table and layered output bytes across 0035→0036 in a registered database.
Keep M1-02's migration fixture explicitly pinned to 0035; the M1-03 fixture owns the next step. Never reuse/reset either fixture.
Full-chain migration fixtures resolve the current Alembic head rather than hardcoding the previous slice's version.
Composite histories order by version number, creation time and ID; version numbers alone tie across slots.
Keep strict history-content equality and old file-hash assertions when adding versions.

## 7. Wrong vs Correct

Wrong: use `output_spec` as native image dimensions or send accepted composition text in the provider request.
Correct: decode/normalize source bytes, persist the actual transform and project a text-free model request separately.
