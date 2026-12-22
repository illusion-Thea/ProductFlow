# Reference-guided image-set workflow (S1–S10)

## Scope / trigger

Applies when persisting the per-slot sidebar workflow. Migration `20261210_0046` follows `20261204_0045`.
The implementation includes records, stable slot allocation, independent target uploads, per-slot drafts, asynchronous
text tasks, native image generation/revisions and immutable exact-version reviews. Migration `20261211_0047` additionally
guards cancelled-round revision bindings. Existing planned workflows and real-model accounting remain available.
A successful schema or mock execution test does not establish real model quality.

## Signatures

- `ensure_workflow_items(session, root_id, positions: Sequence[tuple[str, int]]) -> list[ImageSetItem]`:
  caller owns the transaction; locks the root, rejects archived roots, reuses `(root, kind, number)` and returns request
  order. Reducing/reordering visible positions never deletes existing slots. Legacy generation uses this allocator.
- `ImageSetWorkflowContext`: immutable root/language, saved root/draft versions, product evidence IDs/hashes, product
  information and slot specifications. Target references are separate `ImageSetReferenceAsset` rows.
- `ImageSetSlotDraft`: unique `(context_id,item_id)`, reference/copy/visual prompt, selected/confirmed prompt version,
  input hash and CAS `row_version`. The database requires exactly `old + 1` on an update.
- `ImageSetSlotPromptVersion`: immutable manual/reference-analysis/prompt-rewrite source, optional parent version,
  draft/revision/reference identities, output JSON, input hash, rules version/hash and Operation/Attempt provenance.
- `ImageSetResultReview`: immutable exact CompositeVersion, structured items/suggestions and Operation/Attempt provenance.
- Existing `ImageSetImageRevisionDraft` gains context/item, natural-language feedback, selected prompt version and
  preflight input summary. It continues to own the existing source composite and accepted image operation.

## Contracts

`WorkflowContextSnapshot` rejects extra fields and duplicate evidence/slot identities; has 1–6 product originals,
1–10 slots, Chinese/Malay/Indonesian/Filipino copy language and saved versions. Slot sizes are strict integer multiples
of 16 in 512–8192. Reference analysis and rewrite outputs are separate typed contracts; reports identify a UUID composite
and use `passed/issue/unverifiable`. S2 responses carry the opaque environment identity and scoped UUIDs.

Generation source is conditional: `planned` requires a plan and no context; `reference_guided` requires a context and
no plan. Position/root/language/item/confirmed prompt relationships have composite foreign keys and PG guards. Initial
image operation admission requires the confirmed version and exact frozen position snapshot/hash. Once accepted, only
the position's latest operation pointer can change, and its target must belong to the same position.

New text operations keep `kind='text', purpose='text'` and have no generation requirement. Their discriminator is
`image_set_workflow_task`: `reference_analysis` needs a context/item/slot draft and bound reference;
`prompt_rewrite` also needs the existing revision draft; `result_review` needs the exact composite instead of a draft.
Snapshot task/context/root/item/language/source IDs must agree with queryable columns. Generated versions require an
Attempt belonging to their Operation and the same frozen input hash; manual versions have neither.

Old root text uniqueness applies only to null workflow task. Preparation uniqueness is `(context,item)` for queued/running
analysis or rewrite. Review uniqueness is exact composite for queued/running reviews. Slot image uniqueness covers only
queued/running image/local-composition operations. Existing locked admission for unknown, dispatch-blocked and pending
local decisions remains necessary; a partial index alone never authorizes another image request.

## Validation and error matrix

| Input / mutation | Boundary |
| --- | --- |
| Cross-root reference, slot, prompt or language | Composite FK / PG guard rejects |
| Same context/item draft or concurrent preparation | Unique constraint rejects |
| Root-level text pointer aimed at a new slot task | Deferred root guard rejects |
| Context created from stale saved versions or foreign/inactive evidence | Context guard rejects |
| Update/delete immutable context/reference/prompt/review | PG immutable guard rejects |
| Confirm prompt with different reference/text/hash | Stale-confirmation guard rejects |
| Feedback/selected prompt changes retain preflight or omit version increment | Revision guard rejects |
| Initial image submitted without a currently confirmed frozen version | Operation guard rejects |
| Review result targets another composite or Attempt | Result-source guard rejects |

The future application use cases must translate conflicts to existing domain errors/409, rather than expose SQL text.
SQLite `Base.metadata` tests cover shapes and basic constraints; PG triggers are verified on PostgreSQL.

## Good / base / bad cases

