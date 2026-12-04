# Independent image-set delivery variants

## 1. Scope / Trigger

Read before changing delivery sizing, file preparation, previews or download accounting for independent image sets.
This is not the formal garment multi-specification batch contract. Original CompositeVersion, acceptance snapshots,
feedback, current choice, generation dimensions, planning hashes and ModelCall accounting remain unchanged.

## 2. Signatures

- `GET|POST /api/image-sets/{root}/composites/{composite}/exports` inspects/prepares local files.
- `GET .../exports/{variant}/content|download` reads one immutable PNG.
- `GET .../exports/download.zip?variant_id={800-id}&variant_id={1200-id}` downloads two frozen member IDs.
- `prepare_exports(session, root, composite, sizes)` performs bounded file operations outside a transaction.
  `accept_exports(session, prepared)` locks the original composite and publishes prepared records in the receipt transaction.
- Migration `20261203_0044` adds `image_set_export_variants`; original events gain nullable `export_variant_id`/`transfer_id`.
- `record_completed_transfer(root, composite, members, actor, transfer_id)` serializes completion under the composite lock.

## 3. Contracts

POST accepts only `{spec_ids: [800]}`, `[1200]` or both, with one or two distinct integer values. No default preparation.
Use the existing shared verified session, root/composite ownership check, environment guard and idempotency receipt.
Receipt scope is `image_sets:{root}:composites:{composite}:exports`; unknown commits use the existing request resolver.

Response: `{image_set_id, composite_id, source_sha256, variants}`. Each option has `spec_id`,
`status: not_prepared|ready|unavailable|failed`, nullable `reason` and nullable `file`.
Only `ready` includes file ID, actual width/height, byte size, SHA-256, PNG filename and preview/download URLs.
Partial preparation may return one ready option and one failed option. A different unselected option never blocks a single download.

Each variant retains root/composite/source artifact/source digest, spec, actual dimensions, transform fingerprint,
storage path, output digest/byte size and creation time. Unique `(composite_id,spec_id,transform_version)` plus the
source lock reconciles concurrent preparation. PostgreSQL guards make variant/download evidence immutable and
validate source ownership, square dimensions, no upscaling and actual downloaded-file provenance.

The v1 transform uses EXIF normalization, RGB/RGBA, retained ICC, Pillow LANCZOS and PNG compression level 6.
Its fingerprint includes Pillow version. Each requested size is resized directly from original bytes.
Validate byte count/digest before decoding; enforce shared 25 MiB / 16 MP limits, one frame, actual recorded dimensions
and legal EXIF orientation. LocalStorage atomically saves `artifacts/image-set-exports/{composite}/{fingerprint}/{size}.png`.
Recreate a missing cached file only with the same bytes; corruption produces an explicit diagnostic and never overwrites evidence.

Preview and download read the same file with the same digest. Filenames contain the immutable composite ID and dimensions,
so different historical versions cannot share a filename. ZIP holds at most two bounded files (50 MiB plus ZIP metadata).
Only the complete response-body send runs its background callback; ZIP members are recorded together with their own hashes
and byte counts. Preview/interruption does not count. Partial unique indexes make the same transfer callback idempotent;
new transfers append new events. The first-download marker still belongs to the composite, with a variant-specific event.

## 4. Validation & Error Matrix

| Input/state | Result |
| --- | --- |
| Empty, duplicate, unsupported, string or boolean spec | 422, no files/model calls |
| Wrong root/composite/variant or unauthenticated request | 404/401, no file disclosure |
| Non-square source or source smaller than selected dimension | Unavailable option; original download remains separate |
| Missing source, mismatched digest/dimensions, multi-frame or oversized input | Chinese diagnostic; no model retry |
| One selected transform/storage failure | Retain successful selected files; explicit local retry |
| Interrupted ZIP transfer | No member download events |
| Same receipt with different specs | 409; original receipt remains |
| Downgrade with export or transfer evidence | Refuse destructive downgrade; retain schema/data for application rollback |

## 5. Good / Base / Bad Cases

- Good: a 2048 square produces 800 and 1200 directly, with unchanged source digest and model-call count.
- Base: selecting only 800 on a 1024 source succeeds; unavailable 1200 remains unprepared.
- Bad: use a thumbnail/CSS resize as delivery, stretch a portrait into a square, upscale 800 to 1200, or record a master-file
  digest when the transferred file was derived.

## 6. Tests Required

`test_image_set_exports.py` covers independent specs, exact pixels, receipt replay/conflicts, source/root stability,
preview/download/ZIP digest equality, partial failures, missing/corrupt cache, alpha/EXIF, ownership/auth and callback idempotence.
`test_image_set_exports_postgres.py` requires a registered mock PG environment with workers stopped and actual-request limit 0;
it completes local synthetic stages, races two preparations, checks immutable guards and original/derived download branches.
Verify populated 0043 download events/first markers survive 0044 upgrade; empty-feature downgrade may restore the old schema.
Retain migration evidence. SQLite fixtures alone do not prove these PostgreSQL triggers/locks.

## 7. Wrong vs Correct

Wrong: a local export uses generation submission/worker retry and changes the latest image operation.
Correct: a synchronous bounded local prepare runs on the sync route's worker thread, saves a delivery variant and adds zero model calls.

Wrong: one ZIP completion records two events on every callback invocation.
Correct: bind both members to the same transfer ID, validate immutable identities and deduplicate in one locked transaction.
