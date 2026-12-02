import { useState } from "react";
import { Alert, Button, Drawer, Flex, Modal, Tag, Tooltip, Typography, theme } from "antd";
import { ArrowRight, Plus } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { useI18n } from "../lib/preferences";
import { ConfigurationPanel, InformationFields } from "./product-image-set/ConfigurationPanel";
import { SizeDialog } from "./product-image-set/SizeDialog";
import { PlanDrawer } from "./product-image-set/PlanDrawer";
import { ResultsPanel } from "./product-image-set/ResultsPanel";
import { AssociationDialog, EditDrawer, HistoryDrawer, type EditDraft } from "./product-image-set/ResultDrawers";
import { createDemoResults } from "./product-image-set/demo";
import { addDemoVersion, totalCount, updateFeedback,
  type Group, type Info, type ResultItem } from "./product-image-set/model";
import { ImageSetAccess } from "./product-image-set/ImageSetAccess";
import { useImageSet } from "./product-image-set/useImageSet";
import { SavedSets } from "./product-image-set/SavedSets";
import { AnalysisHistory } from "./product-image-set/AnalysisHistory";
import { PlanHistory } from "./product-image-set/PlanHistory";
import { useImageSetPlans } from "./product-image-set/useImageSetPlans";
import { useImageSetGeneration } from "./product-image-set/useImageSetGeneration";
import { GenerationPanel } from "./product-image-set/GenerationPanel";
import "./product-image-set/productImageSet.css";

export function ProductImageSetPage() {
  return <ImageSetAccess><ImageSetWorkbench /></ImageSetAccess>;
}

