import { useEffect, useRef, type CSSProperties, type PointerEvent as ReactPointerEvent } from "react";

import type { PromptPreview } from "../../components/PromptPreviewDialog";
import { getVerticalWheelMappedScrollLeft } from "./resizableLayout";
import type { ImageHistoryBranch } from "./branching";
import type { ImageChatTranslate } from "./display";
import { HistoryBranchStrip } from "./HistoryBranchStrip";

function handleHistoryWheelScroll(event: WheelEvent, container: HTMLDivElement) {
  if (event.ctrlKey) {
    return;
  }
  const nextScrollLeft = getVerticalWheelMappedScrollLeft(container, event);
  if (nextScrollLeft === null) {
    return;
  }
  event.preventDefault();
  container.scrollLeft = nextScrollLeft;
}

interface ImageChatHistoryPanelProps {
  historyBranches: ImageHistoryBranch[];
  selectedGeneratedAssetId: string | null;
  selectedTaskPlaceholderId: string | null;
  branchBaseAssetId: string | null;
  branchBaseSelected: boolean;
  style?: CSSProperties;
  onResizeStart?: (event: ReactPointerEvent<HTMLButtonElement>) => void;
  onSelectRound: (assetId: string) => void;
  onSelectPlaceholder: (placeholderId: string) => void;
  onPreviewPrompt: (preview: PromptPreview) => void;
  t: ImageChatTranslate;
}

export function ImageChatHistoryPanel({
  historyBranches,
  selectedGeneratedAssetId,
  selectedTaskPlaceholderId,
  branchBaseAssetId,
  branchBaseSelected,
  style,
  onResizeStart,
  onSelectRound,
  onSelectPlaceholder,
  onPreviewPrompt,
  t,
}: ImageChatHistoryPanelProps) {
  const desktopHistoryScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = desktopHistoryScrollRef.current;
    if (!container) {
      return;
    }
    const handleWheel = (event: WheelEvent) => handleHistoryWheelScroll(event, container);
    container.addEventListener("wheel", handleWheel, { passive: false });
    return () => {
      container.removeEventListener("wheel", handleWheel);
    };
  }, [historyBranches.length]);


  return (
    <div
      className="relative shrink-0 flex-col border-t border-slate-200 bg-white/95 px-3 py-2.5 shadow-[0_-8px_24px_rgba(15,23,42,0.04)] dark:border-slate-700/80 dark:bg-[#0f1726] dark:shadow-[0_-18px_40px_rgba(0,0,0,0.24)] flex h-[var(--image-chat-history-panel-height)]"
      style={style}
    >
      {onResizeStart ? (
        <button
          type="button"
          aria-label={t("chat.resizeHistory")}
          title={t("chat.resizeHistoryTitle")}
          onPointerDown={onResizeStart}
          className="absolute inset-x-0 -top-1 z-20 h-3 cursor-row-resize items-center justify-center transition-colors hover:bg-indigo-50/70 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:hover:bg-violet-500/15 flex"
        >
          <span className="h-1 w-12 rounded-full bg-slate-300 dark:bg-slate-600" />
        </button>
      ) : null}
      <div className="mb-1 flex items-center justify-between gap-3 lg:mb-2">
        <div>
          <div className="text-sm font-semibold text-slate-950 dark:text-white">{t("chat.history")}</div>
        </div>
        {branchBaseSelected ? (
          <div className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-1 text-xs font-semibold text-indigo-700 dark:border-violet-400/40 dark:bg-violet-500/15 dark:text-violet-100">
            {t("chat.clickHistoryBase")}
          </div>
        ) : null}
      </div>

      {historyBranches.length ? (
        <div
          ref={desktopHistoryScrollRef}
          className="image-chat-history-scroll flex min-h-0 flex-1 gap-3 overflow-x-auto overscroll-x-contain pb-1"
        >
          {historyBranches.map((branch) => (
            <HistoryBranchStrip
              key={branch.id}
              branch={branch}
              selectedGeneratedAssetId={selectedGeneratedAssetId}
              selectedTaskPlaceholderId={selectedTaskPlaceholderId}
              branchBaseAssetId={branchBaseAssetId}
              onSelectRound={onSelectRound}
              onSelectPlaceholder={onSelectPlaceholder}
              onPreviewPrompt={onPreviewPrompt}
              t={t}
            />
          ))}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 items-center justify-center rounded-2xl border border-dashed border-slate-200 bg-slate-50 text-sm text-slate-400 dark:border-slate-700 dark:bg-slate-950/40 dark:text-slate-500">
          {t("chat.resultsAppearHere")}
        </div>
      )}
    </div>
  );
}
