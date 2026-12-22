# Reference-guided image-set sidebar (S2–S10)

## Scope

The API/types, four-step sidebar, scoped pending intents, first-image generation, explicit revisions and exact-version
checks are implemented. Existing desktop page layout and slots are unchanged. Pure helper or mock tests do not establish
real-model acceptance. The sections below retain the stage in which each contract was introduced.

## Contracts and entry points

`lib/imageSetWorkflowTypes.ts` mirrors backend context/reference/draft/capability DTOs. All requests live in `lib/api.ts`:
context create/list/get, reference upload/get, slot draft get/save and capability reads. Reuse `imageSetWrite` and the
existing request-resolution API. Cookies and environment/UUID headers remain mandatory; multipart has no manual
Content-Type so the browser supplies the boundary. Cancelled file selection makes no request.

`lib/imageSetWorkflowContracts.ts` validates unknown results before use. Contexts require unique product evidence/slots,
saved versions, supported language/specifications and valid hashes. References expose the exact same-origin scoped
content URL; drafts require matching root/context/item, positive row version, valid IDs/hashes and consistent confirmation.
Do not render or clear pending state from a wrong environment/resource response.

`ImageSetIntent.expected` persists only response-correlation metadata: draft identity/minimum row version, context source
root version or uploaded original SHA-256. Original file identity includes sanitized basename, canonical MIME, raw size
and SHA-256. Do not persist uploaded bytes. Existing intents without `expected` retain their legacy read/resolve behavior.
Malformed persisted metadata fails closed without erasing the key.
Context POST receipt correlation uses `accepted_root_version` when present, otherwise the original snapshot root version
for legacy receipts. A reused context must not rewrite its historical snapshot to match a newer request.

## Recovery and errors

An upload receipt and draft binding are separate writes. Keep the returned reference after a binding conflict and reuse
it for the explicit next save; do not upload again. Network failures, 5xx and malformed responses preserve the original
pending intent. `resolveImageSetWrite` only clears it for closed or validated committed outcomes. 4xx is definite, clears
that request key and leaves caller-owned draft data intact. Error details continue through `ApiError`/normalization.

S4 extends the original shared pending intent with per-environment/root/context/item/action entries for this workflow;
legacy callers retain their shared entry. Preserve scoped upload recovery and independent submissions described below.

## Verification

`imageSetWorkflow.test.ts` covers scope/shape/environment/identity guards, canonical upload intent, FormData headers,
lost-response resolution, cancellation and CAS draft preservation. The legacy intent suite protects old pending entries.
Run lint, all Vitest tests and the TypeScript/production build. Backend app-role PostgreSQL checks separately prove real
persistence/concurrency. Page interactions, desktop themes/resizing and new sidebar acceptance are required at UI stages.

## S3 execution contracts

`imageSetWorkflowExecutionTypes/Contracts` and `api.ts` support explicit scoped text submissions, operation actions and
bounded workflow polling. Validate task-specific source IDs, accepted draft/revision versions, operation ID and retry
parent before clearing a pending write. A committed but mismatched receipt remains pending; recovering a response does
not submit again. `getImageSetWorkflowStatus` validates context and unique slots (at most ten); no full-history polling.
These are API contracts only until S4 mounts the sidebar. The existing single pending record remains compatible.

## S4 sidebar and intent collection

The feature-gated workflow mounts the existing ImageWorkbench geometry. `workflow/` owns steps and local input;
TanStack Query owns server drafts/status. Expansion is separate from persisted completion. Upload remains a native
file input; an empty selection makes no write. S5 owns candidate selection/confirmation; S6/S7 own image buttons.

Pending v2 is a collection by environment/root/context/item/mutex group, validated against the request route. Legacy
single records stay untouched until exact receipt resolution. Shared/first-round unknowns block dependent work;
independent slots remain usable. Resolve only the original key. Uploaded metadata survives a failed draft bind.

Session draft backups include environment/root/context/item/draft identity and original CAS version. New server data
never overwrites dirty local text. Explicit conflict choices use server data or save local content against the refreshed
version. Only scoped text status is polled; existing generation polling remains the image owner. Browser checks must
exercise real isolated APIs/PG/Redis with explicit mock providers, not only pure helper tests.

## S5 selection, history and confirmation

`PlanHistory` displays immutable summary/history with explicit candidate selection and pagination. Do not poll full
history, auto-fill dirty text, or allow an inapplicable candidate to overwrite a draft. The saved selected version and
confirmation remain server-owned. Copy may be empty. Dirty edits must be saved before confirming; the dialog shows
exact saved text and server-supplied conflict warnings. Request metadata validates the exact confirmed version on recovery.
The S5 sidebar still has no image-submit action; Generate/Review placeholders must not imply S6/S7 completion.