- Good: two distinct slots prepare concurrently; exact-version review can coexist with that slot's image operation.
- Base: legacy generation retains a mandatory plan and allocates the same stable slots.
- Bad: setting a text task's slot ID without its discriminator/source; treating target imagery as product evidence;
  relabeling a generation mode to bypass source requirements; clearing unresolved image work because an index permits it.

## Required tests

`tests/test_image_set_workflow_contracts.py` checks strict contracts and unknown review evidence.
`integration_tests/test_image_set_workflow_schema.py` checks the complete fresh migration chain with populated 0045
history; per-column snapshots, snapshots/actual/estimated/unconfirmed ledger values and synthetic image bytes remain
unchanged. It tests ownership, immutable records, stale confirmation, both operation kinds and independent-session
concurrency. No HTTP/model/queue dispatch occurs. Retain failed runs and baseline hashes; do not reset a fixture database.

Run `scripts/verify_image_set_workflows.py --state-root <registry> --name <task-environment>` with a prepared registered
mock task checkout. The runner holds the operation/service locks, requires stopped services, verifies database/role ownership,
uses an explicit migration environment and stores
timestamped logs/XML plus immutable baseline evidence under that environment. It will not adopt an unexpected schema.
Also run backend Ruff and the complete backend unit suite; pin historical reversible migration tests to their own revision.

## Wrong versus correct

Wrong: accept a new-mode image operation first and check only when updating the latest-operation pointer.
Correct: reject the initial operation unless its position already has the confirmed version and matching frozen inputs;
also guard the later pointer update. New-mode admission remains disabled until compatible application/worker code exists.

Rollback retains new tables/versions and deploys a compatible reader. The migration intentionally rejects destructive
downgrade; do not delete immutable history to make an old deployment start.

## S2 persistence API

All routes require the existing verified administrator session. New writes require UUID `Idempotency-Key` and the
opaque `X-Image-Set-Environment` identity; a missing header is 422 and a different environment is 409. The env-only
`IMAGE_SET_REFERENCE_WORKFLOW_ENABLED` defaults to false. Disablement rejects new writes with 403 but permits historical
reads/previews, original receipts and request resolution. It does not change legacy `IMAGE_SET_EXECUTION_ENABLED`.

| Route under `/api/image-sets` | Contract |
| --- | --- |
| `GET /workflow-capabilities` | Boolean enablement and sanitized raw/processed byte and pixel limits |
| `POST /{set}/workflow-contexts` | Saved root CAS; freezes evidence/language/specifications; reuses identical snapshot |
| `GET /{set}/workflow-contexts[/{context}]` | Immutable snapshot(s); list has offset/limit, no read-time allocation |
| `POST /{set}/reference-assets` | One real multipart `image`, independent upload receipt, 201 |
| `GET /{set}/reference-assets/{reference}[/content]` | Same-root metadata or authorized normalized PNG, private/no-store |
| `GET/PATCH /{set}/workflow-contexts/{context}/items/{item}/draft` | Exact draft UUID and row-version CAS, 200 |

Context creation requires saved product originals and at least one active slot. A later shared-input revision makes
old contexts read-only for draft edits (409); changing language/specification creates another immutable context. Stable
slot identities are reused. Context timestamps serialize as UTC even with SQLite's naive stored timestamps.

Target uploads reuse actual MIME/decode, static-image, EXIF, alpha and bounded PNG normalization. Raw bytes are capped
by general upload limits and the text provider's image limit (hard maximum 25 MiB); normalized bytes are capped at the
stricter of the existing 10 MiB encoder ceiling and provider limit. Read provider limits without requiring credentials or
executing a model. Product-original upload compatibility remains unchanged. Save original and normalized immutable
bytes under server-generated paths; expose only the scoped content URL. Failed/unknown commits never delete bytes.

Upload preparation runs outside the idempotency transaction. Deterministic IDs include root, request UUID and canonical
file identity, so same-key/different-payload preparations cannot overwrite bytes. Acceptance rechecks feature/archive/
current limits under the root lock. A completed receipt replays before feature/current-limit checks. Binding is a separate
draft PATCH; its conflict cannot erase the accepted reference or require another upload.

PATCH accepts nullable reference ID and verbatim copy/prompt strings (including empty or generation-invalid drafts);
null text and unknown fields are rejected. Foreign references return 404. No-op edits preserve row version; changed
inputs increment it once and clear confirmation. Text edits create immutable `manual` prompt versions without an
Operation. Flush that version before the single draft update so the PostgreSQL `old + 1` guard remains satisfied.
Reference-only changes clear the selected prompt; historical references and versions remain intact.
An explicit text save after reference replacement can select a matching manual version even when text is unchanged.
Reuse a manual version with the same draft/input hash; otherwise insert once. Read reusable versions before mutating
the draft so query autoflush cannot cause two updates for one row-version increment. Identical selected/confirmed saves
remain no-ops.