function ImageSetWorkbench() {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const state = useImageSet();
  const planning = useImageSetPlans(state);
  const generation = useImageSetGeneration(state);
  const { draft, images, error, setError, changeDraft } = state;
  const disabled = state.busy || state.locked || !state.loaded;
  const [modal, modalContext] = Modal.useModal();
  const [savedOpen, setSavedOpen] = useState(false);
  const [analysisHistoryOpen, setAnalysisHistoryOpen] = useState(false);
  const [sizeGroup, setSizeGroup] = useState<Group | null>(null);
  const [infoDraft, setInfoDraft] = useState<Info | null>(null);
  const [planOpen, setPlanOpen] = useState(false);
  const [planHistoryOpen, setPlanHistoryOpen] = useState(false);
  const [demo, setDemo] = useState(false);
  const [results, setResults] = useState<ResultItem[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [associationOpen, setAssociationOpen] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [editDrafts, setEditDrafts] = useState<Record<string, EditDraft>>({});
  const [resetOpen, setResetOpen] = useState(false);
  const count = totalCount(draft);
  const planningOperation = state.status?.operation?.text_task === "planning";
  const editing = results.find((item) => item.id === editId);
  const editVersion = editing?.versions.find((version) => version.id === editing.selected);
  const editKey = `${editId}:${editVersion?.id}`;
  const editDraft = editDrafts[editKey] ?? editVersion;

  async function confirmDiscard() {
    return (!state.dirty && !planning.dirty) || await modal.confirm({ title: t("sets.discardDraftTitle"), content: t("sets.discardDraftBody"),
      okText: t("sets.done"), cancelText: t("sets.cancel") });
  }
  async function analyze() {
    const acknowledge = Boolean(state.status?.has_uncertain_request);
    if (acknowledge && !await modal.confirm({ title: t("sets.duplicateTitle"), content: t("sets.duplicateBody"),
      okText: t("sets.duplicateConfirm"), cancelText: t("sets.cancel") })) return;
    state.analyze(acknowledge);
  }
  async function plan() {
    const acknowledge = Boolean(state.status?.has_uncertain_request);
    if (acknowledge && !await modal.confirm({ title: t("sets.planDuplicateTitle"), content: t("sets.planDuplicateBody"),
      okText: t("sets.planDuplicateConfirm"), cancelText: t("sets.cancel") })) return;
    planning.generate(acknowledge);
  }
  async function reloadPlan() {
    if (await modal.confirm({ title: t("sets.discardDraftTitle"), content: t("sets.discardDraftBody"),
      okText: t("sets.reloadPlan"), cancelText: t("sets.cancel") })) planning.reload();
  }
  async function generateImages() {
    if (!generation.canStart || planning.blocked) return;
    const acknowledge = Boolean(state.status?.has_uncertain_request);
    if (!await modal.confirm({ title: t("sets.generation.confirmTitle"),
      content: <>{t("sets.generation.confirmBody", { count: planning.plans.length, language: t(`sets.language.${draft.language}`) })}
        {acknowledge && <p>{t("sets.generation.unknownRetry")}</p>}</>,
      okText: t("sets.generation.confirm"), cancelText: t("sets.cancel") })) return;
    planning.forGeneration(async (record, planId) => {
      await generation.start(record, planId, acknowledge);
      setDemo(false); setPlanOpen(false);
    });
  }
  function toggleDemo() {
    if (!demo && !results.length) setResults(createDemoResults(t, {
      background: token.colorFillAlter, border: token.colorBorder, text: token.colorTextSecondary,
    }));
    setDemo(!demo);
  }
  function selectVersion(id: string, selected: number) {
    setResults((current) => current.map((item) => item.id === id ? { ...item, selected } : item));
  }
  function reset() {
    planning.discard(); state.selectSet(null); setPlanOpen(false); setPlanHistoryOpen(false);
    setError(""); setResetOpen(false); setDemo(false); setResults([]); setEditDrafts({});
  }

  return <div className="set-page" style={{ background: token.colorBgLayout, color: token.colorText }}>
    {modalContext}
    <PageHeader breadcrumbs={t("sets.title")} />
    <div className="set-workspace">
      <aside className="set-config" aria-label={t("sets.title")} style={{ background: token.colorBgContainer,
        borderInlineEnd: `${token.lineWidth}px solid ${token.colorBorderSecondary}` }}>
        <div className="set-config-scroll">
          <Flex align="center" justify="space-between" gap="small" style={{ marginBottom: token.marginSM }}>
            <Typography.Title level={4} style={{ margin: 0 }}>{t("sets.title")}</Typography.Title><Tag>{t("sets.previewMode")}</Tag>
          </Flex>
          <Typography.Paragraph type="secondary">{t("sets.subtitle")}</Typography.Paragraph>
          <Alert type="info" showIcon title={t("sets.previewNotice")} style={{ marginBottom: token.marginLG }} />
          <Flex vertical gap="small" style={{ marginBottom: token.marginLG }}>
            <Flex gap="small" wrap>
              <Button onClick={() => setSavedOpen(true)} disabled={state.busy || state.pending}>{t("sets.savedSets")}</Button>
              <Button onClick={state.save} loading={state.busy} disabled={state.locked || state.pending || !state.loaded}>{t("sets.save")}</Button>
              <Button onClick={state.refresh} disabled={!state.id || state.busy}>{t("sets.refresh")}</Button>
            </Flex>
            {state.dirty && <Typography.Text type="secondary">{t("sets.unsaved")}</Typography.Text>}
            {state.notice && <Alert type="success" showIcon title={state.notice} />}
            {state.pending && <Alert type="warning" showIcon title={t("sets.pendingWrite")}
              description={<Button loading={state.busy} onClick={state.resolveWrite}>{t("sets.resolveWrite")}</Button>} />}
            {state.recoveredId && <Typography.Link href={`/product-images?set=${state.recoveredId}`} target="_blank" rel="noreferrer">
              {t("sets.recoveredSet")}</Typography.Link>}
            {state.conflict && <Alert type="warning" showIcon title={t("sets.conflict")}
              description={<Button disabled={state.busy} onClick={async () => { if (await confirmDiscard()) state.reloadDraft(); }}>{t("sets.reloadDraft")}</Button>} />}
            {state.status?.operation && <>
              <Alert type={state.status.operation.error ? "warning" : "info"} showIcon
                title={t(`sets.${planningOperation ? "planning" : "analysis"}.${state.status.operation.cancel_requested ? "cancelled" : state.status.operation.state}`)}
                description={state.status.operation.error} />
              {state.status.operation.is_mock && <Typography.Text type="secondary">{t(planningOperation ? "sets.planningMock" : "sets.analysisMock")}</Typography.Text>}
              {state.status.operation.cost_state === "unconfirmed" && <Typography.Text type="warning">{t("sets.costUnknown")}</Typography.Text>}
            </>}
            {state.locked && <>
              <Typography.Text>{t(planningOperation ? "sets.planningLocked" : "sets.analysisLocked")}</Typography.Text>
              <Button disabled={state.busy || state.pending} onClick={() => state.action("cancel")}>{t(planningOperation ? "sets.cancelPlanning" : "sets.cancelAnalysis")}</Button>
            </>}
            {state.status?.operation?.state === "awaiting_local_decision" && <Flex gap="small" wrap>
              <Button disabled={state.busy || state.pending} onClick={() => state.action("resume-local")}>{t("sets.resumeLocal")}</Button>
              <Button disabled={state.busy || state.pending} onClick={() => state.action("end-local")}>{t("sets.endLocal")}</Button>
            </Flex>}
            <Button disabled={!state.id} onClick={() => setAnalysisHistoryOpen(true)}>{t("sets.analysisHistory")}</Button>
          </Flex>
          <ConfigurationPanel draft={draft} images={images} onDraft={changeDraft}
            disabled={disabled} analysisDisabled={state.pending || state.conflict} onAnalyze={() => void analyze()}
            uploadKey={state.id ?? "draft"} uploadProps={{ onFiles: state.uploadFiles, onRemove: state.removeAsset,
              disabled: disabled || state.pending || state.conflict, disabledReason: state.uploadDisabledReason,
              busy: state.busy, request: state.uploadRequest, onRetry: state.retryUpload, onDiscard: state.discardUpload,
              onResolve: state.resolveWrite, onClear: state.clearAssets, clearing: state.clearing,
              maxAssets: state.runtime?.image_set_max_assets, maxPixels: state.runtime?.image_set_upload_max_pixels }}
            infoMaxLength={state.runtime?.image_set_info_max_length}
            onSize={setSizeGroup} onExpand={() => setInfoDraft({ ...draft.info })} />
        </div>
        <div className="set-config-footer" style={{ borderTop: `1px solid ${token.colorBorderSecondary}`, background: token.colorBgContainer }}>
          {error && <Alert type="error" showIcon title={error} role="alert" closable={{ onClose: () => setError("") }} style={{ marginBottom: token.marginSM }} />}
          <Flex justify="space-between" align="center" style={{ marginBottom: token.marginSM }}>
            <Typography.Text strong aria-live="polite">{t("sets.selected", { count })}</Typography.Text>
            <Button type="text" size="small" disabled={state.busy || state.pending} icon={<Plus size={14} aria-hidden />} onClick={() => setResetOpen(true)}>{t("sets.newSet")}</Button>
          </Flex>
          <Tooltip title={!count ? t("sets.noSelection") : !images.length ? t("sets.needImage") : undefined}>
            <span><Button type="primary" size="large" block disabled={!count || !images.length}
              icon={<ArrowRight size={16} aria-hidden />} onClick={() => setPlanOpen(true)}>{t("sets.previewPlan")}</Button></span>
          </Tooltip>
        </div>
      </aside>
      {demo ? <ResultsPanel demo={demo} items={results} hasImages={images.length > 0}
        onDemo={toggleDemo} onHistory={() => setHistoryOpen(true)} onAssociate={() => setAssociationOpen(true)}
        onEdit={setEditId} onVersion={selectVersion}
        onFeedback={(id, feedback) => setResults((current) => current.map((item) => item.id === id ? updateFeedback(item, feedback) : item))} />
        : <GenerationPanel key={state.id ?? "draft"} state={state} generation={generation} onDemo={toggleDemo} />}
    </div>
    {sizeGroup && <SizeDialog group={sizeGroup} value={draft.sizes[sizeGroup]} onClose={() => setSizeGroup(null)}
      maxDimension={state.runtime?.image_generation_max_dimension} disabled={disabled}
      onSave={(size) => { changeDraft({ ...draft, sizes: { ...draft.sizes, [sizeGroup]: size } }); setSizeGroup(null); }} />}
    <Drawer open={infoDraft !== null} title={t("sets.info")} size={620} onClose={() => setInfoDraft(null)}
      styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}
      footer={<Flex justify="space-between"><Button onClick={() => setInfoDraft(null)}>{t("sets.cancel")}</Button>
        <Button type="primary" disabled={disabled} onClick={() => { if (infoDraft) changeDraft({ ...draft, info: infoDraft }); setInfoDraft(null); }}>{t("sets.done")}</Button></Flex>}>
      <Typography.Paragraph type="secondary">{t("sets.unknown")}</Typography.Paragraph>
      {infoDraft && <InformationFields idPrefix="set-info-expanded" value={infoDraft} disabled={disabled} onChange={setInfoDraft} />}
    </Drawer>
    <PlanDrawer open={planOpen} id={state.id} draft={draft} plans={planning.plans} loaded={planning.loaded}
      disabled={planning.disabled} blocked={planning.blocked} dirty={planning.dirty || state.dirty}
      stale={planning.stale} conflict={planning.conflict || planning.damaged} hasVersion={Boolean(planning.version)}
      error={planning.error || error} notice={planning.notice} busy={state.busy} pending={state.pending} active={state.locked}
      status={state.status} onClose={() => setPlanOpen(false)} onChange={planning.change} onSave={planning.save}
      onGenerate={() => void plan()} onCancel={() => state.action("cancel")} onReload={() => void reloadPlan()}
      onHistory={() => setPlanHistoryOpen(true)} onResolve={state.resolveWrite} onLayout={planning.changeLayout}
      onConfirm={() => void generateImages()} generationBlocked={!generation.canStart} />
    {planHistoryOpen && state.id && <PlanHistory id={state.id} language={draft.language} currentId={planning.version?.id}
      disabled={planning.blocked} dirty={planning.dirty || state.dirty} onSelect={planning.select}
      pending={state.pending} notice={planning.notice} error={planning.error || error} onResolve={state.resolveWrite}
      onClose={() => setPlanHistoryOpen(false)} />}
    <HistoryDrawer open={historyOpen} demo={demo} items={results} onClose={() => setHistoryOpen(false)} onVersion={selectVersion} />
    {associationOpen && <AssociationDialog onClose={() => setAssociationOpen(false)} />}
    {editing && editDraft && <EditDrawer item={editing} draft={editDraft} onClose={() => setEditId(null)}
      onChange={(next) => setEditDrafts({ ...editDrafts, [editKey]: next })} onSave={() => {
        setResults((current) => current.map((item) => item.id === editing.id ? addDemoVersion(item, editDraft.prompt, editDraft.copy) : item));
        setEditId(null);
      }} />}
    <Modal open={resetOpen} title={t("sets.resetTitle")} onCancel={() => setResetOpen(false)}
      onOk={reset} okText={t("sets.resetConfirm")} cancelText={t("sets.cancel")} okButtonProps={{ danger: true }}>
      <Typography.Paragraph>{t("sets.resetDescription")}</Typography.Paragraph>
    </Modal>
    {savedOpen && <SavedSets onClose={() => setSavedOpen(false)} onSelect={async (selected) => {
      if (await confirmDiscard()) { planning.discard(); state.selectSet(selected); setSavedOpen(false); setPlanOpen(false); }
    }} />}
    {analysisHistoryOpen && state.id && <AnalysisHistory id={state.id} currentId={state.server?.latest_analysis_id}
      onClose={() => setAnalysisHistoryOpen(false)} />}
  </div>;
}