Browser automation must wait for enabled textareas and loaded step content; setting DOM values on disabled inputs can
produce a false failure. Ant Design confirmation dialogs expose role=dialog and may insert Chinese button spacing.
Use the accessible dialog scope. Keep desktop light/dark, long text, fixed footer and Drawer/Escape/focus evidence.

## S1–S5 blocker repair

Use computed slot `preparation_admission` for new analysis, not only the latest operation state. A closed unknown with
changed inputs uses the current draft and the existing possible-charge confirmation; retain the original request key
when a receipt is lost. Earlier unknowns still require acknowledgement after a later request succeeds.

Context selection uses the existing paginated context API and the same workspace/history panel. Pin the explicitly viewed
context in UI/session state across refreshes; resolve its ID even when it is outside the loaded page. Late results and new
contexts never automatically replace that choice. Feature disablement keeps history access, receipt resolution and allowed
operation actions (cancel/close-wait/zero-model recovery), while disabling new content/model submissions.

After reference replacement, derive the need for an explicit manual save from the existing reference/text/selection fields.
Do not add a persisted dirty/needs-confirmation flag. Repeated saves preserve selection and confirmation.

Plan/history viewing remains available after removing a target reference, including after refresh, on old read-only
contexts and with the feature disabled. Opening that step does not advance completion or enable edits/selection/confirmation
without the existing prerequisites. Reuse `PlanHistory`; viewing adds no versions, writes or model requests.

The source stage and slot thumbnails use the selected context's frozen first product asset through the existing scoped
asset preview endpoint. Current root images are used only before any context exists. While a selected context loads or its
original is unavailable, do not substitute current images. Verify actual loaded image sources after replacement, context
switching and refresh; a visible history label alone does not prove the historical content is accessible.

## Workflow workspace boundaries

`ProductImageSetPage` adapts root state into explicit shared-input display data and preparation operations for
`ReferenceWorkflowWorkspace`; do not pass the complete `useImageSet` return value. Keep root save/error/mutex handling
in its existing owner and context selection/status/history coordination inside the workspace. Preparation still saves
shared inputs before creating a context with the returned root version.

`useWorkflowContexts` owns pagination and exposes rows, load status and list actions. Reuse its existing TanStack Query
key/cache; consumers do not flatten query pages or keep a second history list. Scoped image preview URLs belong to
`lib/api.ts`. `workflow/historyAccess.test.ts` protects reference-free history navigation, frozen stage/thumbnail sources,
feature-disabled reading and loading/error fallback behavior; browser checks verify actual interactions and zero writes.

## S6 reference generation and results

`useReferenceRound` reads the selected context's latest round and reuses existing generation detail/status keys. The root
active-generation poll remains the owner for active image progress. Full detail/history refreshes only for artifact changes,
explicit writes or focus; do not add a second active poll. Legacy planning receives its existing detail query when selected.

`useSlotGeneration` separates image submission from preparation. First-round unknown receipts use shared scope; later image
submissions use context/item/image scope, allowing other slots to continue. Validate accepted draft/prompt/hash/operation and
generation position before clearing an intent. Resolve the original key without a second submission. Product evidence
selection is local UI state; the primary original cannot be deselected. Preflight shows the actual full compiled prompt,
image bytes/count, dimensions and model before explicit confirmation. A cancelled dialog does not accept an operation.

First-image risk comes from the preflight's required boolean `has_uncertain_request`, even when the selected context has
no round. Show the existing duplicate-charge warning and send the existing acknowledgement only after dialog confirmation.
An existing position operation makes the generation step navigable after draft confirmation is cleared, including old
read-only contexts and feature disablement. Keep draft progress and new-submit guards unchanged; reuse GenerateStep's
existing cancel/close-wait/local-recovery actions without changing frozen execution inputs or adding persistent state.

`ReferenceResultStage` displays native versions with actual dimensions and independent downloads in the existing ImageStage.
Explicit history selection stays selected when other results arrive. Generated output never implicitly adopts, changes slots,
or fills an edited prompt. Reference fallback uses the frozen context original. Feature-disabled/old-context reading still
permits existing cancellation, unknown closure and zero-model recovery; new submit/retry remains guarded.

The registered browser runner covers cancelled preflight, independent slot inputs, a shared round, lost image receipt recovery,
native download hash and refresh. It checks exactly two mock image calls for two accepted slots and zero real-call growth,
alongside existing desktop layout/theme/history tests. S7 revision and S8 review scenarios are verified separately below.
Automation must also wait for modal destruction and Ant Design button loading to finish. A visible resolving button can
still be loading while the original write is in flight; wait for the pending intent to disappear before the next action.

