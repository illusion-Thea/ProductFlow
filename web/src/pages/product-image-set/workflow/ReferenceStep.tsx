import { useRef } from "react";
import { Button, Image, Typography } from "antd";
import { api } from "../../../lib/api";
import type { ImageSetReferenceAsset } from "../../../lib/imageSetWorkflowTypes";
import { workflowT as w } from "./messages";

export function ReferenceStep({ reference, disabled, busy, onFile, onRemove }: {
  reference?: ImageSetReferenceAsset; disabled: boolean; busy: boolean; onFile: (file: File | null) => void; onRemove: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  return <div className="set-workflow-step">
    <input ref={input} type="file" hidden accept="image/png,image/jpeg,image/webp" aria-label={w("file")}
      onChange={(event) => { const file = event.target.files?.[0] ?? null; event.target.value = ""; onFile(file); }} />
    {reference ? <>
      <Image src={api.toApiUrl(reference.content_url)} alt={reference.filename} width="100%" height={148}
        style={{ objectFit: "contain" }} />
      <Typography.Text ellipsis={{ tooltip: reference.filename }}>{reference.filename}</Typography.Text>
      <Typography.Text type="secondary">{reference.width} × {reference.height}</Typography.Text>
    </> : <Typography.Text type="secondary">{w("noReference")}</Typography.Text>}
    <Button disabled={disabled} loading={busy} onClick={() => input.current?.click()}>{w(reference ? "replace" : "choose")}</Button>
    {reference && <Button disabled={disabled} onClick={onRemove}>{w("remove")}</Button>}
    <Typography.Text type="secondary">{w("referenceHint")}</Typography.Text>
    <Typography.Text type="secondary">{w("referenceOnly")}</Typography.Text>
  </div>;
}
