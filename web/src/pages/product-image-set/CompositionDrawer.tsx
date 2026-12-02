import { Alert, Button, Drawer, Flex, Form, Input, Modal, Typography } from "antd";
import { api } from "../../lib/api";
import { executionErrorMessage } from "../../lib/executionErrors";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetCompositionDraft } from "../../lib/types";
import { OverlayLayoutFields } from "./OverlayLayoutFields";
import { OverlayPreview } from "./OverlayPreview";
import { useImageSetComposition } from "./useImageSetComposition";
import type { useImageSet } from "./useImageSet";

interface Props {
  state: ReturnType<typeof useImageSet>; draft: ImageSetCompositionDraft; composite: ImageSetComposite;
  onClose: () => void; onAccepted: () => void;
}
export function CompositionDrawer({ state, draft, composite, onClose, onAccepted }: Props) {
  const { t } = useI18n();
  const editor = useImageSetComposition(state, draft, onAccepted);
  const [modal, context] = Modal.useModal();
  const diagnostics = Array.isArray(editor.server.preflight?.diagnostics) ? editor.server.preflight.diagnostics : [];
  return <Drawer open title={t("sets.composition.title")} size={780} onClose={onClose}
    styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }} footer={<Flex gap="small" justify="space-between" wrap>
      <Button onClick={onClose}>{t("sets.back")}</Button>
      <Button disabled={editor.disabled || editor.conflict} onClick={editor.save} loading={state.busy}>{t("sets.composition.save")}</Button>
      <Button type="primary" disabled={editor.disabled || !editor.ready} onClick={editor.confirm}>{t("sets.composition.confirm")}</Button>
    </Flex>}>
    {context}
    <Flex vertical gap="middle">
      <Alert type="info" showIcon title={t("sets.composition.hint")} />
      <Typography.Text strong>{t(`sets.language.${editor.server.language}`)} · {t("sets.generation.version", { version: composite.version_no })}</Typography.Text>
      {(editor.error || state.error) && <Alert type="error" showIcon title={editor.error || state.error} role="alert" />}
      {state.pending && <Alert type="warning" showIcon title={t("sets.pendingWrite")} description={
        <Button onClick={state.resolveWrite} loading={state.busy}>{t("sets.resolveWrite")}</Button>} />}
      {(editor.conflict || editor.damaged) && <Alert type="warning" showIcon title={t("sets.composition.conflict")} description={
        <Button disabled={state.pending || state.busy} onClick={async () => {
          if (await modal.confirm({ title: t("sets.composition.reloadTitle"), okText: t("sets.done"), cancelText: t("sets.cancel") })) editor.reload();
        }}>{t("sets.composition.reload")}</Button>} />}
      {editor.server.accepted_operation_id && <Alert type="success" showIcon title={t("sets.composition.saved")} />}
      <OverlayPreview src={editor.preview ?? api.toApiUrl(composite.preview_url)} width={composite.width} height={composite.height}
        value={editor.input.layout} disabled={editor.disabled} onChange={(layout) => editor.change({ ...editor.input, layout })} />
      {editor.stalePreview && <Typography.Text type="warning">{t("sets.composition.previewStale")}</Typography.Text>}
      <Button loading={editor.previewing} disabled={editor.disabled || editor.conflict} onClick={editor.previewNow}>{t("sets.composition.preview")}</Button>
      <Form layout="vertical">
        <Form.Item label={t("sets.copy")} htmlFor="composition-copy">
          <Input.TextArea id="composition-copy" value={editor.input.copy} disabled={editor.disabled}
            autoSize={{ minRows: 2, maxRows: 8 }} maxLength={10000}
            onChange={(event) => editor.change({ ...editor.input, copy: event.target.value })} />
        </Form.Item>
        <OverlayLayoutFields idPrefix="composition-layout" value={editor.input.layout} width={composite.width} height={composite.height}
          disabled={editor.disabled} onChange={(layout) => editor.change({ ...editor.input, layout })} />
      </Form>
      {editor.server.preflight && !editor.dirty && <Alert type={editor.server.preflight.ready === true ? "success" : "warning"}
        showIcon title={t(editor.server.preflight.ready === true ? "sets.composition.ready" : "sets.composition.failed")}
        description={diagnostics.map((value, index) => <div key={index}>{value && typeof value === "object" && "code" in value
          ? executionErrorMessage(new Error(String(value.code)), t) : t("sets.composition.failed")}</div>)} />}
    </Flex>
  </Drawer>;
}
