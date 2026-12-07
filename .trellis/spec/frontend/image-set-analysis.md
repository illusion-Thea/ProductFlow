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

The free-text editor labels are `商品信息（可选）` for `user_supplementary_input` and `AI补充`
for `product_info_text`. Keep both fields independent and retain their runtime character counts.
Move market/platform guidance into the first textarea's placeholder and inference guidance into
the second textarea's placeholder; populated fields show only their content. Keep accessible names
when omitting duplicate form labels. The AI section starts expanded and owns its expand-editor action;
the drawer and history use the same AI label. With an uploaded image, an empty optional product-info
field must not disable analysis. Busy, pending-write, conflict and missing-image guards still apply.

`ConfigurationPanel` exposes Chinese region labels for `market=ID|MY|PH`, independently of `language`.
Old DTOs or session draft backups without `market` display Indonesia; new drafts save `ID` explicitly.
Use the existing `onDraft`/save flow, never a region-change model call. Built-in region/platform direction is a default,
not live marketplace intelligence. Form guidance permits inferred common functions and display suggestions while
preserving AI provenance. The backend's analysis v4 source handling and planning v6/native v2 contracts are documented
in the linked backend specs. Verify keyboard selection, persistence after reload, Chinese labels, both themes and
1100px desktop layout. An unsupported region is a normal validation failure; retain the user's draft.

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
is explicit. Image generation/results remain labelled as later-stage/interaction examples.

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

## 8. Planning editor and version history

`useImageSetPlans` owns plan editor drafts; `useImageSet.planActions` coordinates writes with the existing
single mutation guard. Do not create an independent mutation queue that races upload/save/cancel.
Query keys: `['image-set-plan', id, language]` and `['image-set-plan-history', id, language]`.
Only status is polled while analysis **or planning** is active. Root version changes invalidate affected
detail/head/history records; histories load only on demand.

The slot workspace explicitly saves inputs and manual plan edits before requesting AI planning. A completed
request creates a full candidate without replacing the current editor, including the first request.
`PlanHistory` offers explicit selection; save pending manual edits before selecting another version.
Opening the slot sidebar, switching language, saving, selecting or inspecting history causes zero model calls. Generation
uses explicit confirmation after saving the selected plan; see [image-set-generation.md](image-set-generation.md).
Chinese UI/purpose/prompt and the four
independent copy languages remain distinct; language selection restores its own head without translating.

Explain the analysis-to-planning flow in the slot workspace: analysis fills product information; explicit AI planning uses
that information, original images and active positions to create a candidate. When a loaded, idle plan has any
empty prompt, show the missing-plan notice with planning and history-selection actions. Empty copy alone
does not mean an incomplete plan. Input changes retain the old plan and explain explicit replanning/selection;
do not populate placeholders as real content or trigger a request merely by opening the preview. Browser checks
must cover empty preview, completed but unselected candidate, explicit selection and populated prompt fields.

Local plan backups use root ID plus language. Preserve the base plan ID and base fields with unsaved edits;
never silently rebase these onto a background-fetched head. API saves send both expected_row_version and
expected_plan_id, including explicit empty release_fields lists in the hashed payload. A head conflict
retains the local editor and offers history comparison plus confirmed reload. Unknown plan saves/selections use the
shared pending receipt resolver and do not replay. Resolving a historical receipt refreshes current records
without replacing a newer local draft. Corrupt local backups block writes and require explicit reload.

Stable kind-number positions retain hidden edits across reduced counts and disabled groups in the current
manuscript. New AI candidates contain only their accepted active positions; the previous manuscript keeps
its own full history. Manual empty values remain in that version. Keep source metadata server-side;
the simplified slot UI and plan history hide provenance. New planning may update every field in its separate
candidate. Server origin/sources/unknowns remain separate from local unsaved changes. The separate product-analysis
history retains its source labels; do not relabel AI-analysis inputs as manually confirmed facts.

During accepted analysis/planning, all plan inputs lock. The configuration panel exposes cancel-before-edit and pending write resolution. Keep old results and manual edits after failure/cancellation. `PlanHistory` shows saved versions with only copy and prompt; selection only changes the current language's head.
Pass both expected root version and expected plan ID. Preserve stale evidence warnings after selecting
an old plan. Failed or unknown selection cannot discard a newer local manuscript or replay a model request.

Checks: `planDraft.test.ts`, the plan-write case in `imageSetIntent.test.ts`, and
CUA checks against isolated mock API/PG/Redis. The historical `ui-planning` script targets the retired drawer;
adapt its selectors before reusing it. Cover direct planning,
complete candidates, retained empty/old manuscripts, save-before-selection, reload, restored positions,
language isolation, cancellation, lost saves and selections,
cross-window conflict and desktop light/dark display. These do not prove actual model or translation quality.

Freeze frontend source for each browser run. A Vite hot update during an in-flight mutation can preserve
an obsolete busy snapshot across Fast Refresh; such a run is not release evidence. The planning harness
records Vite websocket updates/full reloads and rejects affected runs. Keep failed screenshots/results,
then rerun stable source; do not add application state resets to conceal a development hot-refresh artifact.
