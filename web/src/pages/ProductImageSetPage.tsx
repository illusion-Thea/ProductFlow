import { useEffect, useRef, useState } from "react";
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
import { addDemoVersion, buildPlans, createDraft, totalCount, updateFeedback, validCounts, validImage,
  type Draft, type Group, type Info, type LocalImage, type Plan, type ResultItem } from "./product-image-set/model";
import "./product-image-set/productImageSet.css";

export function ProductImageSetPage() {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const [draft, setDraft] = useState(createDraft);
  const [images, setImages] = useState<LocalImage[]>([]);
  const urls = useRef(new Set<string>());
  const [error, setError] = useState("");
  const [sizeGroup, setSizeGroup] = useState<Group | null>(null);
  const [infoDraft, setInfoDraft] = useState<Info | null>(null);
  const [planOpen, setPlanOpen] = useState(false);
  const [plansByLanguage, setPlansByLanguage] = useState<Partial<Record<Draft["language"], Record<string, Plan>>>>({});
  const [demo, setDemo] = useState(false);
  const [results, setResults] = useState<ResultItem[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [associationOpen, setAssociationOpen] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [editDrafts, setEditDrafts] = useState<Record<string, EditDraft>>({});
  const [resetOpen, setResetOpen] = useState(false);
  const count = totalCount(draft);
  const plans = buildPlans(draft, plansByLanguage[draft.language] ?? {});
  const editing = results.find((item) => item.id === editId);
  const editVersion = editing?.versions.find((version) => version.id === editing.selected);
  const editKey = `${editId}:${editVersion?.id}`;
  const editDraft = editDrafts[editKey] ?? editVersion;

  useEffect(() => {
    const allocated = urls.current;
    return () => { allocated.forEach((url) => URL.revokeObjectURL(url)); allocated.clear(); };
  }, []);

  function release(image: LocalImage) { URL.revokeObjectURL(image.url); urls.current.delete(image.url); }
  function acceptFiles(files: File[], replace?: string) {
    const invalid = files.find((file) => !validImage(file));
    if (invalid) { setError(t("sets.fileInvalid", { name: invalid.name })); return; }
    const capacity = replace ? 1 : 6 - images.length;
    setError(files.length > capacity ? t("sets.fileLimit") : "");
    const additions = files.slice(0, capacity).map((file) => {
      const url = URL.createObjectURL(file); urls.current.add(url);
      return { id: crypto.randomUUID(), file, url };
    });
    if (replace && additions[0]) {
      const previous = images.find((image) => image.id === replace);
      if (previous) release(previous);
      setImages(images.map((image) => image.id === replace ? additions[0] : image));
    } else setImages([...images, ...additions]);
  }
  function changeDraft(next: Draft) {
    if (!validCounts(next)) { setError(t("sets.limit")); return; }
    setError(""); setDraft(next);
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
    images.forEach(release); setImages([]); setDraft(createDraft()); setPlansByLanguage({});
    setError(""); setResetOpen(false); setDemo(false); setResults([]); setEditDrafts({});
  }

  return <div className="set-page" style={{ background: token.colorBgLayout, color: token.colorText }}>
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
          <ConfigurationPanel draft={draft} images={images} onDraft={changeDraft} onFiles={acceptFiles}
            onRemove={(id) => { const image = images.find((entry) => entry.id === id); if (image) release(image); setImages(images.filter((entry) => entry.id !== id)); }}
            onSize={setSizeGroup} onExpand={() => setInfoDraft({ ...draft.info })} />
        </div>
        <div className="set-config-footer" style={{ borderTop: `1px solid ${token.colorBorderSecondary}`, background: token.colorBgContainer }}>
          {error && <Alert type="error" showIcon title={error} role="alert" closable={{ onClose: () => setError("") }} style={{ marginBottom: token.marginSM }} />}
          <Flex justify="space-between" align="center" style={{ marginBottom: token.marginSM }}>
            <Typography.Text strong aria-live="polite">{t("sets.selected", { count })}</Typography.Text>
            <Button type="text" size="small" icon={<Plus size={14} aria-hidden />} onClick={() => setResetOpen(true)}>{t("sets.newSet")}</Button>
          </Flex>
          <Tooltip title={!count ? t("sets.noSelection") : !images.length ? t("sets.needImage") : undefined}>
            <span><Button type="primary" size="large" block disabled={!count || !images.length}
              icon={<ArrowRight size={16} aria-hidden />} onClick={() => setPlanOpen(true)}>{t("sets.previewPlan")}</Button></span>
          </Tooltip>
        </div>
      </aside>
      <ResultsPanel demo={demo} items={results} hasImages={images.length > 0}
        onDemo={toggleDemo} onHistory={() => setHistoryOpen(true)} onAssociate={() => setAssociationOpen(true)}
        onEdit={setEditId} onVersion={selectVersion}
        onFeedback={(id, feedback) => setResults((current) => current.map((item) => item.id === id ? updateFeedback(item, feedback) : item))} />
    </div>
    {sizeGroup && <SizeDialog group={sizeGroup} value={draft.sizes[sizeGroup]} onClose={() => setSizeGroup(null)}
      onSave={(size) => { setDraft({ ...draft, sizes: { ...draft.sizes, [sizeGroup]: size } }); setSizeGroup(null); }} />}
    <Drawer open={infoDraft !== null} title={t("sets.info")} size={620} onClose={() => setInfoDraft(null)}
      styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}
      footer={<Flex justify="space-between"><Button onClick={() => setInfoDraft(null)}>{t("sets.cancel")}</Button>
        <Button type="primary" onClick={() => { if (infoDraft) setDraft({ ...draft, info: infoDraft }); setInfoDraft(null); }}>{t("sets.done")}</Button></Flex>}>
      <Typography.Paragraph type="secondary">{t("sets.unknown")}</Typography.Paragraph>
      {infoDraft && <InformationFields idPrefix="set-info-expanded" value={infoDraft} onChange={setInfoDraft} />}
    </Drawer>
    <PlanDrawer open={planOpen} draft={draft} plans={plans} onClose={() => setPlanOpen(false)} onChange={(plan) =>
      setPlansByLanguage((current) => ({ ...current, [draft.language]: { ...current[draft.language], [plan.id]: plan } }))} />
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
  </div>;
}
