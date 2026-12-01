import { ConfigProvider, theme } from "antd";
import zhCN from "antd/locale/zh_CN";
import type { ReactNode } from "react";

import { usePreferences } from "../lib/preferences";

export function AntdProvider({ children }: { children: ReactNode }) {
  const { resolvedTheme } = usePreferences();

  return (
    <ConfigProvider
      locale={zhCN}
      theme={{ algorithm: resolvedTheme === "dark" ? theme.darkAlgorithm : theme.defaultAlgorithm }}
    >
      {children}
    </ConfigProvider>
  );
}
