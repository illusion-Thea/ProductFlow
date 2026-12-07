import { Flex, Spin, theme } from "antd";

import { useI18n } from "../lib/preferences";

export function AppLoading() {
  const { t } = useI18n();
  const { token } = theme.useToken();

  return (
    <Flex align="center" justify="center" gap="small" role="status"
      style={{ minHeight: "100vh", background: token.colorBgLayout, color: token.colorText }}>
      <Spin />
      <span>{t("app.loading")}</span>
    </Flex>
  );
}