Receipt scopes: `image_sets:{set}:workflow-contexts`, `image_sets:{set}:reference-assets`, and
`image_sets:{set}:workflow:{context}:{item}:save`. All identifiers are UUIDs. Resolve a lost response with the original
key and canonical payload digest; a missing lookup never authorizes resubmission. Standard Chinese error details retain
the existing 400/403/404/409/422 meanings. No route invokes or queues a model.

Context creation reuses the same root/shared-input revision and snapshot contents, ignoring incidental root CAS version
changes such as renaming. Keep the original snapshot/hash immutable. POST receipts add `accepted_root_version` for the
current request's CAS correlation; GET/list retain the context DTO. This is receipt metadata, not additional business state.

Evidence: `tests/test_image_set_workflow_persistence.py` covers saved snapshots, limits, auth, CAS, history, disablement
and receipt recovery. `integration_tests/test_image_set_workflow_persistence.py` uses the PostgreSQL app role to prove
concurrent context reuse, upload deduplication, same-slot conflicts and independent-slot saves without model/operation
growth. Run the registered verification runner with `--mode persistence`; it requires schema 0046, stopped services and
a mock-only runtime contract. Unlike schema mode it does not migrate or reset history.

## S3 scoped text execution

`workflow_inputs` freezes strict inputs, real image roles/hashes, provider resolution and literal instructions/schema.
`workflow_execution` accepts reference analysis/rewrite/review through the existing short Operation/Attempt/Stage/Outbox
transaction. Preparation excludes other preparations only within context/item; review excludes the exact composite.
Image mutual exclusion excludes these text tasks. Actual dispatch capacity and quotas remain shared.

New text never changes root analysis/planning pointers or appears in legacy analysis status. Dispatch cancellation uses
the operation's cancellation event. `workflow_results` saves immutable candidates/reviews under the original operation
and attempt, rechecking source versions/hash before a ready event; stale/cancelled/late results remain historical.
S3 does not apply candidates or confirm drafts; explicit application/confirmation belongs to S5.

The `image-set-workflow-v1` outbox protocol identifies new tasks; legacy messages cannot execute them. Upgrade publishers
and workers before enabling writes. All transports share the single-request SDK with retries disabled; images are real
role-ordered bytes. Invalid responses retain raw evidence/ledger and do not trigger model repair.

New routes accept analyses, prompt-rewrites and composite reviews; workflow-operations expose scoped status and
cancel/retry/close-wait/resume-local/end-local. Retry creates a new attempt, requires unchanged source and explicit
possible-charge acknowledgement after unknown. Local recovery retains the original attempt and adds zero requests.
Reads, receipt resolution, accepted work and local recovery remain available with the feature disabled.

Workflow status ranks latest preparation/image/review per stable slot, returning bounded summaries and artifact revisions.
Each slot also returns computed `preparation_admission` (`can_submit`, `requires_acknowledgement`) over all relevant
preparation operations, including older closed unknowns. Domain blocking rules are shared by admission, dispatch and
status. Retry eligibility shares the application validation, including unchanged inputs; changed inputs use a new explicit
submission with the existing possible-charge acknowledgement. No admission flag is persisted.
It omits full snapshots, images and long text. Receipts identify environment/root/context/item/operation, accepted source
versions and retry parent. Registered `--mode execution` checks real PostgreSQL guards and Redis delivery with mock-only
providers; retained fixtures are execution evidence, never image quality evidence.

## S5 reference plans

`infrastructure/text/prompts/image_set_reference` is a versioned repository bundle. Its manifest hashes the adapted
rules/examples and records upstream skill hashes. `image_set_reference.reference_instructions` verifies packaged bytes;
no personal skill directory is read at runtime. Hatch includes these four resource files; inspect the built wheel.
Rules and response schema (including the accepted configurable text limit) freeze into the Operation/hash. Invalid
shape, source indication, language marker or length fails local materialization while retaining raw evidence; no model
repair request is permitted.

`reference_analysis` implements explicit selection and confirmation under root/draft locks. A model candidate retains
its full Operation input hash and Attempt. Selecting an applicable candidate creates an immutable manual-selection
version whose parent is the model candidate and whose hash matches current slot content. This is a human selection,
not a new or relabelled model response. `result_json.selection_action` distinguishes it from subsequent manual text edits.
The existing 0046 constraints remain unchanged. Stale/cancelled model candidates are historical only.

