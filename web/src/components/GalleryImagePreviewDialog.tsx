import { Button, Descriptions, Divider, Flex, Modal, Typography, theme } from "antd";
import { Download } from "lucide-react";
import { useState, type ReactNode } from "react";

import { api } from "../lib/api";
import { GalleryImage } from "./GalleryImage";

export interface GalleryPreviewMetadataRow {
  label: string;
  value: string;
}

interface GalleryImagePreviewDialogProps {
  ariaLabel: string;
  imageUrl: string;
  imageAlt: string;
  title: string;
  subtitle?: string;
  body: ReactNode;
  metadataRows?: GalleryPreviewMetadataRow[];
  providerNotes?: string[];
  providerNotesTitle: string;
  downloadUrl: string;
  downloadLabel: string;
  closeLabel: string;
  onClose: () => void;
  extraActions?: ReactNode;
}

export function GalleryImagePreviewDialog({
  ariaLabel, imageUrl, imageAlt, title, subtitle, body, metadataRows = [], providerNotes = [],
  providerNotesTitle, downloadUrl, downloadLabel, closeLabel, onClose, extraActions,
}: GalleryImagePreviewDialogProps) {
  const { token } = theme.useToken();
  const [open, setOpen] = useState(true);

  return (
    <Modal open={open} centered title={ariaLabel} onCancel={() => setOpen(false)} afterClose={onClose} footer={null}
      width="min(1440px, calc(100vw - 48px))"
      closable={{ "aria-label": closeLabel }}>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(280px, 340px)",
        gap: token.marginLG, height: "min(760px, calc(100vh - 160px))", minHeight: 0 }}>
        <div style={{ minWidth: 0, minHeight: 0, background: token.colorBgLayout, borderRadius: token.borderRadius }}>
          <GalleryImage src={imageUrl} alt={imageAlt} loading="eager" />
        </div>
        <Flex vertical gap="middle" style={{ minWidth: 0, minHeight: 0 }}>
          <div style={{ flex: 1, minHeight: 0, overflowY: "auto", overflowWrap: "anywhere" }}>
            <Typography.Title level={5} style={{ marginTop: 0 }}>{title}</Typography.Title>
            {subtitle && <Typography.Paragraph type="secondary" style={{ fontSize: token.fontSizeSM }}>{subtitle}</Typography.Paragraph>}
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{body}</Typography.Paragraph>
            {metadataRows.length > 0 && <>
              <Divider />
              <Descriptions size="small" column={1} layout="vertical"
                items={metadataRows.map((row) => ({ key: row.label, label: row.label, children: row.value }))} />
            </>}
            {providerNotes.length > 0 && <>
              <Divider />
              <Typography.Title level={5}>{providerNotesTitle}</Typography.Title>
              <ul style={{ paddingInlineStart: token.paddingLG }}>
                {providerNotes.map((note, index) => <li key={index}>
                  <Typography.Text type="secondary">{note}</Typography.Text>
                </li>)}
              </ul>
            </>}
          </div>
          <Button type="primary" block icon={<Download size={16} />} href={api.toApiUrl(downloadUrl)}
            target="_blank" rel="noreferrer">{downloadLabel}</Button>
          {extraActions}
        </Flex>
      </div>
    </Modal>
  );
}
