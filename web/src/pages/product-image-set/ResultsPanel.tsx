import { Alert, Button, Card, Empty, Flex, Image, Progress, Select, Space, Steps, Tag, Tooltip, Typography, theme } from "antd";
import { Check, Download, History, ImageIcon, Link, Pencil, RotateCcw, X } from "lucide-react";
import { useI18n } from "../../lib/preferences";
import { groupOf, type Feedback, type ResultItem } from "./model";

interface Props {
  demo: boolean; items: ResultItem[]; hasImages: boolean;
  onDemo: () => void; onHistory: () => void; onAssociate: () => void; onEdit: (id: string) => void;
  onFeedback: (id: string, feedback: Feedback) => void; onVersion: (id: string, version: number) => void;
}
export function ResultsPanel({ demo, items, hasImages, onDemo, onHistory, onAssociate, onEdit, onFeedback, onVersion }: Props) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  return <section className="set-results" aria-label={t("sets.results")}>
    <Flex wrap justify="space-between" align="center" gap="middle" style={{ marginBottom: token.marginLG }}>
      <div><Typography.Title level={4} style={{ margin: 0 }}>{t("sets.results")}</Typography.Title>
        <Typography.Text type="secondary">{t("sets.resultsHint")}</Typography.Text></div>
      <Flex gap="small" wrap>
        <Button icon={<History size={16} aria-hidden />} onClick={onHistory}>{t("sets.history")}</Button>
        <Button icon={<Link size={16} aria-hidden />} onClick={onAssociate}>{t("sets.associate")}</Button>
      </Flex>
    </Flex>
    {!demo ? <Flex vertical align="center" justify="center" gap="large" className="set-empty">
      <Empty image={<ImageIcon size={64} strokeWidth={1} style={{ color: token.colorTextQuaternary }} aria-hidden />}
        styles={{ image: { height: 72 } }} description={<>
          <Typography.Title level={4}>{t("sets.emptyTitle")}</Typography.Title>
          <Typography.Paragraph type="secondary">{t("sets.emptyDescription")}</Typography.Paragraph></>} />
      <Steps size="small" current={hasImages ? 1 : 0} style={{ maxWidth: 550, width: "100%" }}
        items={(["upload", "plan", "result"] as const).map((step) => ({ title: t(`sets.step.${step}`) }))} />
      <Button onClick={onDemo}>{t("sets.demo")}</Button>
    </Flex> : <Flex vertical gap="large">
      <Alert type="info" showIcon title={t("sets.demoTag")} description={t("sets.demoNotice")}
        action={<Button size="small" onClick={onDemo}>{t("sets.exitDemo")}</Button>} />
      {(["main", "detail"] as const).map((group) => <section key={group} aria-label={`${t(`sets.${group}`)}${t("sets.results")}`}>
        <Flex align="center" gap="small" style={{ marginBottom: token.margin }}>
          <Typography.Title level={5} style={{ margin: 0 }}>{t(`sets.${group}`)}</Typography.Title>
          <Tag>{t("sets.count", { count: items.filter((item) => groupOf(item.kind) === group).length })}</Tag>
        </Flex>
        <div className="set-result-grid">
          {items.filter((item) => groupOf(item.kind) === group).map((item) => {
            const version = item.versions.find((v) => v.id === item.selected);
            const title = `${t(`sets.kind.${item.kind}`)} ${item.number}`;
            return <Card key={item.id} size="small" className="set-result-card" title={title}
              extra={<Tag>{t("sets.demoTag")}</Tag>} styles={{ body: { padding: token.paddingSM } }}>
              {version ? <>
                <Image src={version.image} alt={`${title} · ${t("sets.demoImage")}`} width="100%"
                  style={{ aspectRatio: "1", objectFit: "contain" }} preview={{ cover: t("sets.preview") }} />
                <Flex gap="small" align="center" justify="space-between" style={{ marginBlock: token.marginSM }}>
                  <Tag color={version.feedback === "adopted" ? "success" : version.feedback === "discarded" ? "default" : "processing"}>
                    {t(`sets.feedback.${version.feedback}`)}</Tag>
                  <Select size="small" value={item.selected} aria-label={`${title} ${t("sets.versionHistory")}`}
                    options={item.versions.map((v) => ({ value: v.id, label: t("sets.version", { number: v.id }) }))}
                    onChange={(value) => onVersion(item.id, value)} />
                </Flex>
                <Typography.Paragraph ellipsis={{ rows: 2, tooltip: version.copy }} type="secondary" style={{ minHeight: 44 }}>{version.copy}</Typography.Paragraph>
                <Flex gap="small" wrap>
                  <Button size="small" type={version.feedback === "adopted" ? "default" : "primary"} icon={<Check size={14} aria-hidden />}
                    onClick={() => onFeedback(item.id, version.feedback === "adopted" ? "undecided" : "adopted")}>
                    {t(version.feedback === "adopted" ? "sets.unadopt" : "sets.adopt")}</Button>
                  <Button size="small" icon={<Pencil size={14} aria-hidden />} onClick={() => onEdit(item.id)}>{t("sets.edit")}</Button>
                  <Button size="small" type="text" onClick={() => onFeedback(item.id, version.feedback === "discarded" ? "undecided" : "discarded")}
                    icon={<X size={14} aria-hidden />}>{t(version.feedback === "discarded" ? "sets.restoreFeedback" : "sets.discard")}</Button>
                </Flex>
                <Flex justify="space-between" align="center" style={{ marginTop: token.marginSM }}>
                  <Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{item.width} × {item.height}</Typography.Text>
                  <Space size="small">
                    <Tooltip title={t("sets.unavailable")}><span><Button size="small" type="text" disabled icon={<RotateCcw size={14} aria-hidden />}
                      aria-label={t("sets.regenerate")} /></span></Tooltip>
                    <Tooltip title={t("sets.demoDownload")}><Button size="small" type="text" href={version.image}
                      download={`${item.id}-example-v${version.id}.svg`} aria-label={t("sets.demoDownload")}
                      icon={<Download size={14} aria-hidden />} /></Tooltip>
                  </Space>
                </Flex>
              </> : <Flex vertical align="center" justify="center" gap="middle" className="set-result-placeholder"
                style={{ background: token.colorFillAlter }}>
                {item.status === "running" ? <Progress type="circle" percent={45} size={64} /> : <ImageIcon size={32} aria-hidden style={{ color: token.colorTextQuaternary }} />}
                <Tag color={item.status === "failed" ? "error" : item.status === "running" ? "processing" : "default"}>{t(`sets.status.${item.status}`)}</Tag>
                {item.status === "failed" && <><Typography.Text type="secondary">{t("sets.demoFailure")}</Typography.Text>
                  <Tooltip title={t("sets.unavailable")}><span><Button disabled size="small">{t("sets.retry")}</Button></span></Tooltip></>}
              </Flex>}
            </Card>;
          })}
        </div>
      </section>)}
    </Flex>}
  </section>;
}
