# Image-Set Analysis UI

## 1. Scope / Trigger

Read when changing `/product-images`, its controller, or image-set API/DTOs. Keep the existing
desktop Ant Design layout. [Backend contract](../backend/image-set-analysis.md) owns business rules.

## 2. Signatures

`useImageSet` owns draft editing and server mutations; `api.ts` owns all HTTP calls.
Query keys: `['image-set', id]`, `['image-set-status', id]`, `['image-sets']`,
`['image-set-analyses', id]`, `['verified-session']`, `['runtime-config']`.
URL `?set=<UUID>` selects a saved root. `ImageSetAccess` verifies the explicit shared-key session.

## 3. Contracts

Server records stay in TanStack Query; editor drafts/panels stay local. Keep a per-root unsaved
draft backup in sessionStorage. Analysis explicitly saves first, then accepts async work. All
inputs, including already-open expanded/size editors, lock while accepted analysis is active.
Editing resumes after a successful cancel acknowledgement. Never submit again on timeout.

Use `imageSetIntent.ts` to persist key/route/environment/payload hash **before** POST/PATCH/DELETE.
Keep uncertain/malformed responses pending across reloads. Resolve explicitly; never replay the
mutation. Resolution must retain newer local edits and never clear a different pending key.
Corrupt pending storage blocks writes without crashing the page.

Poll only status while an operation is active. Invalidate detail/history on a newer root version;
do not poll full histories. A dirty stale editor stays visible with 409/conflict guidance.
Reloading server input requires explicit discard confirmation. Source/unknown details are lazy;
show authorized evidence thumbnails rather than database identifiers as user-facing labels.

React Router URL updates can lag an accepted create response. Track route transitions separately
from editor identity and use the accepted cached record for subsequent writes. Do not reset a
just-created editor while its URL is committing, or a rapid upload can create a second root.

Runtime limits drive upload count, displayed original-pixel ceiling, seven-field length and dimensions. Keep failed
uploads for explicit retry. Metadata changes, save and upload add zero model calls. Mock status
is explicit. Phase-one planning/results remain labelled as later-stage/interaction examples.

Upload selected files serially with one file/request and the latest accepted row_version. Continue
after definite per-file validation errors, retaining successes and per-file errors. Auth, version
or uncertain submission errors pause the queue. Resolving an accepted upload removes only its
uncertain file from the retained selection; earlier failures and unstarted files still require an
explicit retry. Never replay an entire selection after one upload response is lost.
Disable upload/removal during analysis, unresolved writes and draft conflicts, with a visible reason.
Indexed retry/discard preserves other retained files and their errors. Clear current assets sequentially,
advancing row_version after each receipt; stop on the first unresolved/error response. Resolving a
delete never automatically continues clearing. A historic receipt must not replace a newer cached
record; refresh the current detail/status after resolving.

`ProductImageUploadPanel` is presentational: pass original `File` objects to the controller;
never transfer API or object-URL ownership into it. Key it by `state.id ?? 'draft'` so switching
roots drops unconfirmed large-file selections. Files over 10 MiB require its explicit quality
confirmation before `onFiles`; cancellation performs no write. The processing dialog follows
the request state until the real receipt arrives. The backend owns the final PNG size cap.
Do not impose an original-file byte cap in the selection helper, component props or controller;
supported nonempty files above 25 MiB follow the same confirmation flow. Show the image count and
final 10 MiB cap. The retired `image_set_upload_max_bytes` runtime field is no longer consumed.
Display `image_set_upload_max_pixels` (80 MP by default) through the optional `maxPixels` component prop.
Do not decode a full-size `createImageBitmap` solely for upload validation or apply the legacy
`upload_max_pixels` field to this workflow. The backend owns static-format, decode and pixel validation;
definite server-side failures remain individually retryable and do not discard valid files.
High-resolution originals keep all pixels if their normalized PNG fits the final byte cap.
Expose per-file retry/discard indices, unknown-only resolution, and serialized `onClear`/`clearing`.
Derive processing from an active upload, not a shared mutation's pending state. A retained failed
file does not turn a concurrent save/clear into an upload; unknown upload status requires that
file's own uncertain receipt. Keep general save/delete uncertainty in the shared write resolver.
Keep first-current-asset order as the primary thumbnail after remove/reload. Source dialogs remain
labelled previews until their import APIs are implemented.
Localize preview controls through the public `actionsRender` API; internal image-preview icons
can override top-level icon props. If the current image is removed or its enter animation is
interrupted, restore focus to an available thumbnail or the visible local-upload entry. Avoid
document-wide DOM rewrites for labels or focus handling.

## 4. Validation & Error Matrix

| Event | UI behavior |
| --- | --- |
| Public session without verified key | Shared-login form, no record data |
| Accepted analysis | Locked fields and cancel action |
| Success | Automatic seven-field refresh, sources/history available |
| Invalid response / provider refusal | Chinese error, original draft retained |
| 409 | Retain local editor; offer explicit server reload |
| Lost write response | Persist pending key; explicit resolve; no second POST |
| Cancelled old response arrives | History only, current editor unchanged |
| 1100px desktop conflict notice | Action below message; avoid squeezing Chinese text into a narrow column |

## 5. Good / Base / Bad Cases

- Good: immediately upload after first save and keep the same root ID.
- Base: refresh/reload a saved set and restore its input images and seven fields.
- Bad: a refetch overwrites a dirty editor or successful status implies formal production adoption.

## 6. Tests Required

`imageSetIntent.test.ts` covers uncertain writes, one POST, malformed receipts and hashing races.
`scripts/verify_image_sets.py ui` drives real desktop React/API/PG/Redis with mock model transport:
save/upload/reload, queued cancellation, edit/reanalysis/autofill, stale versions, lost response
resolution, per-file failures, partial clear with unknown receipts, compression confirmation,
root-key selection reset, stopped detail polling, light/dark themes and 1100px resizing. Inspect captured images.
Wait for enabled upload controls after save and for restored trigger focus after preview closure;
Ant Design may retain hidden preview DOM, so element existence alone does not prove an open dialog.
Run lint, `test:run` and build after frontend changes. Browser tests use real input events.

## 7. Wrong vs Correct

Wrong: setting the URL and replacing local editor state, then resetting any editor whose ID differs
from the still-old URL during React Router's transition.

Correct: detect actual route changes with a separate previous-route reference; preserve the accepted
record until navigation commits and base the next write on that record's current row version.
