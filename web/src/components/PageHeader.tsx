import { Breadcrumb, Flex, theme } from "antd";
import { Link } from "react-router-dom";

import { useI18n } from "../lib/preferences";

export function PageHeader({ breadcrumbs }: { breadcrumbs?: string }) {
  const { t } = useI18n();
  const { token } = theme.useToken();

  return (
    <Flex component="header" align="center" style={{
      minHeight: 56, flexShrink: 0, padding: `${token.paddingSM}px ${token.paddingLG}px`,
      background: token.colorBgContainer,
      borderBottom: `${token.lineWidth}px ${token.lineType} ${token.colorBorderSecondary}`,
    }}>
      <Breadcrumb items={[
        { title: <Link to="/products">{t("nav.products")}</Link> },
        ...(breadcrumbs ? [{ title: <span style={{ overflowWrap: "anywhere" }}>{breadcrumbs}</span> }] : []),
      ]} />
    </Flex>
  );
}
