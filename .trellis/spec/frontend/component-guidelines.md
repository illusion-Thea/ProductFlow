# Frontend Component Guidelines

> Component patterns currently used in ProductFlow.

---

## Overview

ProductFlow components are React function components with TypeScript props and named exports.
New and migrated UI uses Ant Design (user instruction, 2026-12-01). Existing page internals still contain Tailwind UI.
Route-level pages own data fetching and mutations; shared components stay mostly presentational.

Real examples:

- `web/src/components/AppShell.tsx` and `PageHeader.tsx`
- `web/src/components/StatusPill.tsx`
- Page-local components/helpers in `web/src/pages/SettingsPage.tsx` and `web/src/pages/ProductDetailPage.tsx`

---

## Component Structure

Use named function exports:

```tsx
interface PageHeaderProps {
  breadcrumbs?: string;
}

export function PageHeader({ breadcrumbs }: PageHeaderProps) {
  return (...);
}
```

For very small props, inline typing is acceptable; `StatusPill` uses:

```tsx
export function StatusPill({ status }: { status: ProductWorkflowState }) {
  const config = CONFIG[status];
  return (...);
}
```

Use top-level constants for static display maps. `StatusPill.tsx` defines `CONFIG` as a `Record<ProductWorkflowState, ...>`
so every workflow status has a label and classes.

---

## Props Conventions

- Use `interface` for reusable component props (`AppShellProps`, `ConfigFieldProps`).
- Use explicit callback props for UI actions: `onHome`, `onLogout`, `onChange`, `onReset`.
- Keep props serializable/simple when possible; pages should pass already-derived values into shared components.
- Prefer optional props for optional UI affordances. `PageHeader` adds the page breadcrumb when provided;
  `AppShell` receives logout state/actions from the authenticated routing layer.

---

## Styling Patterns

Before writing Ant Design code, read https://ant.design/llms-full.txt and its applicable component documentation.
Search `web/src/components/` first and reuse existing wrappers; directly import `antd` only when no suitable wrapper exists.
`AntdProvider` fixes the component locale to `zh_CN` and maps `PreferencesProvider.resolvedTheme` to
`theme.defaultAlgorithm` / `theme.darkAlgorithm`. Use `theme.useToken()` for surrounding chrome. Do not override default
colors, radii, or shadows without an explicit design requirement. Layout dimensions and spacing can adapt to the workbench.

The global shell uses `Layout.Sider`, `Menu`, `Button`, `Dropdown`, and `Tooltip`. Existing Tailwind pages are migrated
incrementally within the requested scope; do not rewrite unrelated pages merely to remove all legacy styles.

Legacy styling patterns:

- Global CSS stays minimal in `web/src/index.css`.
- Components/pages use `className` utility strings directly.
- State-dependent styles are built with small maps/functions, e.g. `sourceClassName(...)` in `SettingsPage.tsx` and
  `CONFIG` in `StatusPill.tsx`.
- Icons come from `lucide-react` and are imported directly by each page/component.

Unmigrated pages use zinc/slate surfaces, thin borders, and Tailwind `dark:*` utilities driven by the root `dark` class
from `PreferencesProvider`. Maintain both themes when editing these existing surfaces. Examples include
`ProductListPage.tsx`, `ProductCreatePage.tsx`, and `SettingsPage.tsx`. New Ant Design wrappers use the provider's theme
algorithm and tokens instead of duplicating these legacy color rules.

When adding image preview or canvas surfaces, keep images inspectable in both themes. Dark variants should change chrome
and empty/loading/error states, not tint or obscure product thumbnails.

---

## Internationalized UI Text

### Product identity

- The visible product name is `星波创坊`. Use `t("brand.name")` and the shared `Brand({ compact?, size? })`
  component for the login header and sidebar. The approved lockup is the blue star-and-wave mark, a separator,
  and the Chinese wordmark; it has no subtitle. The collapsed sidebar shows the mark with an accessible name.
- `/xingbo-mark.svg` is the scalable icon and favicon. `/xingbo-brand.png` is the social preview; keep the
  corresponding files in `docs/assets/` synchronized. Wordmark text inherits the theme's foreground color.
- Company-purpose copy may describe 厦门星波's cross-border product image work. Label planned capabilities
  explicitly; the brand does not establish video generation, formal-batch acceptance, or account permissions.
