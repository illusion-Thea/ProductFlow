# Image-set results and overlay editing

## 1. Scope / Trigger

Read before changing image-set confirmation, round/result history, overlay drafts, preview/download or recovery UI.
Use [image-set-analysis.md](image-set-analysis.md) for shared writes, uploads, analysis and plan selection.
The current scope is Chinese desktop UI, mouse/keyboard operation, resizable windows and light/dark themes.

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

The plan drawer displays editable AI layout suggestions, and offers explicit manual layout for older layoutless plans.
Generation requires saved current plan/language and a final confirmation of count, frozen inputs and possible charges.
Do not use the analysis/planning cancel-before-edit lock for image generation: the next draft remains editable.
A new whole round waits for the current one to end/cancel. State from accepted image work is independent of draft state.

Saved server results and interaction examples remain distinguishable. Mark mock output explicitly. Failed/unknown positions
do not hide successful downloads. Explicit retry can incur another request; local resume/end does not call models.
Unknown writes use the existing retained key/digest resolver and single mutation guard, never a second submission.
Generation and composition receipts must match their root/round/draft before clearing uncertainty. A composition receipt's
`draft` is not an image-set root draft; check the response contract before updating root state.

Keep explicit old preview selection after later results. "View latest" and history selection only change display;
they do not adopt production output. Cross-round history remains visible, with edits attached to the selected round.
Downloads always use the immutable server composite URL. There is no client flattening or independent download renderer.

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
| Composition CAS mismatch | Preserve local copy/layout; explicit reload action |
| Overflow/glyph/font failure | Show diagnostics, disable confirm, retain entered text |
| New local version arrives | Keep old preview until explicit selection |
| Empty copy | Wordless composite, with later local text addition available |

## 5. Good / Base / Bad Cases

Good: add text to a wordless image, move/resize it, inspect server preview and save a new local version.
Base: download a successful position while another position needs attention.
Bad: clear pending uncertainty from a receipt belonging to another root, or switch an old preview on background completion.

## 6. Tests Required

`generationState.test.ts` covers status merge/polling, validated route-bound receipts and movement bounds.
`scripts/verify_image_sets.py ui-generation` verifies save/upload, AI layouts in the same planning request, lost admission,
next-draft edits, cancellation/new rounds, stale-plan rejection, wordless output, copy/font/keyboard/mouse position editing,
overflow preservation, lost local save resolution, zero-model new versions, clearing text, old preview preservation,
identical preview/download hashes, version history, Escape and desktop light/dark reload.
Run existing `ui` and `ui-planning` suites for shared hook regressions. Freeze web sources during browser runs; reject HMR.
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
