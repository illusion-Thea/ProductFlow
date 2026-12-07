import { lazy, Suspense, useEffect, useMemo } from "react";
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useNavigate } from "react-router-dom";

import { AntdProvider } from "./components/AntdProvider";
import { AppLoading } from "./components/AppLoading";
import { AppShell } from "./components/AppShell";
import { api } from "./lib/api";
import { clearActiveImageSetId, getActiveImageSetStorage } from "./lib/imageSetNavigation";
import { PreferencesProvider, useI18n } from "./lib/preferences";

const GalleryPage = lazy(() =>
  import("./pages/GalleryPage").then((module) => ({ default: module.GalleryPage })),
);
const HelpPage = lazy(() =>
  import("./pages/HelpPage").then((module) => ({ default: module.HelpPage })),
);
const LoginPage = lazy(() =>
  import("./pages/LoginPage").then((module) => ({ default: module.LoginPage })),
);
const loadImageChatPage = () =>
  import("./pages/ImageChatPage").then((module) => ({ default: module.ImageChatPage }));
const ImageChatPage = lazy(loadImageChatPage);
const ProductCreatePage = lazy(() =>
  import("./pages/ProductCreatePage").then((module) => ({ default: module.ProductCreatePage })),
);
const ProductDetailPage = lazy(() =>
  import("./pages/ProductDetailPage").then((module) => ({ default: module.ProductDetailPage })),
);
const loadProductListPage = () =>
  import("./pages/ProductListPage").then((module) => ({ default: module.ProductListPage }));
const ProductListPage = lazy(loadProductListPage);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((module) => ({ default: module.SettingsPage })),
);
const ProductImageSetPage = lazy(() =>
  import("./pages/ProductImageSetPage").then((module) => ({ default: module.ProductImageSetPage })),
);

function AppRoutes() {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const sessionQuery = useQuery({
    queryKey: ["session"],
    queryFn: api.getSessionState,
    retry: false,
  });

  const authenticated = Boolean(sessionQuery.data?.authenticated);
  const logoutMutation = useMutation({
    mutationFn: api.destroySession,
    onSuccess: async () => {
      const storage = getActiveImageSetStorage();
      if (storage) {
        clearActiveImageSetId(storage);
      }
      await queryClient.cancelQueries();
      queryClient.clear();
      navigate("/login", { replace: true });
      await queryClient.invalidateQueries({ queryKey: ["session"] });
    },
  });

  useEffect(() => {
    if (!authenticated) {
      return;
    }
    void loadProductListPage();
    void loadImageChatPage();
  }, [authenticated]);

  if (sessionQuery.isLoading) {
    return <AppLoading />;
  }

  return (
    <Suspense fallback={<AppLoading />}>
      <Routes>
        <Route path="/login" element={<LoginPage authenticated={authenticated} />} />
        <Route
          element={authenticated ? <AppShell
            onLogout={() => logoutMutation.mutate()}
            loggingOut={logoutMutation.isPending}
            logoutError={logoutMutation.isError ? t("nav.logoutFailed") : undefined}
          /> : <Navigate to="/login" replace />}
        >
          <Route path="/products" element={<ProductListPage />} />
          <Route path="/products/new" element={<ProductCreatePage />} />
          <Route path="/products/:productId" element={<ProductDetailPage />} />
          <Route path="/product-images" element={<ProductImageSetPage />} />
          <Route path="/image-chat" element={<ImageChatPage />} />
          <Route path="/gallery" element={<GalleryPage />} />
          <Route path="/help" element={<HelpPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Route>
        <Route path="*" element={<Navigate to={authenticated ? "/products" : "/login"} replace />} />
      </Routes>
    </Suspense>
  );
}

export function App() {
  const queryClient = useMemo(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            refetchOnWindowFocus: false,
          },
        },
      }),
    [],
  );

  return (
    <QueryClientProvider client={queryClient}>
      <PreferencesProvider>
        <AntdProvider>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </AntdProvider>
      </PreferencesProvider>
    </QueryClientProvider>
  );
}
