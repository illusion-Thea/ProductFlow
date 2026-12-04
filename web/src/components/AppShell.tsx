import { Alert, Button, Dropdown, Flex, Layout, Menu, Tooltip, theme } from "antd";
import {
  BookOpen, GalleryHorizontalEnd, Images, LayoutGrid, LogOut, MessagesSquare,
  Monitor, Moon, PanelLeftClose, PanelLeftOpen, Settings, Sun,
} from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";

import {
  getActiveImageSetStorage,
  imageSetSidebarTarget,
  readActiveImageSetId,
  syncActiveImageSetId,
} from "../lib/imageSetNavigation";
import { usePreferences } from "../lib/preferences";
import { THEME_PREFERENCES, type ThemePreference } from "../lib/theme";
import { AppLoading } from "./AppLoading";
import { Brand } from "./Brand";

interface AppShellProps {
  onLogout: () => void;
  loggingOut: boolean;
  logoutError?: string;
}

const navItems = [
  { labelKey: "nav.products", to: "/products", icon: LayoutGrid },
  { labelKey: "nav.productImages", to: "/product-images", icon: Images },
  { labelKey: "nav.imageChat", to: "/image-chat", icon: MessagesSquare },
  { labelKey: "nav.gallery", to: "/gallery", icon: GalleryHorizontalEnd },
  { labelKey: "nav.help", to: "/help", icon: BookOpen },
  { labelKey: "nav.settings", to: "/settings", icon: Settings },
] as const;

const themeIcons: Record<ThemePreference, typeof Sun> = { light: Sun, dark: Moon, system: Monitor };

export function AppShell({ onLogout, loggingOut, logoutError }: AppShellProps) {
  const { pathname, search } = useLocation();
  const { t, themePreference, setThemePreference } = usePreferences();
  const { token } = theme.useToken();
  const [collapsed, setCollapsed] = useState(false);
  const storage = getActiveImageSetStorage();
  useEffect(() => {
    if (storage) {
      syncActiveImageSetId(storage, pathname, search);
    }
  }, [pathname, search, storage]);
  const productImagesTarget = imageSetSidebarTarget(pathname, search, storage ? readActiveImageSetId(storage) : null);
  const active = navItems.find(({ to }) => pathname === to || pathname.startsWith(`${to}/`));
  const ThemeIcon = themeIcons[themePreference];
  const collapseLabel = t(collapsed ? "nav.expand" : "nav.collapse");
  const themeLabel = `${t("nav.theme")}：${t(`theme.${themePreference}`)}`;

  return (
    <Layout hasSider style={{ minHeight: "100vh" }}>
      <Layout.Sider
        width={180}
        collapsedWidth={64}
        collapsed={collapsed}
        collapsible
        trigger={null}
        theme="light"
        style={{
          position: "sticky", top: 0, height: "100vh", overflow: "auto",
          background: token.colorBgContainer,
          borderInlineEnd: `${token.lineWidth}px ${token.lineType} ${token.colorBorderSecondary}`,
        }}
      >
        <Flex vertical style={{ minHeight: "100%" }}>
          <Flex align="center" justify="center" style={{ height: 64, flexShrink: 0 }}>
            <Tooltip title={collapsed ? t("brand.name") : undefined} placement="right">
              <Link to="/products" aria-label={t("nav.home")}
                style={{ display: "flex", alignItems: "center", gap: token.marginXS, color: token.colorText,
                  fontSize: token.fontSizeLG, fontWeight: token.fontWeightStrong, whiteSpace: "nowrap" }}>
                <Brand compact={collapsed} />
              </Link>
            </Tooltip>
          </Flex>
          <nav aria-label={t("nav.main")} id="global-navigation" style={{ flex: 1 }}>
            <Menu
              mode="inline"
              selectedKeys={active ? [active.to] : []}
              style={{ borderInlineEnd: 0 }}
              items={navItems.map(({ to, labelKey, icon: Icon }) => ({
                key: to,
                icon: <Icon size={18} aria-hidden />,
                title: t(labelKey),
                label: <Link to={to === "/product-images" ? productImagesTarget : to} aria-label={t(labelKey)} aria-current={active?.to === to ? "page" : undefined}>
                  {t(labelKey)}
                </Link>,
              }))}
            />
          </nav>
          <Flex vertical gap="small" style={{ padding: token.paddingXS, marginTop: token.margin }}>
            <Dropdown placement="topLeft" trigger={["click"]} menu={{
              selectable: true,
              selectedKeys: [themePreference],
              items: THEME_PREFERENCES.map((preference) => {
                const Icon = themeIcons[preference];
                return { key: preference, label: t(`theme.${preference}`), icon: <Icon size={16} aria-hidden />,
                  onClick: () => setThemePreference(preference) };
              }),
            }}>
              <Button type="text" block icon={<ThemeIcon size={18} aria-hidden />} aria-label={themeLabel} title={themeLabel}>
                {!collapsed && themeLabel}
              </Button>
            </Dropdown>
            <Tooltip title={collapsed ? t("nav.logout") : undefined} placement="right">
              <Button type="text" block icon={<LogOut size={18} aria-hidden />} loading={loggingOut}
                onClick={onLogout} aria-label={t("nav.logout")}>
                {!collapsed && t("nav.logout")}
              </Button>
            </Tooltip>
            <Tooltip title={collapsed ? collapseLabel : undefined} placement="right">
              <Button type="text" block
                icon={collapsed ? <PanelLeftOpen size={18} aria-hidden /> : <PanelLeftClose size={18} aria-hidden />}
                onClick={() => setCollapsed((value) => !value)} aria-label={collapseLabel}
                aria-expanded={!collapsed} aria-controls="global-navigation">
                {!collapsed && collapseLabel}
              </Button>
            </Tooltip>
          </Flex>
        </Flex>
      </Layout.Sider>
      <Layout.Content style={{ minWidth: 0 }}>
        {logoutError && <Alert type="error" showIcon title={logoutError} role="alert" />}
        <Suspense fallback={<AppLoading />}>
          <Outlet />
        </Suspense>
      </Layout.Content>
    </Layout>
  );
}
