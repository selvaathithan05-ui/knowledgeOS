"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { RecentConversations } from "@/components/dashboard/RecentConversations";
import {
  EmptyState,
  ErrorAlert,
  LoadingState,
  StatusBadge,
} from "@/components/ui/StateCards";
import {
  ApiError,
  getDatabaseHealth,
  getHealth,
  listConversations,
  listDocuments,
} from "@/lib/api/client";
import { formatBytes, formatDate } from "@/lib/utils/format";
import type {
  ConversationResponse,
  DatabaseHealthResponse,
  DocumentItem,
  HealthResponse,
} from "@/types/api";

export default function DashboardPage() {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [dbHealth, setDbHealth] = useState<DatabaseHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [recentConversations, setRecentConversations] = useState<
    ConversationResponse[]
  >([]);
  const [conversationsTotal, setConversationsTotal] = useState(0);
  const [conversationsLoading, setConversationsLoading] = useState(true);
  const [conversationsError, setConversationsError] = useState<string | null>(
    null
  );

  const fetchRecentConversations = useCallback(async () => {
    try {
      const res = await listConversations({ limit: 5, offset: 0 });
      setRecentConversations(res.items);
      setConversationsTotal(res.total);
      setConversationsError(null);
    } catch (err) {
      setConversationsError(
        err instanceof ApiError
          ? err.message
          : "Unable to load recent conversations."
      );
    } finally {
      setConversationsLoading(false);
    }
  }, []);

  const retryConversations = useCallback(() => {
    setConversationsLoading(true);
    setConversationsError(null);
    void fetchRecentConversations();
  }, [fetchRecentConversations]);

  const fetchDashboardData = useCallback(async () => {
    try {
      const [docsRes, healthRes, dbRes] = await Promise.allSettled([
        listDocuments(),
        getHealth(),
        getDatabaseHealth(),
      ]);

      if (docsRes.status === "fulfilled") {
        setDocuments(docsRes.value.items);
      } else {
        throw docsRes.reason;
      }

      if (healthRes.status === "fulfilled") setHealth(healthRes.value);
      if (dbRes.status === "fulfilled") setDbHealth(dbRes.value);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to load dashboard data from backend."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDashboard = useCallback(() => {
    setLoading(true);
    setError(null);
    void fetchDashboardData();
    retryConversations();
  }, [fetchDashboardData, retryConversations]);

  useEffect(() => {
    let active = true;
    Promise.allSettled([listDocuments(), getHealth(), getDatabaseHealth()])
      .then(([docsRes, healthRes, dbRes]) => {
        if (!active) return;
        if (docsRes.status === "fulfilled") {
          setDocuments(docsRes.value.items);
          setError(null);
        } else {
          const reason = docsRes.reason;
          setError(
            reason instanceof ApiError
              ? reason.message
              : "Unable to load dashboard data from backend."
          );
        }
        if (healthRes.status === "fulfilled") setHealth(healthRes.value);
        if (dbRes.status === "fulfilled") setDbHealth(dbRes.value);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    listConversations({ limit: 5, offset: 0 })
      .then((res) => {
        if (!active) return;
        setRecentConversations(res.items);
        setConversationsTotal(res.total);
        setConversationsError(null);
      })
      .catch((err) => {
        if (!active) return;
        setConversationsError(
          err instanceof ApiError
            ? err.message
            : "Unable to load recent conversations."
        );
      })
      .finally(() => {
        if (active) setConversationsLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const stats = useMemo(() => {
    const total = documents.length;
    const processed = documents.filter((d) => d.status === "completed").length;
    const embedded = documents.filter((d) => d.embedding_status === "completed").length;
    const totalChunks = documents.reduce((sum, d) => sum + (d.chunk_count || 0), 0);
    return { total, processed, embedded, totalChunks };
  }, [documents]);

  const recentDocs = useMemo(() => documents.slice(0, 5), [documents]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Dashboard</h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Live overview of your uploaded documents, embedding pipeline, and services.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            href="/documents"
            className="rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            Upload Document
          </Link>
          <Link
            href="/assistant"
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Ask AI Assistant
          </Link>
          <Link
            href="/search"
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Semantic Search
          </Link>
        </div>
      </div>

      {loading ? (
        <LoadingState label="Loading dashboard metrics..." />
      ) : error ? (
        <ErrorAlert message={error} onRetry={loadDashboard} />
      ) : (
        <>
          {/* Real Statistics Cards */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                Total Documents
              </p>
              <p className="mt-2 text-3xl font-bold">{stats.total}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                Ingestion Completed
              </p>
              <p className="mt-2 text-3xl font-bold">{stats.processed}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                Embedded in Qdrant
              </p>
              <p className="mt-2 text-3xl font-bold">{stats.embedded}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                Total Chunks Indexed
              </p>
              <p className="mt-2 text-3xl font-bold">{stats.totalChunks}</p>
            </div>
          </div>

          {/* Service Health Row */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-xs font-semibold">FastAPI Backend</span>
              <StatusBadge label={health?.status || "unavailable"} />
            </div>
            <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-xs font-semibold">PostgreSQL</span>
              <StatusBadge label={dbHealth?.postgres || "unavailable"} />
            </div>
            <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <span className="text-xs font-semibold">Qdrant Vector DB</span>
              <StatusBadge label={dbHealth?.qdrant || "unavailable"} />
            </div>
          </div>

          {/* Recent Activity: Documents & Conversations */}
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            {recentDocs.length === 0 ? (
              <EmptyState
                title="Your knowledge base is empty"
                description="Upload your first PDF or TXT document to start indexing chunks and asking grounded questions."
                action={
                  <Link
                    href="/documents"
                    className="inline-block rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    Go to Documents
                  </Link>
                }
              />
            ) : (
              <section
                aria-labelledby="recent-documents-heading"
                className="rounded-xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
                  <h2 id="recent-documents-heading" className="text-sm font-semibold">
                    Recent Documents
                  </h2>
                  <Link
                    href="/documents"
                    className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                  >
                    View all
                  </Link>
                </div>
                <div className="divide-y divide-slate-200 dark:divide-slate-800">
                  {recentDocs.map((doc) => (
                    <div
                      key={doc.id}
                      className="flex flex-col gap-2 px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">
                          {doc.original_filename}
                        </p>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                          {doc.file_type.toUpperCase()} · {formatBytes(doc.file_size)} ·{" "}
                          {doc.chunk_count} chunks · {formatDate(doc.created_at)}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <StatusBadge label={doc.status} />
                        <StatusBadge label={doc.embedding_status} />
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            )}

            <RecentConversations
              conversations={recentConversations}
              total={conversationsTotal}
              loading={conversationsLoading}
              error={conversationsError}
              onRetry={retryConversations}
            />
          </div>
        </>
      )}
    </div>
  );
}
