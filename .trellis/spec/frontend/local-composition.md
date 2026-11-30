# Prototype local composition UI

## 1. Scope / Trigger

Read for `PrototypeCompositionPanel`, `CompositionEditor`, `usePrototypeComposition` or composition DTO/API changes.
The current UI is Chinese; four copy languages remain independent business data.

## 2. Signatures

`CompositionDraftInput`, `CompositionParameters`, `CompositionDraft` and `CompositeVersion` mirror backend snake_case.
Central API methods: `getCompositionTemplates`, `createCompositionDraft`, `saveCompositionDraft`, `preflightComposition`,
`confirmComposition`. All mutations use `controlledWrite` and retained idempotency intents.

## 3. Contracts

The prototype controller owns template queries and refreshes `prototype-task`, `prototype-status`, `prototype-tasks` and
`prototype-experiments`. Lightweight status never replaces full composite/draft history; terminal changes invalidate detail.
Template catalog loading, failure and an empty catalog are explicit states with a retry action. New prototype tasks and new
local composition drafts require an available template; catalog failure never clears editor input, hides history or blocks
original-intent recovery/cancellation. Refresh retries the catalog without awaiting it in business mutation callbacks, so a
stalled catalog cannot leave a successful save pending. Saved drafts retain their frozen template inputs. Discover retained
create intents directly through the centralized API helper after reload; this read-only discovery never creates a key or
sends a request. Recovery explicitly reconciles/replays the captured original key even when templates are unavailable.
The composition controller owns mutations. The editor keeps unsaved text/parameters locally and never clears them on a failed write.
Server draft IDs bind editor instances; creating a draft must wait for that draft to load before editing its fields.

`compositionText` mirrors backend `printable_blocks` for all three CopyPayloadV2 kinds. Keep labels, titles and bodies in the
same order and preserve source metadata when changing a field. An empty local field stays editable until server validation.
Changing copy language remains a separate explicit text-generation step; composition cannot relabel confirmed language.

Select a slot/base/version explicitly. Later results do not replace a user's selected preview. Preview and download URLs both
come from the same CompositeVersion. Creating local edits does not invoke a model or imply adoption. Preserve old version downloads
while a new version is pending/failed. Cancelled roots retain previews but disable editing/recovery.
`compositionBlocked` follows the selected base's completed source and `previous_attempt_id` ancestry. It exempts only closed
unknown ancestors, never the unresolved source or newer/separate unknowns. Keep this rule aligned with backend admission; a UI
guard is not authority. Draft editing uses the draft's own base when another base is selected in the preview.

Saved-draft selection is explicit. On response loss/recovery, keep the active draft ID and unsaved inputs while resolving the
original key. The recovery callback must not switch to a new server draft and unmount the current editor. A committed older
write does not mean the user's later text was saved; require an explicit subsequent save.

## 4. Validation & Error Matrix

| State | UI behavior |
| --- | --- |
| Unsaved edits | Keep inputs; disable preflight/confirm until saved |
| Invalid preflight | Show localized diagnostic, field/codepoint; retain all inputs |
| Valid preflight | Explicit language/text confirmation enables local composition |
| Stale versions / 503 | Keep edits; refresh or recover the original submission |
| Local deadline expired | Show existing operation resume/end controls with finite deadline |
| No base/composite | Explicit empty state, disabled edit or download respectively |

## 5. Good / Base / Bad Cases

Good: select an old version, edit a new draft, and keep the old file available until the user selects the new result.
Base: change font size/color/padding without any text/image model request.
Bad: flatten structured copy into a summary, translate on locale change, or optimistically show an unpersisted image as the download.

## 6. Tests Required

`compositionText.test.ts` checks full field mapping and metadata-preserving edits. Controlled-write tests retain cookie, key and
same-intent recovery behavior. `scripts/m102_ui_regression.mjs` verifies actual saved drafts, overflow/missing glyphs, zero-call edits,
same-byte browser downloads, desktop light and resized desktop dark layouts. New tasks remain visibly expanded after the URL changes.
Invoke it through `verify_m101.py m102-ui`: outer-runner delivery control holds a real local operation pending for at least
three status polls. Assert that full history is not repeatedly fetched, old versions/preview remain visible throughout, and
completion refreshes the version list without manual refresh or replacing the selected preview. Do not substitute a single
already-completed status response or backend-only query-count evidence for sustained frontend polling.

## 7. Wrong vs Correct

Wrong: map section items to only `item.text`, omitting `item.label` from the confirmation preview.
Correct: share `compositionText` with `previewCopyText` and assert parity with the renderer's printable field order.

Wrong: a fresh poll resets the active textarea or selects the newest composite automatically.
Correct: key the editor by draft ID and keep explicit preview selection in local UI state.
