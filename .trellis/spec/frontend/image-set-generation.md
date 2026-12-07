# Image-set results and overlay editing

## 1. Scope / Trigger

Read before changing image-set confirmation, round/result history, overlay drafts, preview/download or recovery UI.
Use [image-set-analysis.md](image-set-analysis.md) for shared writes, uploads, analysis and plan selection.
The current scope is Chinese desktop UI, mouse/keyboard operation, resizable windows and light/dark themes.

New native plans (user decision2026-12-03) display shared style and exact copy without pixel-layout controls. Native results have null layout/base references and use “修改图文”; explicitly state that text edits require a new image request. Historical `local_overlay` results retain local text editing. Receipt validators must distinguish these modes and reject fictitious native layers.

## 2. Signatures

- `useImageSetGeneration(state)` owns round queries/actions. `useImageSetPlans.forGeneration(callback)` saves product
  inputs and pending plan edits before calling explicit generation confirmation with the current plan ID.
- `GenerationPanel`, `GenerationCard` and `GenerationHistory` display server results and explicit preview selection.
- `useImageSetComposition(state, initialDraft, onAccepted)` owns draft backups, CAS, preflight and preview Blob cleanup.
- `CompositionDrawer`, `OverlayLayoutFields` and `OverlayPreview` edit text and absolute canvas coordinates.
- All HTTP calls remain in `lib/api.ts`; DTOs live in `imageSetGenerationTypes.ts` and are re-exported from `types.ts`.
  `imageSetGenerationContracts.ts` validates generation/composition receipts and owner/round/draft identities.
- `useImageSetRevision` / `RevisionDrawer` own persistent changed-prompt drafts, historical primary/supplemental inputs,
  CAS, preflight and explicit one-request confirmation. `ResultFeedbackActions` and `ResultAuditDrawer` manage feedback
  and per-round current choices separately from local preview selection.

## 3. Contracts

Round list key: `['image-set-generations', id]`; details: `['image-set-generation', id, roundId]`;
status: `['image-set-generation-status', id, roundId]`; versions: `['image-set-composites', id, itemId]`;
local composition: `['image-set-composition', id, draftId]`. Poll status only while relevant work remains and refresh detail
when an artifact, feedback/choice version or execution conclusion changes. Track `['image-set-active-generation', id]`
through the lightweight `/generations/active` query, even when the active round is older than the most recently created
round or outside the loaded history page. Refresh round summaries on active identity changes. Histories remain paginated
and fetched on demand. Lightweight status includes latest/current feedback revisions, so another tab's adoption change
is visible while unrelated positions are still active without polling full histories.

The bottom slot filmstrip immediately follows the selected kind/count configuration. `PlanSlotWorkspace` and `SlotEditor`
show only product copy and image prompt; no purpose, layout, provenance or unknown-source sections appear here.
AI planning still creates a separate candidate; `PlanHistory` requires explicit selection and preserves older versions.
The primary button confirms the selected position only, saving the current root/manuscript first. Empty copy is valid;
a nonempty prompt is required. Layoutless manual plans receive the deterministic initial overlay layout.

`ImageWorkbench` changes only the right workspace: one selected image stage, a bottom horizontal filmstrip and an inspector.
Keep global navigation, configuration and breadcrumbs outside this layout. Below 840px of workspace width, place the
inspector in a local absolute Drawer (`getContainer={false}`); do not cover the global navigation/configuration or add
another permanent vertical slot column. Keep save/confirm and previous/next controls reachable with long prompts.
Slot selection scrolls the filmstrip only, not the whole page. Preserve keyboard focus and retained drafts on resizing.
The plan stage labels the current original as a reference. Pending frozen-round positions without an exposed original URL
use an honest pending state; never substitute next-draft assets and label them as accepted inputs.

`GenerationPanel` resolves the explicitly selected composite once and supplies it to both `GenerationCard` and
`GenerationSlotEditor`, so image, copy, prompt and language describe the same version. Keep direct download/local-copy
actions and group feedback, current selection, revision and request details in secondary menus. A round-history jump
selects its exact position as well as its owner round. The selected old version stays visible after later results arrive.
Preview actions use Chinese labels through `actionsRender`, including zoom/rotation/flip/close. Closing with Escape
returns focus to the visible preview trigger. Theme colors come from existing Ant Design tokens.

