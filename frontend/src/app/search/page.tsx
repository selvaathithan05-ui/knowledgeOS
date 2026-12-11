"use client";

import React, { useEffect, useState } from "react";
import { EmptyState, ErrorAlert, LoadingState } from "@/components/ui/StateCards";
import { ApiError, listDocuments, searchDocuments } from "@/lib/api/client";
import type { DocumentItem, SearchResponse } from "@/types/api";

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [scoreThreshold, setScoreThreshold] = useState(0.0);
  const [documentId, setDocumentId] = useState("");
  const [fileType, setFileType] = useState("");
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listDocuments()
      .then((res) => setDocuments(res.items))
      .catch(() => {});
  }, []);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) {
      setError("Please enter a search query.");
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const filters =
        documentId || fileType
          ? {
              document_id: documentId || null,
              file_type: fileType || null,
            }
          : null;

      const res = await searchDocuments({
        query: trimmed,
        top_k: topK,
        score_threshold: scoreThreshold,
        filters,
      });
      setResponse(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Semantic search failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Semantic Search</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Search across embedded document chunks using vector similarity in Qdrant.
        </p>
      </div>

      <form
        onSubmit={handleSearch}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="flex flex-col gap-3 sm:flex-row">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by meaning, e.g. 'How are PDFs chunked?'"
            className="flex-1 rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950"
          />
          <button
            type="submit"
            disabled={loading}
            className="rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {loading ? "Searching..." : "Search"}
          </button>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
            Top-K Results ({topK})
            <input
              type="range"
              min={1}
              max={20}
              value={topK}
              onChange={(e) => setTopK(Number(e.target.value))}
              className="mt-1.5 block w-full"
            />
          </label>

          <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
            Min Similarity ({scoreThreshold.toFixed(2)})
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={scoreThreshold}
              onChange={(e) => setScoreThreshold(Number(e.target.value))}
              className="mt-1.5 block w-full"
            />
          </label>

          <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
            Document Filter
            <select
              value={documentId}
              onChange={(e) => setDocumentId(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="">All Documents</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.original_filename}
                </option>
              ))}
            </select>
          </label>

          <label className="text-xs font-medium text-slate-600 dark:text-slate-300">
            File Type
            <select
              value={fileType}
              onChange={(e) => setFileType(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="">All Types</option>
              <option value="pdf">PDF</option>
              <option value="txt">TXT</option>
            </select>
          </label>
        </div>
      </form>

      {error && <ErrorAlert message={error} />}

      {loading ? (
        <LoadingState label="Searching Qdrant vectors..." />
      ) : response ? (
        response.results.length === 0 ? (
          <EmptyState
            title="No matching chunks found"
            description="Try lowering the similarity threshold or indexing more documents."
          />
        ) : (
          <div className="space-y-3">
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Found {response.total_results} result(s) in {response.execution_time_ms} ms
            </p>
            {response.results.map((item) => (
              <div
                key={item.chunk_id}
                className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2 text-xs dark:border-slate-800">
                  <span className="font-semibold text-slate-900 dark:text-slate-100">
                    {item.document_name}
                    {item.page_number !== null ? ` · Page ${item.page_number}` : ""}
                  </span>
                  <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                    Score: {(item.score * 100).toFixed(1)}%
                  </span>
                </div>
                <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed text-slate-700 dark:text-slate-200">
                  {item.content}
                </p>
              </div>
            ))}
          </div>
        )
      ) : null}
    </div>
  );
}
