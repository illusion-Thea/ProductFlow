import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input, Spin, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";

export function ImageSetAccess({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const [key, setKey] = useState("");
  const session = useQuery({ queryKey: ["verified-session"], queryFn: api.getVerifiedSession,
    retry: false, refetchOnWindowFocus: true });
  const login = useMutation({ mutationFn: () => api.loginVerifiedSession(key), retry: false, onSuccess: () => {
    setKey(""); void client.invalidateQueries({ queryKey: ["verified-session"] });
    void client.invalidateQueries({ queryKey: ["session"] });
  } });
  if (session.isPending) return <Spin tip={t("sets.loading")}><div style={{ minHeight: 200 }} /></Spin>;
  if (session.data?.authenticated) return children;
  return <Card title={t("sets.sharedLogin")} style={{ maxWidth: 480, margin: "64px auto" }}>
    <Typography.Paragraph>{t("sets.sharedLoginHint")}</Typography.Paragraph>
    {(session.error || login.error) && <Alert type="error" showIcon title={t("sets.loginFailed")} />}
    <Form layout="vertical" onFinish={() => login.mutate()}>
      <Form.Item label={t("sets.adminKey")} htmlFor="set-admin-key">
        <Input.Password id="set-admin-key" value={key} autoComplete="current-password"
          onChange={(event) => setKey(event.target.value)} disabled={login.isPending} />
      </Form.Item>
      <Button type="primary" htmlType="submit" loading={login.isPending} disabled={!key}>{t("sets.login")}</Button>
    </Form>
  </Card>;
}