The first acceptance creates a per_slot round containing all positions, with an operation only on the selected one.
`GenerationSlotEditor` edits pending positions through their own row_version. Its session backup key includes root,
round and position; preserve edits on switching, reload, conflicts and unknown writes. Reconcile a lost save when
server content exactly matches the retained draft. A differing server version requires explicit reload; saving and
confirmation stay disabled while conflicted. Accepted/cancelled positions are read-only in this editor.
Status includes nullable operation and position row_version; a changed version refreshes full details without
merging a new version number onto old text. Receipt routes `image_sets:{root}:slots:{round}:{position}:save|confirm`
validate the exact owner and target; a confirmation receipt must contain an accepted operation.

Do not apply the analysis/planning edit lock to image generation: the next draft remains editable and visibly
separate from the round's frozen original images, language, dimensions and provider. Pending positions keep a round
active; a new whole round waits for every position to finish or explicit round cancellation. Ordinary concurrent
model requests in other slots do not cause a duplicate-charge warning; use the round's has_uncertain_request flag.

Saved server results and interaction examples remain distinguishable. Mark mock output explicitly. Failed/unknown positions
do not hide successful downloads. Explicit retry can incur another request; local resume/end does not call models.
`provider_response_processing_failed` is a backend outcome reason, not an operation state. Its DTO has `state=failed`
and a Chinese `error` explaining that a response arrived but image processing failed and may already have been charged.
Preserve this text, request ID and unconfirmed cost through status merges and display the error verbatim in the result card.
Offer explicit retry with the existing possible-additional-charge confirmation; no close-wait action applies to failed.
Only unknown with an open wait offers close-wait; unknown becomes retryable after wait closure and duplicate-charge
acknowledgement. Cancelled rounds hide recovery actions, and pending writes disable them.
Unknown writes use the existing retained key/digest resolver and single mutation guard, never a second submission.
Generation and composition receipts must match their root/round/draft before clearing uncertainty. A composition receipt's
`draft` is not an image-set root draft; check the response contract before updating root state.

Keep explicit old preview selection after later results. "View latest" and history selection only change display;
they do not adopt production output. Cross-round history remains visible, with edits attached to the selected round.
Original downloads use the immutable server composite URL. Delivery-size downloads use the corresponding immutable
server export URL; see [delivery variants](./image-set-exports.md). Preview and download share the same stored file.

Default preview uses the explicit current composite, or latest when none is selected. A manually viewed historical version
remains displayed across new results. Adoption, current choice and preview are separate actions. Only an adopted version
from this round/position can become current; clearing/revoking never chooses a replacement. Cross-round history shows its
ownership and offers an explicit jump to the owning round. Feedback/choice history uses Chinese actor/version labels.

Revision backups and server pointers include root/composite/draft identity; page keys isolate different roots. Show the
selected composite, text-free base, historical primary and supplemental originals. The primary checkbox stays selected;
over-capacity selection blocks confirmation without dropping inputs. Restored dirty edits survive CAS failures and query
refetches. Source fields are read-only, with actionable preflight diagnostics. Saving/previewing does not call a model.
Cancelled-source continuation clearly creates one new single-image round after other active work ends.

Revision write receipts must bind owner, source, draft, accepted operation and target round; feedback/choice receipts must
bind the same root/position and cannot retain a revoked current composite. Resolve uncertainty before another write.
An accepted revision receipt updates its draft-specific Query and round progress, never the next-draft root editor.

Local composition backups are keyed by draft ID and include `baseVersion`, copy and layout. Preserve invalid/dirty inputs
after CAS conflicts or background refetches, then offer explicit server reload. A corrupted backup blocks writes.
Saving runs preflight; confirmation requires current language/hash/version and a nonstale server-rendered preview.
Each temporary preview owns its AbortController and ObjectURL; replace/revoke on change/unmount and ignore aborted results.
Text can be empty. Missing glyphs, invalid fonts or overflow keep the draft and block confirmation without silent resizing.

