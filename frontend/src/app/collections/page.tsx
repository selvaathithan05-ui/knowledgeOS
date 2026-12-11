"use client";

import React, { useCallback, useEffect, useState } from "react";
import { EmbeddingStatusBadge } from "@/components/documents/EmbeddingStatusBadge";
import {
  EmptyState,
  ErrorAlert,
  LoadingState,
  StatusBadge,
} from "@/components/ui/StateCards";
import {
  ApiError,
  embedDocument,
  getDatabaseHealth,
  listDocuments,
} from "@/lib/api/client";
import type { DatabaseHealthResponse, DocumentItem } from "@/types/api";

export default function CollectionsPage() {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [dbHealth, setDbHealth] = useState<DatabaseHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const fetchCollectionData = useCallback(async () => {
    try {
      const [docsRes, dbRes] = await Promise.allSettled([
        listDocuments(),
        getDatabaseHealth(),
      ]);
      if (docsRes.status === "fulfilled") {
        setDocuments(docsRes.value.items);
      } else {
        throw docsRes.reason;
      }
      if (dbRes.status === "fulfilled") setDbHealth(dbRes.value);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load collection data."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadData = useCallback(() => {
    setLoading(true);
    setError(null);
    void fetchCollectionData();
  }, [fetchCollectionData]);

  useEffect(() => {
    let active = true;
    Promise.allSettled([listDocuments(), getDatabaseHealth()])
      .then(([docsRes, dbRes]) => {
        if (!active) return;
        if (docsRes.status === "fulfilled") {
          setDocuments(docsRes.value.items);
          setError(null);
        } else {
          const reason = docsRes.reason;
          setError(
            reason instanceof ApiError ? reason.message : "Failed to load collection data."
          );
        }
        if (dbRes.status === "fulfilled") setDbHealth(dbRes.value);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleEmbed = async (docId: string) => {
    setBusyId(docId);
    setError(null);
    try {
      const updated = await embedDocument(docId);
      setDocuments((prev) => prev.map((d) => (d.id === docId ? updated : d)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Embedding failed.");
    } finally {
      setBusyId(null);
    }
  };

  const totalVectors = documents.reduce(
    (sum, d) => sum + (d.embedded_chunk_count || 0),
    0
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Collections</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Inspect Qdrant vector store status and per-document embedding coverage.
        </p>
      </div>

      {loading ? (
        <LoadingState label="Checking vector store status..." />
      ) : error ? (
        <ErrorAlert message={error} onRetry={loadData} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <p className="text-xs font-medium text-slate-500">Qdrant Status</p>
              <div className="mt-2">
                <StatusBadge label={dbHealth?.qdrant || "unavailable"} />
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <p className="text-xs font-medium text-slate-500">
                Collection Name
              </p>
              <p className="mt-2 font-mono text-sm font-semibold">
                knowledgeos_chunks
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <p className="text-xs font-medium text-slate-500">
                Embedded Vectors
              </p>
              <p className="mt-2 text-2xl font-bold">{totalVectors}</p>
            </div>
          </div>

          {documents.length === 0 ? (
            <EmptyState
              title="No documents to index"
              description="Upload documents first to generate embeddings and populate Qdrant."
            />
          ) : (
            <div className="rounded-xl border border-slate-200 bg-white divide-y divide-slate-200 dark:border-slate-800 dark:bg-slate-900 dark:divide-slate-800">
              {documents.map((doc) => (
                <div
                  key={doc.id}
                  className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="text-sm font-medium">{doc.original_filename}</p>
                    <p className="text-xs text-slate-500">
                      {doc.embedded_chunk_count} / {doc.chunk_count} chunks embedded
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <EmbeddingStatusBadge
                      status={doc.embedding_status}
                      errorMessage={doc.embedding_error}
                    />
                    {doc.status === "completed" &&
                      doc.embedding_status !== "completed" && (
                        <button
                          type="button"
                          disabled={busyId === doc.id || doc.embedding_status === "processing"}
                          onClick={() => handleEmbed(doc.id)}
                          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                        >
                          {busyId === doc.id || doc.embedding_status === "processing"
                            ? "Processing..."
                            : doc.embedding_status === "failed"
                            ? "Retry"
                            : "Embed Now"}
                        </button>
                      )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
