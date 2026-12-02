import { Flex, Spin, Typography } from "antd";
import { ImageOff } from "lucide-react";
import { useState } from "react";

import { useI18n } from "../lib/preferences";

interface GalleryImageProps {
  src: string;
  alt: string;
  loading?: "lazy" | "eager";
}

// Key the state by URL so switching preview images resets loading/error feedback.
export function GalleryImage(props: GalleryImageProps) {
  return <ImageContent key={props.src} {...props} />;
}

function ImageContent({ src, alt, loading = "lazy" }: GalleryImageProps) {
  const { t } = useI18n();
  const [status, setStatus] = useState<"loading" | "loaded" | "error">("loading");

  return (
    <div style={{ position: "relative", width: "100%", height: "100%", minHeight: 0 }}>
      {status !== "loaded" && (
        <Flex vertical align="center" justify="center" gap="small" role="status"
          style={{ position: "absolute", inset: 0 }}>
          {status === "error" ? <>
            <ImageOff size={24} aria-hidden />
            <Typography.Text type="secondary">{t("gallery.imageFailed")}</Typography.Text>
          </> : <Spin aria-label={t("app.loading")} />}
        </Flex>
      )}
      {status !== "error" && <img
        src={src}
        alt={alt}
        loading={loading}
        decoding="async"
        onLoad={() => setStatus("loaded")}
        onError={() => setStatus("error")}
        style={{ width: "100%", height: "100%", objectFit: "contain", display: "block" }}
      />}
    </div>
  );
}
