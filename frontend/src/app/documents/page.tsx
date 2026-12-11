"use client";

import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { DocumentTable } from "@/components/documents/DocumentTable";
import { DocumentUploader } from "@/components/documents/DocumentUploader";
import { ErrorAlert, LoadingState } from "@/components/ui/StateCards";
import {
  ApiError,
  deleteDocument,
  embedDocument,
  getDocument,
  listDocuments,
} from "@/lib/api/client";
import {
  buildPollingEffectKey,
  EMBEDDING_POLL_INTERVAL_MS,
  isTerminalEmbeddingStatus,
  markDocumentEmbeddingStarted,
  MAX_EMBEDDING_POLL_ATTEMPTS,
  shouldAutoEmbedOnUpload,
  updateExistingDocumentItem,
  upsertDocumentItem,
} from "@/lib/documents/embeddingLifecycle";
import type { DocumentItem } from "@/types/api";

export default function DocumentsPage() {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pollingNotice, setPollingNotice] = useState<string | null>(null);
  const [pollGeneration, setPollGeneration] = useState(0);
  const [busyIds, setBusyIds] = useState<Set<string>>(new Set());

  const mountedRef = useRef(true);
  const documentsRef = useRef<DocumentItem[]>([]);
  const initiatedAutoEmbedIdsRef = useRef<Set<string>>(new Set());
  const inFlightEmbedIdsRef = useRef<Set<string>>(new Set());
  const inFlightDeleteIdsRef = useRef<Set<string>>(new Set());
  const pollAttemptsRef = useRef<Map<string, number>>(new Map());
  const timedOutPollIdsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    documentsRef.current = documents;
  }, [documents]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadDocsData = useCallback(async () => {
    try {
      const res = await listDocuments();
      if (!mountedRef.current) return;
      setDocuments(res.items);
      setError(null);
      setPollingNotice(null);
      timedOutPollIdsRef.current.clear();
      pollAttemptsRef.current.clear();
      setPollGeneration((prev) => prev + 1);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(err instanceof ApiError ? err.message : "Failed to load documents.");
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, []);

  const fetchDocs = useCallback(() => {
    setLoading(true);
    setError(null);
    void loadDocsData();
  }, [loadDocsData]);

  useEffect(() => {
    let active = true;
    listDocuments()
      .then((res) => {
        if (!active) return;
        setDocuments(res.items);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof ApiError ? err.message : "Failed to load documents.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const setBusy = useCallback((id: string, active: boolean) => {
    setBusyIds((prev) => {
      const next = new Set(prev);
      if (active) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  const triggerEmbedding = useCallback(
    async (id: string) => {
      if (inFlightEmbedIdsRef.current.has(id)) {
        return;
      }

      const previousDoc = documentsRef.current.find((d) => d.id === id) ?? null;
      inFlightEmbedIdsRef.current.add(id);
      timedOutPollIdsRef.current.delete(id);
      pollAttemptsRef.current.delete(id);
      setActionError(null);
      setPollingNotice(null);
      setBusy(id, true);
      setDocuments((prev) =>
        prev.map((d) => (d.id === id ? markDocumentEmbeddingStarted(d) : d))
      );

      try {
        const updated = await embedDocument(id, false);
        if (!mountedRef.current) return;
        setDocuments((prev) => upsertDocumentItem(prev, updated));
      } catch (err) {
        if (!mountedRef.current) return;
        setActionError(
          err instanceof ApiError
            ? err.message
            : "Failed to generate embeddings. You can retry without re-uploading."
        );
        // Reconcile from backend so database-persisted failure reasons appear accurately,
        // while never falsely marking a document failed on transient network errors.
        try {
          const latest = await getDocument(id);
          if (!mountedRef.current) return;
          setDocuments((prev) => upsertDocumentItem(prev, latest));
        } catch {
          if (!mountedRef.current) return;
          if (previousDoc) {
            setDocuments((prev) => upsertDocumentItem(prev, previousDoc));
          }
        }
      } finally {
        inFlightEmbedIdsRef.current.delete(id);
        if (mountedRef.current) {
          setBusy(id, false);
        }
      }
    },
    [setBusy]
  );

  const handleUploaded = useCallback(
    (doc: DocumentItem) => {
      setDocuments((prev) => upsertDocumentItem(prev, doc));
      if (
        shouldAutoEmbedOnUpload(doc) &&
        !initiatedAutoEmbedIdsRef.current.has(doc.id)
      ) {
        initiatedAutoEmbedIdsRef.current.add(doc.id);
        void triggerEmbedding(doc.id);
      }
    },
    [triggerEmbedding]
  );

  const handleEmbed = useCallback(
    (id: string) => {
      initiatedAutoEmbedIdsRef.current.add(id);
      void triggerEmbedding(id);
    },
    [triggerEmbedding]
  );

  const handleDelete = useCallback(
    async (id: string) => {
      if (inFlightDeleteIdsRef.current.has(id)) {
        return;
      }
      inFlightDeleteIdsRef.current.add(id);
      setActionError(null);
      setBusy(id, true);
      try {
        await deleteDocument(id);
        if (!mountedRef.current) return;
        initiatedAutoEmbedIdsRef.current.delete(id);
        pollAttemptsRef.current.delete(id);
        timedOutPollIdsRef.current.delete(id);
        setDocuments((prev) => prev.filter((d) => d.id !== id));
      } catch (err) {
        if (!mountedRef.current) return;
        setActionError(
          err instanceof ApiError ? err.message : "Failed to delete document."
        );
      } finally {
        inFlightDeleteIdsRef.current.delete(id);
        if (mountedRef.current) {
          setBusy(id, false);
        }
      }
    },
    [setBusy]
  );

  // Key polling on non-terminal documents + pollGeneration so Refresh Status restarts a fresh cycle.
  const activePollIdsKey = useMemo(
    () => buildPollingEffectKey(documents, pollGeneration),
    [documents, pollGeneration]
  );

  useEffect(() => {
    if (!activePollIdsKey) {
      return;
    }

    const [idsSegment] = activePollIdsKey.split("#");
    const controller = new AbortController();
    const targetIds = idsSegment.split(",").filter(Boolean);
    let cancelled = false;
    let timerId: ReturnType<typeof setTimeout> | null = null;

    const pollOnce = async () => {
      if (cancelled || controller.signal.aborted || !mountedRef.current) return;

      for (const id of targetIds) {
        if (cancelled || controller.signal.aborted || !mountedRef.current) return;
        if (
          inFlightEmbedIdsRef.current.has(id) ||
          inFlightDeleteIdsRef.current.has(id) ||
          timedOutPollIdsRef.current.has(id)
        ) {
          continue;
        }

        const nextAttempt = (pollAttemptsRef.current.get(id) ?? 0) + 1;
        pollAttemptsRef.current.set(id, nextAttempt);

        try {
          const latest = await getDocument(id, controller.signal);
          if (cancelled || controller.signal.aborted || !mountedRef.current) {
            return;
          }
          // Skip stale poll responses if embedding or deletion started while request was in flight.
          if (
            inFlightEmbedIdsRef.current.has(id) ||
            inFlightDeleteIdsRef.current.has(id)
          ) {
            continue;
          }
          setDocuments((prev) => updateExistingDocumentItem(prev, latest));
          if (isTerminalEmbeddingStatus(latest.embedding_status)) {
            pollAttemptsRef.current.delete(id);
            timedOutPollIdsRef.current.delete(id);
          } else if (nextAttempt >= MAX_EMBEDDING_POLL_ATTEMPTS) {
            timedOutPollIdsRef.current.add(id);
            setPollingNotice(
              "Embedding is still running in the background. Use Refresh Status to check again."
            );
          }
        } catch (err) {
          if (cancelled || controller.signal.aborted || !mountedRef.current) {
            return;
          }
          if (inFlightDeleteIdsRef.current.has(id)) {
            continue;
          }
          // Keep current state intact on transient network/abort errors; only cap total attempts.
          if (err instanceof ApiError && err.status === 404) {
            setDocuments((prev) => prev.filter((d) => d.id !== id));
            pollAttemptsRef.current.delete(id);
            continue;
          }
          if (nextAttempt >= MAX_EMBEDDING_POLL_ATTEMPTS) {
            timedOutPollIdsRef.current.add(id);
            setPollingNotice(
              "Unable to confirm embedding completion automatically right now. Use Refresh Status to check again."
            );
          }
        }
      }

      if (!cancelled && !controller.signal.aborted && mountedRef.current) {
        const stillNeedsPoll = targetIds.some((id) => {
          const doc = documentsRef.current.find((d) => d.id === id);
          return (
            doc &&
            !isTerminalEmbeddingStatus(doc.embedding_status) &&
            !timedOutPollIdsRef.current.has(id)
          );
        });
        if (stillNeedsPoll) {
          timerId = setTimeout(() => {
            void pollOnce();
          }, EMBEDDING_POLL_INTERVAL_MS);
        }
      }
    };

    timerId = setTimeout(() => {
      void pollOnce();
    }, EMBEDDING_POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      controller.abort();
      if (timerId !== null) {
        clearTimeout(timerId);
      }
    };
  }, [activePollIdsKey]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Documents</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Upload PDF or TXT documents, automatically generate vector embeddings, or remove files.
        </p>
      </div>

      <DocumentUploader onUploaded={handleUploaded} />

      {actionError && <ErrorAlert message={actionError} />}

      {pollingNotice && (
        <div
          role="status"
          className="flex flex-col gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800 sm:flex-row sm:items-center sm:justify-between dark:border-amber-900/70 dark:bg-amber-950/40 dark:text-amber-200"
        >
          <p>{pollingNotice}</p>
          <button
            type="button"
            onClick={() => void loadDocsData()}
            className="shrink-0 rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-900/40 dark:text-amber-200"
          >
            Refresh Status
          </button>
        </div>
      )}

      {loading ? (
        <LoadingState label="Loading documents..." />
      ) : error ? (
        <ErrorAlert message={error} onRetry={fetchDocs} />
      ) : (
        <DocumentTable
          documents={documents}
          busyIds={busyIds}
          onEmbed={handleEmbed}
          onDelete={handleDelete}
        />
      )}
    </div>
  );
}
