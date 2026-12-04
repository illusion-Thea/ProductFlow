import { Card, Checkbox, Flex, Tag, Typography, theme } from "antd";
import { Eye, Tag as TagIcon } from "lucide-react";
import type { CSSProperties } from "react";

import { GalleryImage } from "../../components/GalleryImage";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { GalleryEntry } from "../../lib/types";
import { galleryEntrySizeLabel } from "./helpers";

export function GalleryCard({ entry, selected, selectionDisabled, onSelect, onPreview }: {
  entry: GalleryEntry; selected: boolean; selectionDisabled: boolean; onSelect: () => void; onPreview: () => void;
}) {
  const { locale, t } = useI18n();
  const { token } = theme.useToken();
  const caption = entry.prompt?.trim() || entry.image.original_filename;
  return <Card className="gallery-card" styles={{ body: { padding: token.paddingSM } }}
    style={{ overflow: "hidden", borderColor: selected ? token.colorPrimary : undefined,
      "--gallery-focus-color": token.colorPrimary } as CSSProperties}
    cover={<div className="gallery-card-image">
      <button type="button" className="gallery-card-preview" aria-label={t("gallery.openImage", { name: caption })} onClick={onPreview}>
        <GalleryImage src={api.toApiUrl(entry.image.thumbnail_url)} alt={caption} />
        <Flex className="gallery-card-hint" align="center" gap="small" aria-hidden
          style={{ background: token.colorBgSpotlight, color: token.colorTextLightSolid, borderRadius: token.borderRadius,
            padding: `${token.paddingXS}px ${token.paddingSM}px` }}><Eye size={16} />{t("gallery.viewImage")}</Flex>
      </button>
      <div className="gallery-card-checkbox" style={{ background: token.colorBgContainer, borderRadius: token.borderRadiusSM }}>
        <Checkbox checked={selected} disabled={selectionDisabled} onChange={onSelect}
          aria-label={t("gallery.selectImage", { name: entry.image.original_filename })} />
      </div>
    </div>}>
    <Flex align="center" justify="space-between" gap="small" style={{ marginBottom: token.marginXS }}>
      <Tag color={entry.sku ? "blue" : undefined} icon={entry.sku ? <TagIcon size={12} /> : undefined}
        style={{ margin: 0, maxWidth: "100%", whiteSpace: "normal", overflowWrap: "anywhere" }}>{entry.sku ?? t("gallery.unassigned")}</Tag>
    </Flex>
    <Typography.Paragraph ellipsis={{ rows: 1, tooltip: caption }} style={{ marginBottom: token.marginXXS }}>{caption}</Typography.Paragraph>
    <Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{galleryEntrySizeLabel(entry, locale)}</Typography.Text>
  </Card>;
}
