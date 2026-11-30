# Prototype mask editing UI

## 1. Scope / Trigger

Read for `MaskEditor`, mask DTO/API changes and mask/browser regression work. Current workbench UI is Chinese;
copy language comes from the selected immutable composite and does not change during mask editing.
User decision on 2026-11-30: current development and acceptance target desktop; mobile layout, devices and touch editing
are not delivery requirements. Preserve existing regression coverage without adding mobile acceptance work.

## 2. Signatures

`MaskInput`, `MaskAsset`, `MaskRect` mirror backend contracts. `api.prepareMask` and `api.confirmMask` use
`controlledWrite` with retained original requests and cookies. `imagePoint` maps a displayed image to a stable 1000-unit width.

## 3. Contracts

The selected historical composite chooses both base and original text/layout. Display the normalized base, never the composite,
in the pointer selection area. Keep its intrinsic aspect ratio; capture pointer coordinates from its actual bounding rectangle.
Show actual dimensions, saved Alpha preview, prompt, edited pixel count and a separate explicit paid-request confirmation.
Use the runtime-config prompt limit. Numeric selection inputs provide a keyboard alternative to dragging.

Preparation never calls a model. Edits clear the selected prepared snapshot and require a new save/check. Saved masks are listed
in full task history; status remains lightweight. Recovery resolves the old submission without selecting it or overwriting newer
local text. Choosing a saved mask is an explicit action. New results do not replace the selected historical preview.
Block edits for cancelled roots, late composites and unresolved source/sibling operations; server checks remain authoritative.
New and original composites retain their own download URLs. Show the pixel comparison without treating it as real fidelity approval.

## 4. Validation & Error Matrix

| State | Behavior |
| --- | --- |
| Preview not loaded/failed | Loading/error text, disable prepare |
| Empty prompt/rectangle | Disable prepare; keep draft |
| 409/422/ambiguous result | Retain text/selection/preview and offer original-key recovery |
| Pending execution | Preserve old history and preview; poll only status |
| Completion | Add result to history automatically, keep selection unchanged |

## 5. Good / Base / Bad Cases

Good: confirm one checked mask, then explicitly select its completed new composite.
Base: draw on a resized desktop preview while preserving native-pixel mapping.
Bad: reset a draft on polling, submit another key after response loss, or silently switch to the newest image.

## 6. Tests Required

`maskSelection.test.ts` checks scaled and reverse drag/empty input. `verify_m101.py m103-ui` runs real React/Chrome
after M1-02 browser acceptance in the same run/experiment: actual pointer events, 409/422/ambiguous preparation,
three pending polls under outer-runner pause/resume, original layer IDs, one request, old/new download hashes,
desktop light/dark, and process-tree cleanup. Keep failed evidence; never reset the shared 12-request quota.

## 7. Wrong vs Correct

Wrong: after recovering preparation A, replace the user's newer prompt B and auto-confirm A.
Correct: keep B, reload saved-mask history, and require explicit selection and confirmation of A.
