import { useState } from "react";
import { MissingSubmissionPayloadError, PendingSubmissionError } from "../lib/api";
import { useI18n } from "../lib/preferences";

export function ExecutionIntentRecovery({ error, onRecovered }: {
  error: unknown; onRecovered: (result: unknown) => void | Promise<void>;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [completed, setCompleted] = useState<unknown>(null);
  if (completed && (!error || completed === error)) return <p role="status" className="my-2 text-sm">
    {t("execution.intentResolved")}{message && <span> {message}</span>}
  </p>;
  if (!(error instanceof PendingSubmissionError) && !(error instanceof MissingSubmissionPayloadError)) return null;
  const legacy = error instanceof MissingSubmissionPayloadError;
  const payload = error instanceof PendingSubmissionError ? error.originalPayload : undefined;
  const preview = payload && typeof payload === "object"
    ? ["sku" in payload ? payload.sku : null, "prompt" in payload ? payload.prompt : null].filter(Boolean).join(" · ") : "";
  return <div role="alert" className="my-2 rounded border border-amber-500 p-3 text-sm">
    <p>{legacy ? t("execution.resolveMissingIntent") : "上次提交尚未确认。恢复会使用当时的内容和同一提交编号，当前修改仍保留。"}</p>
    {preview && <p className="max-h-24 overflow-auto whitespace-pre-wrap">{preview}</p>}
    <button type="button" disabled={busy} className="mt-2 rounded border px-3 py-1 disabled:opacity-40" onClick={async () => {
      setBusy(true); setMessage("");
      try {
        const outcome = error instanceof MissingSubmissionPayloadError ? await error.resolve() : null;
        const result = error instanceof PendingSubmissionError ? await error.resume()
          : outcome?.status === "committed" ? outcome.response : undefined;
        setCompleted(error);
        await onRecovered(result);
      }
      catch (failure) { setMessage(failure instanceof Error ? failure.message : "恢复失败，请稍后再试。"); }
      finally { setBusy(false); }
    }}>{busy ? (legacy ? t("execution.resolvingIntent") : "正在恢复…")
      : legacy ? t("execution.resolveIntent") : "恢复上次提交"}</button>
    {message && <p>{message}</p>}
  </div>;
}
