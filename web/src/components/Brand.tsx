import { useI18n } from "../lib/preferences";

interface BrandProps {
  compact?: boolean;
  size?: number;
}

export function Brand({ compact = false, size = 28 }: BrandProps) {
  const { t } = useI18n();

  return (
    <span role="img" aria-label={t("brand.name")}
      style={{ display: "inline-flex", alignItems: "center", gap: 12, lineHeight: 1, whiteSpace: "nowrap" }}>
      <img src="/xingbo-mark.svg" alt="" aria-hidden width={size} height={size} style={{ flexShrink: 0 }} />
      {!compact && <>
        <span aria-hidden style={{ height: size * 0.6, borderInlineStart: "1px solid currentColor", opacity: 0.18 }} />
        <span aria-hidden style={{ fontFamily: '"Songti SC", "SimSun", serif', fontSize: size * 0.6,
          fontWeight: 700, letterSpacing: "0.12em" }}>
          {t("brand.name")}
        </span>
      </>}
    </span>
  );
}