POST `.../items/{item}/prompt-selection` and `.../plan-confirmations` require draft ID, row version, input hash and exact
prompt version, plus the usual environment/idempotency headers. Confirmation compares reference/context/content and
selected version atomically, accepts empty copy, and creates no Operation/Attempt/ModelCall. Copy/prompt contradictions
are returned as `plan_warnings`; the existing confirmation action acknowledges them. Later input edits clear confirmation.
GET prompt history now returns the bounded result document, created time and current applicability, with pagination.

`test_image_set_reference_plans.py` checks selection/provenance/CAS, empty copy, manual edits, stale/cancelled results,
reference invalidation, visible conflicts, invalid raw evidence and no additional calls. The real-PG delivery suite adds
same-slot selection and edit/confirmation races plus independent-slot confirmations. This does not verify S6 image quality.

## S6 reference first-image admission

`reference_generation` owns read-only preflight and short locked confirmation. Both require the exact draft CAS/hash and
confirmed prompt version. Confirmation revalidates provider, context, release, evidence and compiled input digest; it
creates one reference_guided/per_slot round and all frozen positions, then submits only the selected position. Other slots
join that round with their own confirmed snapshots. Previously accepted positions use existing operation controls;
cancelled/finished rounds remain historical and this first-image endpoint never silently starts a repeat round.
The explicit retry action can continue the latest individually cancelled first image before dispatch when it has
no model call or composite. Keep the original frozen input, attempt history, slot lock and existing admission checks.

`reference_rebuild_v1` is independent of the legacy native compiler and planning style. The copy field is the exact final
text source. Primary product evidence is mandatory; supplementary originals are explicitly selected, validated and ordered
by the frozen context. Target-reference IDs/hashes remain provenance metadata; no target path, URL, bytes or derived image
enters the image transport. Preflight decodes actual inputs outside the root transaction, checks count/bytes/prompt/size,
and freezes its summary in the accepted operation. Preserve original and normalized evidence hashes for later provenance.

Preflight returns required `has_uncertain_request`, derived from `generation_admission.uncertain_request_ids` over the
root's existing image-operation ledger, including prior contexts and cancelled requests with real unknown/pending calls.
Admission reuses that query and requires explicit acknowledgement when it finds risk. The preflight flag is advisory:
do not persist it or include it in the frozen input hash; final admission rechecks under the existing root lock.

Generation summary/status/read contracts condition plan_version_id on workflow_mode: reference rounds have a context
and no plan, planned rounds retain their existing source. Results reuse native CompositeVersion, undecided feedback,
actual dimensions, original operation/attempt and preview/download routes. New reference retries obey the feature switch;
accepted work, read/receipt recovery, cancellation and zero-model recovery remain available. Legacy slot-confirm/edit
endpoints must not bypass reference confirmation. Workflow status filters image operations to the selected context.

`image_revisions.confirm_draft` must also inspect the source round's workflow mode and reuse
`require_workflow_enabled` for reference-guided sources before creating any new round, Operation or Outbox. Keep this
check inside the idempotent admission action so accepted receipts still replay after disablement. New disabled requests
raise the existing `ReferenceWorkflowDisabled`/403; do not add the check to receipt lookup or workers. Planned revisions,
already accepted execution and zero-model local recovery retain their existing behavior. Test both normal and cancelled
source rounds, unchanged ledgers on rejection, legacy planned compatibility, receipt replay and local recovery.

`test_image_set_reference_generation.py` exercises exact receipt replay, stale preflight/CAS/configuration, target exclusion,
independent slots and native download. Its SDK MockTransport records actual Images multipart bytes and verifies one request
on success/failure. The registered execution runner additionally checks concurrent first-round creation, same-slot conflicts,
real Redis delivery and drained duplicate messages. None of this establishes real model image quality.

## S7 revision drafts and immutable rewrite candidates

Reference revisions reuse `image_revisions` and the scoped `prompt_rewrite` executor. Creating a draft explicitly from a
composite restores its unaccepted draft if present; the source composite remains immutable. The immutable source round
retains the complete original evidence pool even if the initial image used a subset. New reference drafts select only the
mandatory primary original; supplementary originals require explicit selection and the source image counts toward limits.
Planned native/overlay revisions keep their existing default selections and compilers.