- Branding does not rename technical identifiers: retain package/import names, persisted keys, deployment
  scripts and the `productflow-settings-v1` settings format. The export's informational `metadata.app` may
  use the new name; imports must still accept documents whose informational name is `ProductFlow`.

User-visible UI chrome should use the local i18n helpers instead of hard-coded one-off strings:

- Per the user's 2026-11-24 confirmation, the current workbench UI supports Chinese only. `PreferencesProvider`
  fixes the UI locale to `zh-CN`, ignoring legacy saved UI locales; `AppShell` has no UI language picker.
- Translation keys remain in `web/src/lib/i18n.ts`. Retained `en-US`, `ja-JP`, and `vi-VN` dictionaries support legacy
  system-label recognition and do not expose selectable UI languages. Continue using the shared translation helpers.
- Image-copy language remains an independent business choice: Chinese (default), Malay, Indonesian, or Filipino.
  Show those choices with Chinese labels and render each confirmed preview in its original content language.
- Components read translations through `useI18n()` / `usePreferences()` from `web/src/lib/preferences.tsx`.
- Pure helpers that format visible labels should accept an optional translate function or locale rather than importing
  React hooks. Examples include image-size labels, gallery size labels, and ProductDetail node display helpers.
- Keep product/operator/model-authored data as source text. Do not translate product names, custom node titles, user
  template titles/descriptions returned by the backend, prompts, generated copy, filenames, provider messages, or
  `ApiError.detail`.
- Backend-owned built-in canvas template catalog text is system UI chrome. Localize it in frontend helpers by stable
  built-in template key and node/output/reference identifiers, while leaving user templates and user-renamed node titles
  as source text.
- Built-in template metadata may identify a node's original system template, but it must not override a user-renamed
  title. Only translate a persisted built-in node title when the stored title still matches the source built-in label or
  an already-localized system label.
- Default system labels should be locale-aware. If a helper suppresses legacy default titles, it must recognize defaults
  from all supported locales so older records such as `参考图 2` do not leak into non-Chinese UI.

Good:

```tsx
const { t } = useI18n();
return <button type="button" aria-label={t("nav.logout")}>{t("nav.logout")}</button>;
```

Good:

```ts
export function workflowNodeDisplayTitle(node: WorkflowNode, t = defaultT): string {
  return isSystemDefaultTitle(node.title) ? t("detail.node.referenceImage") : node.title;
}
```

Bad:

```tsx
return <button type="button">退出登录</button>;
```

Bad:

```tsx
return locale === "en-US" ? translateProductName(product.name) : product.name;
```

---

## Accessibility and Forms

Follow the patterns already present:

- Buttons include `type="button"` unless they submit a form. See `AppShell.tsx`, `ProductListPage.tsx`, and `SettingsPage.tsx`.
- Form submit handlers call `event.preventDefault()` and trigger a mutation, e.g. `ProductCreatePage.tsx` and
  `LoginPage.tsx`.
- Inputs in settings use `label htmlFor={item.key}` and matching `id={item.key}` in `ConfigField`.
- Image upload drop zones use the shared `ImageDropZone` component. Pages own the upload mutation and pass an `onFiles`
  callback; the shared component only handles click, keyboard, drag/drop, `accept`, `multiple`, and disabled/focus states.
  Use the default single-file mode for product/workflow images and `multiple` for session reference images.
  New Ant Design surfaces can opt into `variant="antd"`. It uses `Upload.Dragger` and `beforeUpload` with `LIST_IGNORE`
  to forward one selected batch without starting an upload. Existing consumers keep the legacy default. The page owns
  validation, object-URL lifetime and any later API operation; displaying a local file does not mean it was uploaded.
- Loading states use `Loader2` with `animate-spin`; disabled buttons use `disabled` and reduced opacity.
- Errors are rendered near the relevant action as text or red alert blocks.

When adding new forms, keep keyboard/focus behavior at least as strong as these examples.

---

## Data Fetching Boundary

Shared components should not call the API directly today. API calls live in pages through TanStack Query and the central
`api` object:

- `ProductListPage.tsx` calls `useQuery({ queryKey: ['products'], queryFn: api.listProducts })`.
- `SettingsPage.tsx` calls `api.getConfig` / `api.updateConfig` from page-level mutations.
- `AppShell.tsx` receives `onLogout` instead of knowing about sessions or `api.destroySession`.

