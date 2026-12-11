"use client";

import React, { useMemo, useState } from "react";
import { EmbeddingStatusBadge } from "@/components/documents/EmbeddingStatusBadge";
import { EmptyState, StatusBadge } from "@/components/ui/StateCards";
import { formatBytes, formatDate } from "@/lib/utils/format";
import type { DocumentItem } from "@/types/api";

const PAGE_SIZE = 10;

export function DocumentTable({
  documents,
  busyIds,
  onEmbed,
  onDelete,
}: {
  documents: DocumentItem[];
  busyIds: Set<string>;
  onEmbed: (id: string) => void;
  onDelete: (id: string) => void;
}) {
  const [filterText, setFilterText] = useState("");
  const [page, setPage] = useState(1);

  const filtered = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    if (!q) return documents;
    return documents.filter(
      (d) =>
        d.original_filename.toLowerCase().includes(q) ||
        d.file_type.toLowerCase().includes(q) ||
        d.status.toLowerCase().includes(q) ||
        d.embedding_status.toLowerCase().includes(q)
    );
  }, [documents, filterText]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageItems = useMemo(
    () => filtered.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE),
    [filtered, safePage]
  );

  if (documents.length === 0) {
    return (
      <EmptyState
        title="No documents uploaded yet"
        description="Upload a PDF or TXT file above to extract text, split chunks, and prepare it for embedding."
      />
    );
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800">
        <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
          Uploaded Documents ({filtered.length})
        </h2>
        <input
          type="search"
          value={filterText}
          onChange={(e) => {
            setFilterText(e.target.value);
            setPage(1);
          }}
          placeholder="Filter by filename, type, status..."
          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none sm:w-64 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        />
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
            <tr>
              <th className="px-4 py-3 font-semibold">Filename</th>
              <th className="px-4 py-3 font-semibold">Type / Size</th>
              <th className="px-4 py-3 font-semibold">Pages / Chunks</th>
              <th className="px-4 py-3 font-semibold">Ingestion</th>
              <th className="px-4 py-3 font-semibold">Embeddings</th>
              <th className="px-4 py-3 font-semibold">Uploaded</th>
              <th className="px-4 py-3 text-right font-semibold">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {pageItems.map((doc) => {
              const isBusy = busyIds.has(doc.id);
              return (
                <tr
                  key={doc.id}
                  className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                >
                  <td className="px-4 py-3">
                    <p className="font-medium text-slate-900 dark:text-slate-100">
                      {doc.original_filename}
                    </p>
                    {(doc.error_message || doc.embedding_error) && (
                      <p className="mt-0.5 text-[11px] text-rose-600 dark:text-rose-400">
                        {doc.embedding_error || doc.error_message}
                      </p>
                    )}
                  </td>
                  <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                    <span className="uppercase">{doc.file_type}</span> ·{" "}
                    {formatBytes(doc.file_size)}
                  </td>
                  <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                    {doc.page_count}p / {doc.chunk_count}c
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge label={doc.status} />
                  </td>
                  <td className="px-4 py-3">
                    <EmbeddingStatusBadge
                      status={doc.embedding_status}
                      errorMessage={doc.embedding_error}
                      embeddedChunkCount={doc.embedded_chunk_count}
                      chunkCount={doc.chunk_count}
                      showCoverage={
                        doc.status === "completed" && doc.chunk_count > 0
                      }
                    />
                  </td>
                  <td className="px-4 py-3 text-slate-500 dark:text-slate-400">
                    {formatDate(doc.created_at)}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex items-center gap-2">
                      {doc.status === "completed" &&
                        doc.embedding_status !== "completed" && (() => {
                          const isProcessing =
                            isBusy || doc.embedding_status === "processing";
                          const isFailed = doc.embedding_status === "failed";
                          return (
                            <button
                              type="button"
                              disabled={isProcessing}
                              aria-label={
                                isFailed
                                  ? `Retry embedding for ${doc.original_filename}`
                                  : `Generate embeddings for ${doc.original_filename}`
                              }
                              onClick={() => onEmbed(doc.id)}
                              className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-medium text-white disabled:opacity-50 ${
                                isFailed
                                  ? "bg-rose-600 hover:bg-rose-700"
                                  : "bg-indigo-600 hover:bg-indigo-700"
                              }`}
                            >
                              {isProcessing && (
                                <span
                                  aria-hidden="true"
                                  className="h-2.5 w-2.5 animate-spin rounded-full border-2 border-white border-t-transparent"
                                />
                              )}
                              <span>
                                {isProcessing
                                  ? "Processing..."
                                  : isFailed
                                  ? "Retry"
                                  : "Embed"}
                              </span>
                            </button>
                          );
                        })()}
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => onDelete(doc.id)}
                        className="rounded-md border border-rose-200 px-2.5 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/40"
                      >
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {totalPages > 1 && (
        <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-400">
          <span>
            Page {safePage} of {totalPages}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded border border-slate-300 px-2.5 py-1 disabled:opacity-40 dark:border-slate-700"
            >
              Prev
            </button>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="rounded border border-slate-300 px-2.5 py-1 disabled:opacity-40 dark:border-slate-700"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