The overlay button's coordinates refer to the full target canvas. Convert pointer deltas using displayed canvas width;
clamp the text box to the canvas. Arrow keys move one pixel, Shift+arrow ten; number inputs allow precise editing.
The dashed box moves immediately while the saved image remains a truthful snapshot; show the stale-preview notice until
the user requests server preview. Never approximate fonts with a browser canvas and present that as the final download.

## 4. Validation & Error Matrix

| Condition | UI behavior |
| --- | --- |
| Active analysis/planning | Cancel before editing; preserve existing plan semantics |
| Active image round | Allow next-draft edits; disable another whole round |
| Stale accepted-plan evidence | Explain that replanning/selection is required; keep current input |
| Unknown submission | Offer receipt resolution, keep drafts and disable dependent writes |
| Pending-slot CAS mismatch | Retain text and disable save/confirm until explicit reload |
| Composition CAS mismatch | Preserve local copy/layout; explicit reload action |
| Overflow/glyph/font failure | Show diagnostics, disable confirm, retain entered text |
| New local version arrives | Keep old preview until explicit selection |
| Empty copy | Wordless composite, with later local text addition available |

## 5. Good / Base / Bad Cases

Good: add text to a wordless image, move/resize it, inspect server preview and save a new local version.
Base: download a successful position while another position needs attention.
Bad: clear pending uncertainty from a receipt belonging to another root, or switch an old preview on background completion.

## 6. Tests Required

`slotDraft.test.ts` covers root/round/position isolation, corrupt backups, CAS conflict and lost-save reconciliation.
`generationState.test.ts` covers nullable operations, pending-slot refresh and exact slot receipt identities, plus status merge/polling, validated route-bound receipts and movement bounds.
`GenerationCard.test.ts` renders the real card and buttons to check received-response warnings, explicit retry callbacks,
unknown wait closure, disabled writes and cancelled-round actions. API receipt tests separately verify the supplied Chinese
message, request ID and unconfirmed costs. These component checks do not substitute for browser layout/interaction evidence.
The historical `scripts/verify_image_sets.py ui-generation` harness targets the retired whole-plan drawer.
For the slot flow, use CUA browser checks recorded in `docs/verification/image-set-slot-confirmation/README.md`.
Retain the previous result-action cases when adapting automation: save/upload, AI layouts in the same planning request, lost admission,
next-draft edits, cancellation/new rounds, stale-plan rejection, wordless output, copy/font/keyboard/mouse position editing,
overflow preservation, lost local save resolution, zero-model new versions, clearing text, old preview preservation,
identical preview/download hashes, version history, Escape and desktop light/dark reload.
Use the shared-hook cases from `ui` and `ui-planning`, adapting the retired drawer selectors before automation.
Freeze web sources during browser runs; reject HMR.
After CDP pointer input, wait for the controlled coordinate input to update before asserting. Keep failure artifacts and
inspect screenshots, not only the number of recorded cases. These checks do not prove actual model output quality.
Frontend lint, `test:run` and TypeScript/build remain required.

`imageSetResultContracts.test.ts` rejects foreign/malformed receipts, absent primary originals and mismatched revision
operation/round IDs. `image_set_result_ui_cases.mjs` extends ui-generation with persisted feedback/choice, dirty revision
reload, simulated cross-tab CAS, lost confirmation, reactivated-round progress, selection revocation, cancelled-source
single rounds, explicit six-original subsets and cross-root isolation. Wait for an accepted server operation before
asserting its receipt: the local pending marker is written before the HTTP request finishes.

## 7. Wrong vs Correct

Wrong: every response containing `draft` replaces the image-set root editor.
Correct: discriminate composition receipts, update the draft-specific query and retain the root's unsaved next draft.

Wrong: show a browser-drawn preview and download a separately rendered image.
Correct: temporary preview comes from the same server renderer; saved preview/download bind one immutable composite PNG.

Wrong: POST the entire plan when a user confirms one tile.
Correct: send its position_key first, then the existing round/position CAS endpoint for subsequent tiles.