If a component starts needing API calls, consider whether it is actually a route/page-level component.

## Gallery browsing and shared image preview

`GalleryPage` uses a compact header, a saved-date range and an equal-width image grid. Desktop content width selects
four, three or two columns; images use `object-fit: contain` within the card media surface. Keep the full prompt and
metadata in the detail modal, with only a short prompt/filename and dimensions on cards. Preserve actual/requested
dimension differences. No hero or permanent inspector is part of this layout.

Reuse `GalleryImage` for loading/failure feedback and `GalleryImagePreviewDialog` for both gallery and image-chat
details. The latter keeps its existing prop contract, uses Ant Design Modal/Descriptions/Button, and must restore focus
to its trigger on close. Keep the modal mounted through its close animation and call the parent's cleanup in
`afterClose`; immediate unmounting bypasses Ant Design's focus restoration. Preview and download URLs remain distinct.

Cards support Enter/Space and visible keyboard focus. Modal chrome, states and cards use the provider's default tokens
in both themes. Verify desktop resizing, long metadata, image failure and the existing image-chat preview consumer.
The [gallery saved-date contract](../backend/database-guidelines.md#gallery-saved-date-query-contract) defines date
boundaries, cache keys, error behavior and tests.

## Feature Page Extraction Boundary

`PrototypeCompositionPanel`, `CompositionEditor`, and `usePrototypeComposition` implement the page-local composition
boundary. See [Local Composition](local-composition.md) for field projection, explicit confirmation and preview binding.

Large route pages should keep query/mutation ownership, URL parameters, selection reconciliation, and submit handlers in
the route component. Move repeated or bulky display surfaces into page-local feature components under the route's feature
folder, for example `web/src/pages/image-chat/`.

Good extraction targets:

- Main preview/canvas surfaces that receive already-derived rounds, task placeholders, and callback props.
- History strips, session lists, reference panels, and other repeated UI regions that can stay presentational.
- Pure display helpers for labels, status classes, and sizing text.

Keep extracted components API-free. Pass action callbacks such as `onSelectRound`, `onDeleteSession`, `onRetry`, and
`onCancel` from the page. If extraction starts requiring TanStack Query hooks or direct `api.*` mutations inside the
component, promote the design to a dedicated controller/hook refactor with focused regression tests around selection and
submission behavior.

When optimizing image-heavy pages, preserve the resource contract while extracting UI: visible preview surfaces should use
preview-sized assets, explicit download actions should use download URLs, and route-level lazy loading should stay in
`App.tsx` so unrelated pages do not inflate the initial route load.

---

## Scenario: Shared image size picker contract

### 1. Scope / Trigger

- Trigger: editing continuous image chat size controls, workflow `image_generation` inspector controls, runtime
  built-in preset display behavior, or frontend helpers that parse `WIDTHxHEIGHT`.
- Goal: keep the visual size picker, custom dimensions, and backend image-size contract aligned across every image
  generation surface.

### 2. Signatures

- Shared component: `ImageSizePicker({ value, onChange, presets, disabled?, maxDimension? })`.
- Shared helpers live under `web/src/lib/imageSizes.ts`.
- Runtime max dimension comes from `api.getRuntimeConfig()` and is passed into `buildImageSizeOptions(maxDimension)` and
  `ImageSizePicker({ maxDimension })`.
- Page/API boundary values remain normalized `WIDTHxHEIGHT` strings, for example `1024x1024` or `3840x2160`.
- Custom dimensions are calibrated to the nearest provider-safe 16-pixel multiple before being emitted, for example
  `1500x800` becomes `1504x800`.

### 3. Contracts

- Continuous image chat and workflow image-generation inspector must use the same shared picker instead of duplicating
  separate button/input implementations.
- Continuous image chat and workflow image-generation inspector must use the same shared `ImageToolControls` component for
  provider image-tool parameters. Keep compaction/normalization in shared helpers under `web/src/lib/`, not inside one
  page, so the workbench node and image chat submit the same payload shape.
- `ImageToolControls` visibility and `compactImageToolOptions(...)` submission filtering must both use
  `runtime-config.image_tool_allowed_fields`; do not show or submit provider fields that the active provider profile has
  not enabled.
- Pages pass built-in preset options into the component; `ImageSizePicker` must not call the API.
- Runtime config filters built-in size preset buttons by maximum single edge. It must not provide an arbitrary backend
  allowlist; a custom value may be valid even when it is not present in the preset list.
- The picker should preserve and round-trip unknown valid values by switching to custom width/height mode instead of
  resetting to the first preset.
- Preset labels should include the human tier/aspect and the exact pixel string so users know what will be submitted.

### 4. Validation & Error Matrix

- Invalid local text such as missing width/height -> keep the custom inputs visible and avoid emitting a malformed size.
- Existing value not found in presets -> show it as custom dimensions when parseable.
- Custom inputs with uppercase separators or oversized values -> normalize/calibrate in the shared helper before emitting.
- Custom inputs with either side not divisible by 16 -> normalize/calibrate in the shared helper before emitting.
- Backend rejection still remains authoritative; frontend validation only improves UX.

### 5. Good/Base/Bad Cases

- Good: `3840x2160` from workflow node config opens the inspector with custom dimensions `3840` and `2160`, then submits
  `3840x2160` unchanged.
- Base: `1024x1024`, `2048x2048`, and `3840x3840` appear as preset buttons when present in the derived presets.
- Bad: `ImageChatPage` accepts custom dimensions while `InspectorPanel` still exposes a raw text field.
- Bad: `ImageChatPage` supports provider quality/format/fidelity fields while `InspectorPanel` has a separate partial
  implementation or sends raw unnormalized `tool_options`.
- Bad: product workflow inspector and image-session generation rebuild separate size/tool/count panels instead of sharing
  `ImageGenerationSettingsPanel` where the behavior is the same.
- Bad: one image generation entry uses a combined settings page while another uses `生成设置 / 高级`; product workflow
  image nodes and image-session generation should both use `ImageGenerationSettingsTabs` to keep common
  size/count/prompt controls separate from advanced provider tool options.
- Bad: a custom value is auto-reset because it is not one of the built-in preset buttons.

### 6. Tests Required

- Shared helper tests should cover default presets, custom labels, calibration, and invalid strings.
- When picker state behavior changes, add or update component-level tests before relying on manual visual review.
- `just web-build`, `pnpm --dir web lint`, and `pnpm --dir web test:run` remain required for frontend changes.

### 7. Wrong vs Correct

#### Wrong

```tsx
<input value={draft.size} onChange={(event) => onDraftChange({ ...draft, size: event.target.value })} />
```

This creates a second workflow-only size UI and bypasses the shared custom/preset behavior.

#### Correct

```tsx
<ImageSizePicker
  value={draft.size}
  onChange={(size) => onDraftChange({ ...draft, size })}
  presets={imageSizePresets}
/>
```

Pages provide data and mutations; the shared picker owns only presentational size selection state.

---

## Global Navigation Contract

`web/src/components/AppShell.tsx` is mounted once by the authenticated layout route in `App.tsx`.

- All private pages share the six entries: 商品/工作台 (`/products`), 商品套图 (`/product-images`),
  文/图生图 (`/image-chat`), 画廊 (`/gallery`), 帮助 (`/help`), 配置 (`/settings`).
- Sidebar width is 180px expanded and 64px collapsed. Collapse state survives client-side route changes.
- Derive selection from the exact route or its slash-delimited children. Preserve React Router links and their native
  keyboard/new-tab behavior. Ant Design arrow navigation focuses the link inside the menu item on an animation frame;
  browser tests must wait for that link to have focus before pressing Enter.
- `AppShell` accepts `onLogout`, `loggingOut`, and `logoutError`; `AppRoutes` owns the API mutation and cache cleanup.
  Pages use `PageHeader` only for breadcrumb context and do not repeat global navigation or logout mutations.
- Theme selection uses the shared preferences. UI is Chinese only and has no language selector.
- `AntdProvider` uses the default light/dark algorithms. Test computed colors after transitions, as root theme attributes
  can change before the component animations finish.
- Product image sets use `ImageSetAccess` for verified shared login and the saved-draft/analysis contract in
  [Image-Set Analysis](image-set-analysis.md). Opening the page does not submit analysis or generation.
- On desktop resize, keep navigation reachable and let existing page scroll containers handle content below the fold.

## Scenario: Global gallery display page

### 1. Scope / Trigger

- Trigger: editing `GalleryPage`, gallery route registration, gallery API DTO consumption, or continuous image-chat save
  to gallery affordances.
- The gallery is a visual browsing surface for generated images, not a management dashboard.

### 2. Signatures

- Route: `/gallery` in `web/src/App.tsx`.
- API client:
  - `api.listGalleryEntries()`.
  - `api.saveGalleryEntry(imageSessionAssetId)`.
- Query key: `['gallery']`.
- DTO: `GalleryEntry` in `web/src/lib/types.ts`.

### 3. Contracts

- `GalleryPage` lists global gallery entries and uses `api.toApiUrl(...)` for `image.thumbnail_url`, `image.preview_url`,
  and `image.download_url`.
- Continuous image chat saves only the selected generated candidate to the gallery; existing save-to-product behavior must
  remain separate.
- Successful save invalidates `['gallery']` so the global page refreshes without a hard reload.
- The page should emphasize image-led browsing: a strong selected/hero image, a visual grid that adapts to desktop window
  size, and compact prompt and metadata context. Do not turn it into product filters, bulk tools, or a table-first admin page.
- Gallery feed cards should preserve the full generated image instead of cropping it. Derive card aspect from
  `actual_size` first and `size` second, clamp extreme ratios, and use a stable id/index-based score for featured cards
  so the layout feels varied without changing on every render.
- If the feed uses CSS Grid masonry behavior with `auto-rows-*` and `gridRowEnd: span N`, the span calculation must include
  both the row unit and the grid gap. A span that ignores `gap-*` will produce oversized dark bars because CSS Grid adds
  every inter-row gap inside the spanned area.
- Desktop masonry row spans must be calculated from the measured grid width, not a fixed container width. Account for
  column gaps when deriving tile width: subtract `gap * (columns - 1)` before dividing into columns, then add the gaps
  inside the tile span back. Recalculate row spans when the desktop grid width changes.

### 4. Validation & Error Matrix

- Empty gallery -> styled empty state, no broken image placeholders.
- API load failure -> visible page-local error state.
- Missing selected ID after refresh/list change -> fall back to the newest available entry.
- Save-to-gallery API error from image chat -> show page-local mutation error near existing image-chat feedback.

### 5. Good/Base/Bad Cases

- Good: the selected generated candidate appears in the gallery after saving and refreshes via `['gallery']`.
- Bad: raw `fetch('/api/gallery')` from a page.
- Bad: adding gallery grouping/filtering/bulk controls under this display-only contract.

### 6. Tests Required

- Pure helper tests for selected-entry fallback, size/actual-size labels, aspect-ratio parsing/clamping, stable featured
  tile placement, masonry row-span behavior, gap-aware tile width, and measured grid width changes.
- Frontend build must type-check `GalleryEntry` DTOs and API methods.
- When save behavior changes, run image-chat related helper tests and `pnpm --dir web test:run`.

### 7. Wrong vs Correct

#### Wrong

```tsx
fetch('/api/gallery')
```

#### Correct

```tsx
useQuery({ queryKey: ['gallery'], queryFn: api.listGalleryEntries })
```

#### Wrong

```tsx
const rowSpan = Math.ceil(tileHeight / 8)
```

This ignores the `gap-4` space that CSS Grid adds between every spanned row.

#### Correct

```tsx
const rowSpan = Math.ceil((tileHeight + gridGapPx) / (rowUnitPx + gridGapPx))
```

#### Wrong

```tsx
const tileWidth = (1280 * columnSpan) / 12
```

This ignores the 11 grid gaps in a 12-column desktop grid.

#### Correct

```tsx
const columnWidth = (gridWidth - gridGapPx * (columns - 1)) / columns
const tileWidth = columnWidth * columnSpan + gridGapPx * (columnSpan - 1)
```

---

## Common Mistakes to Avoid

- Putting server mutations inside shared presentational components.
- Creating untyped props or using `any` for component inputs.
- Omitting `type="button"` on non-submit buttons inside forms.
- Hardcoding API URLs in components; use `api.toApiUrl(...)` for backend-provided relative image URLs.
- Duplicating status label/style maps instead of reusing `StatusPill` or a local typed `Record`.
