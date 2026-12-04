import { Card, Flex, Typography, theme } from "antd";
import { ArrowRight, ChevronRight, Folder, Images } from "lucide-react";
import type { CSSProperties } from "react";

import { GalleryImage } from "../../components/GalleryImage";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import { formatGallerySavedAt, type GallerySkuGroup } from "./helpers";

export function GallerySkuCard({ group, onOpen }: { group: GallerySkuGroup; onOpen: () => void }) {
  const { t, locale } = useI18n();
  const { token } = theme.useToken();
  const cover = group.entries[0];
  return <Card hoverable className="gallery-sku-card" role="button" tabIndex={0}
    aria-label={t("gallery.openGroup", { sku: group.sku, count: group.entries.length })}
    onClick={onOpen} onKeyDown={event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onOpen(); } }}
    styles={{ body: { padding: 0 } }} style={{ overflow: "hidden", "--gallery-focus-color": token.colorPrimary } as CSSProperties}>
    <Flex align="center" justify="space-between" gap="small" style={{ padding: token.paddingSM }}>
      <Flex align="center" gap="small" style={{ minWidth: 0 }}><Folder size={16} color={token.colorTextSecondary} />
        <Typography.Text strong style={{ overflowWrap: "anywhere" }}>{group.sku}</Typography.Text></Flex><ChevronRight size={16} color={token.colorTextSecondary} />
    </Flex>
    <div className="gallery-card-image" style={{ background: token.colorFillAlter }}>
      <GalleryImage src={api.toApiUrl(cover.image.thumbnail_url)} alt={cover.prompt || cover.image.original_filename} />
      <Flex className="gallery-cover-count" align="center" gap={4} style={{ background: token.colorBgContainer, borderRadius: token.borderRadiusSM }}>
        <Images size={13} /><Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{t("gallery.imageCount", { count: group.entries.length })}</Typography.Text>
      </Flex>
    </div>
    <Flex gap={6} align="center" style={{ padding: `${token.paddingSM}px ${token.paddingSM}px 0` }} aria-hidden>
      {group.entries.slice(1, 4).map(entry => <div className="gallery-group-thumb" key={entry.id} style={{ borderColor: token.colorBorderSecondary, borderRadius: token.borderRadiusSM }}>
        <GalleryImage src={api.toApiUrl(entry.image.thumbnail_url)} alt="" />
      </div>)}
      {group.entries.length > 4 && <Typography.Text type="secondary">+{group.entries.length - 4}</Typography.Text>}
    </Flex>
    <Flex align="center" justify="space-between" gap="small" style={{ padding: token.paddingSM }}>
      <Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{t("gallery.latestSaved", { time: formatGallerySavedAt(cover.created_at, locale) })}</Typography.Text><ArrowRight size={16} color={token.colorTextSecondary} />
    </Flex>
  </Card>;
}