The rewrite snapshot includes the selected composite, original copy/prompt, current revision copy/prompt and natural-language
feedback. `slot_text_prompt_rewrite_v2` returns immutable change/preserve items, exact copy, edit prompt and conflicts.
Completion does not change the draft. `/image-revisions/{id}/prompt-selection` applies only a successful, non-cancelled
candidate with matching context/item/revision/source versions under the root lock and revision CAS. After CAS, identical
reference draft saves retain the version, candidate and preflight. Changed inputs clear the selected candidate and
preflight fields. Only absent/null feedback permits an exact committed pre-feedback PATCH digest on replay. JSON null and SQL NULL both
represent cleared optional preflight values. `rewrite_admission` shares the preparation mutex/risk ledger but permits an old
context's explicitly selected result; initial `preparation_admission` still requires current shared inputs.

`reference_edit_v1` sends the chosen complete image first, required product original second, then selected originals. It
preserves unrequested details and uses exact copy, independent of legacy native/overlay prompt rules. Preflight verifies actual
bytes, format, dimensions, prompt and provider limits; final admission rechecks the exact revision version/hash and creates
one image operation. The result parent is the chosen composite; it does not change feedback or current selection.

Migration 0047 changes only PostgreSQL guards (SQLite DDL remains compatible). A cancelled reference round may continue via
an independent `single_revision` round only when its first image pointer binds the accepted revision, exact snapshot/hash,
source composite, original confirmed prompt and revision version. Initial generation confirmation remains unchanged. Do not
rewrite old snapshots or weaken initial admission to implement continuation.

The focused reference-revision tests cover late/stale selection, source restoration, V1→V3 with V2 still current, cancelled
continuation, optional originals and actual Images SDK multipart order/one request on success and unknown failure. Registered
PG/Redis checks additionally cover selection races, exact-key admission replay, migration history hashes and real delivery.

For both preparation and exact-version review, include cancelled operations with pending or unknown real calls in
the existing scoped risk query. Recheck at admission under the root lock, including earlier calls on retry.

## S8 immutable exact-version reviews

`result_review` uses the existing text Operation/Attempt/Outbox and per-composite mutex. Its inputs resolve the selected
composite's actual image operation, selected original evidence, accepted prompt/copy and requested dimensions. Later slot
draft edits never replace those values. An explicitly requested original target is design evidence only. Always include
the selected composite's actual hash-verified bytes; never silently omit originals to satisfy provider limits.

`slot_text_result_review_v2` requires all six categories and pass/issue/unverifiable observations with visible location,
short evidence and suggestions. The model cannot provide file facts. Decode verified composite bytes outside the admission
transaction, attach deterministic dimensions/format/bytes and compare the accepted specification. Freeze these facts and
rules with the operation; dispatch rechecks image hashes. Materialization verifies exact composite ID and appends an
immutable report. Legacy v1 rules/reports remain readable and do not acquire fabricated file facts.

Review status and paginated history are scoped to root/context/item/composite; reads never call providers. Missing text
configuration/capabilities yield an actionable review error without hiding history/download/revision. Reuse existing
idempotent receipts, explicit retry, cancellation, unknown wait and zero-model recovery. A recheck creates a new report;
neither completion nor issue selection adopts, modifies or generates an image. No S8 migration is needed (0047 retained).

## S10 protocol compatibility and delivery

`uses_workflow_protocol` identifies workflow text tasks and image/local operations whose frozen `workflow_mode` is
`reference_guided`. The Outbox publisher uses `image-set-workflow-v1` for all of them; planned work retains
`image-sets-v1`. The pinned 0045 worker rejects the new protocol before a database claim. The current worker also accepts
legacy `image-sets-v1` reference image messages already admitted in S6–S9, but never text tasks under that old protocol.
Keep environment, release and schema checks in both cases. Do not update saved snapshots to change transport versions.

Deploy 0046/0047 migrations before compatible API/worker/publisher/scanner, with the reference feature initially off.
Disabling new admission must still replay accepted receipts and permit accepted execution, reads/downloads, cancellation
and zero-model recovery. Binary rollback to S9 requires quiescence: it cannot consume S10 reference-image protocol messages.
Keep schema, unknown provenance and referenced files; never restore an older database over accepted work.

`test_image_set_workflow_delivery_compatibility.py` covers first image and revision under both accepted transport tags.
The PostgreSQL/Redis rollout regression executes the pinned old worker guard, then drains newly admitted image/text/local
work with the feature disabled, verifies exact receipt replay and downloads, and checks model-call counts.
Operational sequence and evidence limits are in `docs/image-sets/REFERENCE_WORKFLOW.md`.

Reviewed prompt resources are verified by byte hashes at runtime. Keep their Git attributes at `text eol=lf` so Windows
`core.autocrlf=true` checkouts cannot invalidate the package manifest. Validate checkout bytes as well as working-tree bytes.
