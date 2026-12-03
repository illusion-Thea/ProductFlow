import { Card, Flex, Typography, theme } from "antd";
import { Eye } from "lucide-react";
import type { CSSProperties } from "react";

import { GalleryImage } from "../../components/GalleryImage";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { GalleryEntry } from "../../lib/types";
import { galleryEntrySizeLabel } from "./helpers";

export function GalleryCard({ entry, onPreview }: { entry: GalleryEntry; onPreview: () => void }) {
  const { locale, t } = useI18n();
  const { token } = theme.useToken();
  const caption = entry.prompt?.trim() || entry.image.original_filename;

  return (
    <Card
      hoverable
      className="gallery-card"
      role="button"
      tabIndex={0}
      aria-label={t("gallery.openImage", { name: caption })}
      onClick={onPreview}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onPreview();
        }
      }}
      style={{ overflow: "hidden", "--gallery-focus-color": token.colorPrimary } as CSSProperties}
      styles={{ body: { padding: token.paddingSM } }}
      cover={
        <div className="gallery-card-image">
          <GalleryImage src={api.toApiUrl(entry.image.thumbnail_url)} alt={caption} />
          <Flex className="gallery-card-hint" align="center" gap="small" aria-hidden
            style={{ background: token.colorBgSpotlight, color: token.colorTextLightSolid,
              borderRadius: token.borderRadius, padding: `${token.paddingXS}px ${token.paddingSM}px` }}>
            <Eye size={16} />{t("gallery.viewImage")}
          </Flex>
        </div>
      }
    >
      <Typography.Paragraph ellipsis={{ rows: 1, tooltip: caption }} style={{ marginBottom: token.marginXXS }}>
        {caption}
      </Typography.Paragraph>
      <Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>
        {galleryEntrySizeLabel(entry, locale)}
      </Typography.Text>
    </Card>
  );
}
