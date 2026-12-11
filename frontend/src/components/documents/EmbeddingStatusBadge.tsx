import React from "react";
import {
  formatSafeEmbeddingError,
  getEmbeddingStatusDisplay,
  type EmbeddingStatusTone,
} from "@/lib/documents/embeddingLifecycle";

const TONE_CLASSES: Record<EmbeddingStatusTone, string> = {
  waiting:
    "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/80 dark:bg-amber-950/50 dark:text-amber-200",
  processing:
    "border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-800/80 dark:bg-sky-950/50 dark:text-sky-200",
  ready:
    "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950/50 dark:text-emerald-200",
  failed:
    "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-800/80 dark:bg-rose-950/50 dark:text-rose-200",
  unknown:
    "border-slate-200 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300",
};

function StatusGlyph({ tone }: { tone: EmbeddingStatusTone }) {
  if (tone === "processing") {
    return (
      <span
        aria-hidden="true"
        className="h-2.5 w-2.5 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent"
      />
    );
  }

  if (tone === "ready") {
    return (
      <svg
        aria-hidden="true"
        viewBox="0 0 16 16"
        fill="currentColor"
        className="h-3 w-3 shrink-0"
      >
        <path
          fillRule="evenodd"
          d="M12.416 3.376a.75.75 0 0 1 .208 1.04l-5 7.5a.75.75 0 0 1-1.154.114l-3-3a.75.75 0 0 1 1.06-1.06l2.353 2.353 4.493-6.74a.75.75 0 0 1 1.04-.207Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }

  if (tone === "failed") {
    return (
      <svg
        aria-hidden="true"
        viewBox="0 0 16 16"
        fill="currentColor"
        className="h-3 w-3 shrink-0"
      >
        <path
          fillRule="evenodd"
          d="M8 15A7 7 0 1 0 8 1a7 7 0 0 0 0 14ZM8 4a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 8 4Zm0 8a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
          clipRule="evenodd"
        />
      </svg>
    );
  }

  return (
    <span
      aria-hidden="true"
      className="h-1.5 w-1.5 shrink-0 rounded-full bg-current opacity-80"
    />
  );
}

export interface EmbeddingStatusBadgeProps {
  status: string | null | undefined;
  errorMessage?: string | null;
  embeddedChunkCount?: number;
  chunkCount?: number;
  showCoverage?: boolean;
  showErrorInline?: boolean;
}

export function EmbeddingStatusBadge({
  status,
  errorMessage,
  embeddedChunkCount,
  chunkCount,
  showCoverage = false,
  showErrorInline = false,
}: EmbeddingStatusBadgeProps) {
  const display = getEmbeddingStatusDisplay(status);
  const safeError =
    display.tone === "failed" && errorMessage
      ? formatSafeEmbeddingError(errorMessage)
      : undefined;

  const hasValidCoverage =
    showCoverage &&
    typeof chunkCount === "number" &&
    chunkCount > 0 &&
    typeof embeddedChunkCount === "number" &&
    embeddedChunkCount >= 0;

  return (
    <div className="inline-flex flex-col items-start gap-1">
      <div className="inline-flex flex-wrap items-center gap-1.5">
        <span
          role="status"
          aria-live={display.isAnimated ? "polite" : "off"}
          aria-label={display.ariaLabel}
          title={safeError ?? display.ariaLabel}
          className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors ${TONE_CLASSES[display.tone]}`}
        >
          <StatusGlyph tone={display.tone} />
          <span>{display.label}</span>
        </span>

        {hasValidCoverage && (
          <span className="whitespace-nowrap text-[11px] tabular-nums text-slate-500 dark:text-slate-400">
            {embeddedChunkCount}/{chunkCount} chunks
          </span>
        )}
      </div>

      {showErrorInline && safeError && (
        <p className="max-w-xs text-[11px] leading-snug text-rose-600 dark:text-rose-400">
          {safeError}
        </p>
      )}
    </div>
  );
}
