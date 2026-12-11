"use client";

import React, { useId, useState } from "react";
import type { ConversationRetrievalMetadata } from "@/types/api";

interface RetrievalMetadataBadgeProps {
  metadata?: ConversationRetrievalMetadata | null;
}

export function RetrievalMetadataBadge({
  metadata,
}: RetrievalMetadataBadgeProps) {
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();

  if (!metadata) return null;

  const {
    grounded,
    insufficient_context: insufficientContext,
    retrieval_info: retrieval,
    generation_metadata: generation,
  } = metadata;

  const hasGenerationModel =
    Boolean(generation?.model) && generation?.model !== "none";
  const hasDetails = Boolean(retrieval) || hasGenerationModel;

  let statusLabel: string | null = null;
  let statusClasses = "";
  let statusDescription = "";

  if (insufficientContext) {
    statusLabel = "Insufficient Evidence";
    statusClasses =
      "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/80 dark:bg-amber-950/50 dark:text-amber-200";
    statusDescription =
      "No retrieved context met the relevance threshold for this question.";
  } else if (grounded === true) {
    statusLabel = "Grounded";
    statusClasses =
      "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950/50 dark:text-emerald-200";
    statusDescription =
      "Answer generated strictly from retrieved document chunks.";
  } else if (grounded === false) {
    statusLabel = "Ungrounded";
    statusClasses =
      "border-slate-200 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300";
    statusDescription = "Response was not backed by grounded document context.";
  }

  if (!statusLabel && !hasDetails) return null;

  return (
    <div className="mt-3 border-t border-slate-200/80 pt-2.5 dark:border-slate-700/70">
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        {statusLabel && (
          <span
            title={statusDescription}
            aria-label={`Answer verification: ${statusLabel}`}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-medium ${statusClasses}`}
          >
            <span
              aria-hidden="true"
              className={`h-1.5 w-1.5 rounded-full ${
                insufficientContext
                  ? "bg-amber-500"
                  : grounded
                  ? "bg-emerald-500"
                  : "bg-slate-400"
              }`}
            />
            {statusLabel}
          </span>
        )}

        {retrieval && (
          <span className="text-slate-500 dark:text-slate-400">
            {retrieval.selected_count}/{retrieval.retrieved_count} chunks
            {retrieval.top_score !== null && retrieval.top_score !== undefined
              ? ` · Top ${(retrieval.top_score * 100).toFixed(0)}%`
              : ""}
          </span>
        )}

        {hasGenerationModel && generation && (
          <span className="font-mono text-[10.5px] text-slate-500 dark:text-slate-400">
            {generation.provider}/{generation.model} ·{" "}
            {Math.round(generation.generation_time_ms)}ms
          </span>
        )}

        {hasDetails && (
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls={detailsId}
            onClick={() => setExpanded((prev) => !prev)}
            className="ml-auto rounded-md px-1.5 py-0.5 text-[11px] font-medium text-indigo-600 transition-colors hover:bg-indigo-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:text-indigo-400 dark:hover:bg-indigo-950/60"
          >
            {expanded ? "Hide details" : "Details"}
          </button>
        )}
      </div>

      {expanded && hasDetails && (
        <div
          id={detailsId}
          className="mt-2 grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-3 text-[11px] text-slate-600 sm:grid-cols-2 dark:border-slate-700 dark:bg-slate-900/90 dark:text-slate-300"
        >
          {retrieval && (
            <div className="space-y-1">
              <p className="font-semibold uppercase tracking-wide text-[10px] text-slate-500 dark:text-slate-400">
                Retrieval
              </p>
              <dl className="space-y-0.5">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500 dark:text-slate-400">Retrieved chunks</dt>
                  <dd className="font-mono font-medium">{retrieval.retrieved_count}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500 dark:text-slate-400">Selected for context</dt>
                  <dd className="font-mono font-medium">{retrieval.selected_count}</dd>
                </div>
                {retrieval.top_score !== null && retrieval.top_score !== undefined && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-slate-500 dark:text-slate-400">Top similarity</dt>
                    <dd className="font-mono font-medium">
                      {(retrieval.top_score * 100).toFixed(1)}%
                    </dd>
                  </div>
                )}
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500 dark:text-slate-400">Retrieval latency</dt>
                  <dd className="font-mono font-medium">
                    {retrieval.retrieval_time_ms.toFixed(1)} ms
                  </dd>
                </div>
              </dl>
            </div>
          )}

          {hasGenerationModel && generation && (
            <div className="space-y-1">
              <p className="font-semibold uppercase tracking-wide text-[10px] text-slate-500 dark:text-slate-400">
                Generation
              </p>
              <dl className="space-y-0.5">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500 dark:text-slate-400">Provider / Model</dt>
                  <dd className="font-mono font-medium">
                    {generation.provider} / {generation.model}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500 dark:text-slate-400">Style</dt>
                  <dd className="capitalize font-medium">{generation.response_style}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500 dark:text-slate-400">Generation latency</dt>
                  <dd className="font-mono font-medium">
                    {generation.generation_time_ms.toFixed(1)} ms
                  </dd>
                </div>
                {generation.total_tokens !== null &&
                  generation.total_tokens !== undefined && (
                    <div className="flex justify-between gap-2">
                      <dt className="text-slate-500 dark:text-slate-400">Tokens</dt>
                      <dd className="font-mono font-medium">
                        {generation.total_tokens}
                        {generation.prompt_tokens !== null &&
                        generation.completion_tokens !== null
                          ? ` (${generation.prompt_tokens} in / ${generation.completion_tokens} out)`
                          : ""}
                      </dd>
                    </div>
                  )}
              </dl>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
