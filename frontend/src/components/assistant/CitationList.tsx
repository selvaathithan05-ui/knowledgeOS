"use client";

import React, { useState } from "react";
import type { SourceCitation } from "@/types/api";

export function CitationList({ sources }: { sources: SourceCitation[] }) {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (!sources || sources.length === 0) return null;

  return (
    <div className="mt-3 space-y-2 border-t border-slate-200 pt-3 dark:border-slate-700/70">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
        Sources ({sources.length})
      </p>
      <div className="flex flex-wrap gap-2">
        {sources.map((src) => {
          const isOpen = expandedId === src.chunk_id;
          return (
            <button
              key={src.chunk_id}
              type="button"
              aria-expanded={isOpen}
              onClick={() => setExpandedId(isOpen ? null : src.chunk_id)}
              className={`rounded-lg border px-2.5 py-1 text-left text-xs transition-colors ${
                isOpen
                  ? "border-indigo-500 bg-indigo-50 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-200 dark:hover:bg-slate-800"
              }`}
            >
              <span className="font-semibold">[{src.citation_id}]</span>{" "}
              {src.document_name}
              {src.page_number !== null ? ` · p.${src.page_number}` : ""}
            </button>
          );
        })}
      </div>

      {expandedId && (
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-700 dark:bg-slate-950/70">
          {sources
            .filter((s) => s.chunk_id === expandedId)
            .map((src) => (
              <div key={src.chunk_id} className="space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                  <span>
                    Citation [{src.citation_id}] · {src.document_name}
                    {src.page_number !== null ? ` (Page ${src.page_number})` : ""}
                  </span>
                  <span>Similarity: {(src.score * 100).toFixed(1)}%</span>
                </div>
                <p className="whitespace-pre-wrap leading-relaxed text-slate-800 dark:text-slate-200">
                  {src.supporting_text}
                </p>
              </div>
            ))}
        </div>
      )}
    </div>
  );
}
