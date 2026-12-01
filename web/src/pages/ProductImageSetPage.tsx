import { FeatureUnavailable } from "../components/FeatureUnavailable";
import { PageHeader } from "../components/PageHeader";
import { useI18n } from "../lib/preferences";

export function ProductImageSetPage() {
  const { t } = useI18n();

  return (
    <div style={{ display: "flex", flexDirection: "column", minHeight: "100vh" }}>
      <PageHeader breadcrumbs={t("nav.productImages")} />
      <FeatureUnavailable title={t("productImages.unavailable")} description={t("productImages.description")} />
    </div>
  );
}
