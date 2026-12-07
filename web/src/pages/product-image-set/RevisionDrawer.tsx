import { useState } from "react";
import { Alert, Button, Checkbox, Drawer, Flex, Form, Image, Input, Modal, Tag, Typography } from "antd";
import { api } from "../../lib/api";
import { executionErrorMessage } from "../../lib/executionErrors";
import { useI18n } from "../../lib/preferences";
import type { ImageSetRevisionDraft } from "../../lib/types";
import type { useImageSet } from "./useImageSet";
import { useImageSetRevision } from "./useImageSetRevision";

interface Props { state: ReturnType<typeof useImageSet>; draft: ImageSetRevisionDraft; onClose: () => void; onAccepted: (roundId: string) => void }
export function RevisionDrawer({ state, draft, onClose, onAccepted }: Props) {
  const { t } = useI18n();
  const editor = useImageSetRevision(state, draft, onAccepted);
  const [modal, context] = Modal.useModal();
  const [acknowledge, setAcknowledge] = useState(false);
  const source = editor.server.source_composite;
  const native = source.render_mode === "native";
  const diagnostics = Array.isArray(editor.server.preflight?.diagnostics) ? editor.server.preflight.diagnostics : [];
  return <Drawer open title={t(native ? "sets.native.revise" : "sets.revision.title")} size={760} onClose={onClose}
    styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }} footer={<Flex gap="small" justify="space-between" wrap>
      <Button onClick={onClose}>{t("sets.back")}</Button>
      <Button loading={state.busy} disabled={editor.disabled || editor.conflict || editor.capacityBlocked} onClick={editor.save}>{t("sets.revision.save")}</Button>
      <Button type="primary" disabled={editor.disabled || !editor.ready || editor.server.has_uncertain_request && !acknowledge} onClick={async () => {
        if (await modal.confirm({ title: t("sets.revision.confirmTitle"), content: t("sets.revision.confirmBody", { model: editor.server.model }),
          okText: t("sets.revision.confirm"), cancelText: t("sets.cancel") })) editor.confirm(acknowledge);
      }}>{t("sets.revision.confirm")}</Button>
    </Flex>}>
    {context}
    <Flex vertical gap="middle">
      <Alert type="info" showIcon title={t(native ? "sets.native.revisionHint" : "sets.revision.hint")} />
      {editor.server.creates_new_round && <Alert type="warning" showIcon title={t("sets.revision.cancelledHint")} />}
      {(editor.error || state.error) && <Alert type="error" showIcon title={editor.error || state.error} role="alert" />}
      {state.pending && <Alert type="warning" showIcon title={t("sets.pendingWrite")} description={
        <Button onClick={state.resolveWrite} loading={state.busy}>{t("sets.resolveWrite")}</Button>} />}
      {(editor.conflict || editor.damaged) && <Alert type="warning" showIcon title={t("sets.revision.conflict")} description={
        <Button disabled={state.pending || state.busy} onClick={async () => {
          if (await modal.confirm({ title: t("sets.revision.reloadTitle"), okText: t("sets.done"), cancelText: t("sets.cancel") })) editor.reload();
        }}>{t("sets.revision.reload")}</Button>} />}
      {editor.server.accepted_operation_id && <Alert type="success" showIcon title={t("sets.revision.saved")} />}
      <Flex gap="middle" align="start" wrap>
        <Flex vertical gap="small"><Typography.Text strong>{t("sets.revision.source")}</Typography.Text>
          <Image src={api.toApiUrl(source.preview_url)} width={220} alt={t("sets.revision.source")} preview={false} /></Flex>
        {!native && <Flex vertical gap="small"><Typography.Text strong>{t("sets.revision.base")}</Typography.Text>
          <Image src={api.toApiUrl(editor.server.source_base_url)} width={220} alt={t("sets.revision.base")} preview={false} /></Flex>}
      </Flex>
      <Flex gap="small" wrap><Tag>{t("sets.generation.version", { version: source.version_no })}</Tag>
        <Tag>{t(`sets.language.${source.language}`)}</Tag><Tag>{source.width} × {source.height}</Tag>
        <Tag>{editor.server.model}</Tag>{editor.server.is_mock && <Tag color="warning">{t("sets.generation.mock")}</Tag>}</Flex>
      {!native && <Typography.Paragraph style={{ whiteSpace: "pre-wrap", margin: 0 }}>{source.copy || t("sets.generation.copyEmpty")}</Typography.Paragraph>}
      {source.layout && <Typography.Text type="secondary">{t("sets.layout.fontSize")}：{source.layout.font_size} · {t("sets.layout.x")}：{source.layout.x} · {t("sets.layout.y")}：{source.layout.y}</Typography.Text>}
      <Form layout="vertical">
        {native && <Form.Item label={`${t("sets.copy")} · ${t(`sets.language.${source.language}`)}`} htmlFor="image-revision-copy">
          <Input.TextArea id="image-revision-copy" value={editor.input.copy ?? ""} disabled={editor.disabled}
            autoSize={{ minRows: 3, maxRows: 10 }} onChange={(event) => editor.change({ ...editor.input, copy: event.target.value })} />
        </Form.Item>}
        <Form.Item label={t("sets.revision.prompt")} htmlFor="image-revision-prompt">
          <Input.TextArea id="image-revision-prompt" value={editor.input.prompt} disabled={editor.disabled}
            autoSize={{ minRows: 4, maxRows: 10 }} onChange={(event) => editor.change({ ...editor.input, prompt: event.target.value })} />
        </Form.Item>
        <fieldset style={{ border: 0, padding: 0 }} disabled={editor.disabled}>
          <legend>{t("sets.revision.originals")}</legend>
          <Typography.Paragraph>{t("sets.revision.capacity", { count: editor.input.selected_asset_ids.length + 1, max: editor.server.input_max_count })}</Typography.Paragraph>
          <Flex gap="middle" wrap>{editor.server.assets.map((asset) => <Flex key={asset.id} vertical gap="small" style={{ width: 160 }}>
            <Image src={api.toApiUrl(asset.preview_url)} width={100} height={100} style={{ objectFit: "contain" }} preview={false} alt={asset.name} />
            <Checkbox disabled={asset.primary || editor.disabled} checked={editor.input.selected_asset_ids.includes(asset.id)} onChange={(event) => {
              const selected = new Set(editor.input.selected_asset_ids);
              if (event.target.checked) selected.add(asset.id); else selected.delete(asset.id);
              editor.change({ ...editor.input, selected_asset_ids: editor.server.assets.filter((entry) => selected.has(entry.id)).map((entry) => entry.id) });
            }}>{asset.primary ? t("sets.revision.primary") : asset.name}</Checkbox>
          </Flex>)}</Flex>
        </fieldset>
      </Form>
      {editor.capacityBlocked && <Alert type="warning" showIcon title={t("sets.revision.capacityBlocked")} />}
      {editor.server.preflight && !editor.dirty && <Alert type={editor.server.preflight.ready === true ? "success" : "warning"}
        showIcon title={t(editor.server.preflight.ready === true
          ? native ? "sets.native.revisionReady" : "sets.revision.ready" : "sets.revision.failed")}
        description={diagnostics.map((value, index) => <div key={index}>{value && typeof value === "object" && "code" in value
          ? executionErrorMessage(new Error(String(value.code)), t) : t("sets.revision.failed")}</div>)} />}
      {editor.server.has_uncertain_request && <Checkbox checked={acknowledge} disabled={editor.disabled}
        onChange={(event) => setAcknowledge(event.target.checked)}>{t("sets.revision.acknowledge")}</Checkbox>}
    </Flex>
  </Drawer>;
}
