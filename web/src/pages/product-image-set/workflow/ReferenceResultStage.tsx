import { Alert, Button, Select, Tag } from "antd";
import type { ReferenceResults } from "./useReferenceResults";
import { ImageStage } from "../ImageWorkbench";
import { workflowT as w } from "./messages";

export function ReferenceResultStage({ title, results, sourceImage, width, height }: {
  title: string; results: ReferenceResults; sourceImage?: string; width: number; height: number;
}) {
  const { output, choices, selected } = results;
  return <ImageStage title={title} width={output?.width ?? width} height={output?.height ?? height}
    src={output?.preview_url ?? (selected ? undefined : sourceImage)} reference={!output && !selected}
    hint={output ? w("resultHint") : selected ? w("loading") : w("source")}
    status={output ? <Tag>{w("resultVersion", { version: output.version_no })}</Tag> : undefined}
    toolbar={<>{results.error && <Alert type="error" title={w("loadFailed")} action={<Button onClick={results.refresh}>{w("refresh")}</Button>} />}
      {choices.length > 0 && <Select aria-label={w("resultHistory")} value={selected ?? "latest"} style={{ width: "100%" }}
        onChange={(value) => results.select(value === "latest" ? null : value)}
        options={[{ value: "latest", label: w("currentResult") }, ...choices.map((row) => ({ value: row.id,
          label: w("resultVersion", { version: row.version_no }) }))]} />}
      {results.more && <Button onClick={results.loadMore}>{w("moreResults")}</Button>}
    </>}
    footer={output ? <Button href={output.download_url}>{w("download")}</Button> : undefined} />;
}
