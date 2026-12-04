# Image-set copy and export inspector

## 1. Scope / Trigger

Read before changing result inspection, export selections or delivery previews. Keep the existing global navigation,
left configuration, pending-position editor, original revision drawers, result history and Chinese desktop behavior.

## 2. Signatures

- `ResultInspector` defaults to “文案与提示词”; “导出图片” provides independent 800/1200 checkboxes.
- `useImageSetExports(state, composite)` owns interaction preferences by immutable composite ID and export Query data.
- Query key: `['image-set-exports', rootId, compositeId]`; there is no periodic export polling.
- `api.getImageSetExports`, `prepareImageSetExports`, `downloadImageSetFile` centralize HTTP.
- `imageSetExportTypes.ts` mirrors the DTO; `imageSetExportContracts.ts` validates receipts and exact owner/file URLs.

## 3. Contracts

Current-version copy/prompt always come from the same `ImageSetComposite` used by the stage. Pending slots retain
`GenerationSlotEditor`. Native edits use the existing server-backed `RevisionDrawer`; historical overlay results
retain separate local-text editing and image revision. Saving a draft does not change the displayed original content.
Native preflight wording must describe a new complete image, without claiming local text composition.

Generation `draft.sizes` retains original target pixels, labelled “原图生成尺寸”. Export selections never save a product
draft or invalidate its plan. Default export choice is 800 when available. Allow 800 alone, 1200 alone, both, or neither;
empty choice disables download. A preview button explicitly prepares only its requested size, without silently selecting
another download size. Downloads prepare only selected missing/failed files; a single file is PNG and two are ZIP.

Query reads are automatic; preparation is explicit. Preserve receipt uncertainty and recovery through `imageSetWrite`
and `state.planActions.perform`. Resolving an export receipt updates its own Query, not root draft state.
Never clear a pending receipt on an incomplete or wrong-version response. Read/download failures stay actionable.

The original preview remains selected until a real export file is ready. Stage URL/dimensions change together;
never relabel original bytes as 800/1200. Independent selection, preview and tab preferences live above the responsive
drawer and are keyed by composite ID, so resizing, tab switching and async responses cannot substitute another version.
Historical export entry selects that exact historical composite. Adoption/current-choice state is unaffected.

Use Chinese messages, Ant Design theme tokens, semantic checkboxes and tabs. In Ant Design 6 the active pane can be
`.ant-tabs-content-active`; constrain it to a vertical flex container with `min-height:0`. Scroll only the inspector body,
keeping edit/download buttons visible at the bottom of both the wide column and compact drawer.
Blob downloads are created through the centralized API, use server-owned filenames, and revoke ObjectURLs after transfer.
Success wording confirms delivery to the browser; it must not assert that a browser saved the file on disk.

## 4. Validation & Error Matrix

| State | UI behavior |
| --- | --- |
| Loading/failed metadata | Spinner or Chinese error with refresh; no fabricated ready status |
| Non-square/too-small source | Disable that option with a reason; original download stays available |
| Local preparation failure | Keep other ready files; explicit re-prepare or deselect the failed option |
| No checked options | Disabled “请选择交付规格” |
| Switch version while a request finishes | Update only the captured composite's Query/preference keys |
| Unknown preparation receipt | Shared pending-write resolver; no automatic replay |
| Narrow desktop window | Local drawer; content scrolls while action footer remains reachable |

## 5. Good / Base / Bad Cases

- Good: download 1200 alone, switch to copy/prompt, return to export with only 1200 still selected.
- Base: legacy 1024 square permits 800 and shows why 1200 is unavailable.
- Bad: export choices overwrite generation canvas dimensions, a draft is shown as generated copy, or 800 preview uses original pixels.

## 6. Tests Required

`imageSetExportContracts.test.ts` checks exact version binding, dimensions/digests/URLs, empty selections and independent failure handling.
Run lint, `test:run`, type checks/build, and browser checks for desktop resizing, light/dark themes, keyboard control,
real PNG/ZIP downloads, current-copy preservation, and history entry. Decode actual downloaded files and compare ZIP members.
Use the existing A947 sample for a separate 800/1200 readability review, with zero new real-provider requests.

## 7. Wrong vs Correct

Wrong: place export selection state inside the conditional compact drawer or remount it for every tab.
Correct: keep it in `useImageSetExports` above the layout, keyed by selected immutable composite.

Wrong: give every tab child height 100% without a constrained flex pane; the footer falls below the drawer.
Correct: use the actual Ant Design pane class and verify the visible bottom controls in a short desktop window.
