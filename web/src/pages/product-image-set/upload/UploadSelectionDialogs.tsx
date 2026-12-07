import { Alert, Flex, Modal, Spin, Typography, theme } from "antd";
import { uploadT } from "./messages";
import { COMPRESSION_CONFIRM_BYTES, formatUploadBytes } from "./uploadSelection";

export function UploadSelectionDialogs({ files, blockedReason, processing, onConfirm, onCancel }: {
  files: readonly File[] | null;
  blockedReason?: string;
  processing: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const { token } = theme.useToken();
  return <>
    <Modal open={files !== null && !processing} title={uploadT("confirmCompression")} centered
      onOk={onConfirm} onCancel={onCancel} okText={uploadT("confirmUpload")} cancelText={uploadT("cancel")}
      okButtonProps={{ disabled: Boolean(blockedReason) }} destroyOnHidden>
      <Flex vertical gap="small">
        <Typography.Paragraph style={{ margin: 0 }}>{uploadT("compressionWarning")}</Typography.Paragraph>
        <ul style={{ margin: 0, paddingInlineStart: token.paddingMD, maxHeight: 160, overflow: "auto" }}>
          {files?.filter((file) => file.size > COMPRESSION_CONFIRM_BYTES).map((file, index) => <li key={`${index}-${file.name}`} style={{ overflowWrap: "anywhere" }}>
            {file.name}（{formatUploadBytes(file.size)}）
          </li>)}
        </ul>
        <Typography.Text type="secondary">{uploadT("confirmSelection", { count: files?.length ?? 0 })}</Typography.Text>
        {blockedReason && <Alert type="warning" showIcon role="status" title={blockedReason} />}
      </Flex>
    </Modal>
    <Modal open={processing} title={uploadT("processingTitle")} centered width={340}
      zIndex={token.zIndexPopupBase + 200} closable={false} keyboard={false} mask={{ closable: false }}
      footer={null} destroyOnHidden styles={{ title: { textAlign: "center" } }}>
      <Flex vertical gap="middle" align="center" role="status" style={{ paddingBlock: token.paddingSM }}>
        <Spin size="large" />
        <Typography.Text style={{ textAlign: "center" }}>{uploadT("processingWait")}</Typography.Text>
      </Flex>
    </Modal>
  </>;
}