## S7 history viewing and revision interaction

`useReferenceResults` owns per-context/slot paginated composite history and a session-persisted explicit viewed ID. Queries
filter context on the server and fetch an explicitly viewed older ID directly when needed. Merge newer feedback revisions
from generation detail; stale history pages must not downgrade a confirmed feedback state. Feedback writes immediately
project the validated response into composite/history caches before refreshing other result and generation queries.

`ReviewStep` uses a narrow `useReferenceRevision` controller, never the whole legacy `useImageSet` hook. Its draft pointer
and unsaved backup include environment/context/item and revision ID; the saved source composite is independent of viewed ID
and current selection. Restore unsaved text/images across switch/reload, retain input on CAS conflict, and require explicit
choice before using a candidate. Candidate completion never overwrites typing. History supports change/preserve summaries,
exact copy, prompt and conflicts. Actual generation preflight displays the compiled prompt, count/bytes/model/dimensions.

Opening an existing revision base updates only its pointer and server cache. It must not overwrite local input or its
backup: keep the current dirty input, or use `restoreRevisionInput` for another draft. Preserve the backup's baseVersion
so server changes still trigger the existing conflict/CAS flow. Keep explicit save, candidate selection and choosing the
server version on the separate input-adoption path, which updates the backup and clears dirty. Test actual repeated base
selection and V1/V2 switching through the Hook/UI, including refresh and conflicting server versions; helper-only tests
cannot detect an opening path that bypasses restoration. These actions retain the existing feature-switch restrictions.

Derive the receipt handler from route and scope independently of write conflicts. Resolve each retained key once
in its original panel when mounted, otherwise offer page-level recovery for the same key. If the receipt is
unreadable, preserve it and show recovery guidance while writes stay blocked. Preserve recovered uploads until
explicitly used. Only revision PATCH can return the unchanged version. On recovery, mark a matching draft clean
only if the receipt covers the local base and no newer server version is cached. Preserve differing edits and
their original conflict baseline. Confirmed retries carry the scoped acknowledgement even when an older call caused the risk.

Revision writes use preparation scope; image confirmation uses image scope. Confirmed receipts match exact revision version,
preflight hash and nested context/item, while candidate selection also matches the selected prompt ID. Resolve original UUIDs
without repeating model dispatch. Feedback and setting current remain independent existing server actions, and downloads
remain available for historical versions. Viewing another version never silently starts a draft or changes its source.

The browser revision scenario verifies draft restoration, explicit text-candidate selection, cancelled preflight, lost image
receipt recovery, V2 adoption/current then V1-based V3, unchanged current selection and historical downloads. Together with
the prior first-image scenario it expects four mock image requests, zero real-call growth, and unchanged ten-slot geometry.

## S8 per-version inspection

`useResultReviews` reads lightweight status and paginated reports by environment/root/context/item/composite. Validate report
scope and selected image hash before displaying it; refresh history when the artifact revision changes, not on every poll.
`ResultReviewPanel` only submits on an explicit check/recheck. It separates program file facts from model observations,
retains immutable history and exposes existing scoped receipt/retry/recovery actions. Missing capability and failed checks
do not disable image downloads, feedback or revision editing. Old reports have no deterministic file-check claim.

Keep the explicitly selected report in component memory when it leaves the loaded pages. Prefer a refreshed row
with the same ID. Deduplicate overlapping pages by report ID for display only, keeping the first occurrence and
the original page offsets. Unselected views follow the latest report.

Selected issue/unverifiable observations append to local natural-language feedback only when the chosen revision source
matches the viewed image. Preserve typed text; no implicit source switch, save, rewrite or image submission. Feedback and
review siblings require distinct React keys (`feedback:<id>` and `review:<id>`), otherwise switching images can retain old
buttons. Browser checks must verify exact source actions across V1/V2, lost receipts, rechecks, local issue append and themes.
Scope original-image checkbox selectors separately from review checkboxes in the existing restoration regression.

## S10 help and feature-off compatibility

`HelpPage` exposes `/help?page=image-set-workflow` with original/target roles, four steps, version semantics, explicit
review and native-edit billing boundaries, and receipt/unknown recovery. Keep all labels Chinese and preserve existing
help navigation/search. Native text edits require an explicitly confirmed image request; old overlay text edits keep
local composition. Merely viewing help or switching routes must never submit model work.

Feature-off readers retain contexts, drafts, history, downloads and accepted-work management. Capability reads control
new UI admission; the server remains authoritative. Deployment/rollback sequence is in `docs/image-sets/REFERENCE_WORKFLOW.md`.
