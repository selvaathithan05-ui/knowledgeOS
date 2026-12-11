import type { DocumentItem } from "@/types/api";

export const EMBEDDING_POLL_INTERVAL_MS = 2500;
export const MAX_EMBEDDING_POLL_ATTEMPTS = 48; // 2 minutes max bounded polling

export type EmbeddingStatusTone =
  | "waiting"
  | "processing"
  | "ready"
  | "failed"
  | "unknown";

export interface EmbeddingStatusDisplay {
  rawStatus: string;
  label: string;
  tone: EmbeddingStatusTone;
  ariaLabel: string;
  isAnimated: boolean;
}

/**
 * Map backend embedding_status values onto stable, accessible UI labels.
 * Unknown or missing values fall back safely without throwing.
 */
export function getEmbeddingStatusDisplay(
  status: string | null | undefined
): EmbeddingStatusDisplay {
  const normalized = typeof status === "string" ? status.trim().toLowerCase() : "";

  switch (normalized) {
    case "pending":
      return {
        rawStatus: normalized,
        label: "Waiting",
        tone: "waiting",
        ariaLabel: "Embedding status: Waiting",
        isAnimated: false,
      };
    case "processing":
      return {
        rawStatus: normalized,
        label: "Processing",
        tone: "processing",
        ariaLabel: "Embedding status: Processing",
        isAnimated: true,
      };
    case "completed":
      return {
        rawStatus: normalized,
        label: "Ready",
        tone: "ready",
        ariaLabel: "Embedding status: Ready",
        isAnimated: false,
      };
    case "failed":
      return {
        rawStatus: normalized,
        label: "Failed",
        tone: "failed",
        ariaLabel: "Embedding status: Failed",
        isAnimated: false,
      };
    default:
      return {
        rawStatus: normalized || "unknown",
        label: "Unknown",
        tone: "unknown",
        ariaLabel: "Embedding status: Unknown",
        isAnimated: false,
      };
  }
}

export function isTerminalEmbeddingStatus(
  status: string | null | undefined
): boolean {
  const normalized = typeof status === "string" ? status.trim().toLowerCase() : "";
  return normalized === "completed" || normalized === "failed";
}

export function isDocumentPollingCandidate(
  doc: Pick<DocumentItem, "status" | "embedding_status">
): boolean {
  if (doc.status !== "completed") {
    return false;
  }
  const embedding =
    typeof doc.embedding_status === "string"
      ? doc.embedding_status.trim().toLowerCase()
      : "";
  return embedding === "pending" || embedding === "processing";
}

export function getPollingDocumentIds(
  docs: readonly Pick<DocumentItem, "id" | "status" | "embedding_status">[]
): string[] {
  return docs.filter(isDocumentPollingCandidate).map((d) => d.id);
}

/**
 * Produce a stable effect key for active polling candidates.
 * Returns "" when no documents need polling, or "<ids>#<generation>" so
 * manual Refresh Status cleanly restarts bounded polling even if the IDs match.
 */
export function buildPollingEffectKey(
  docs: readonly Pick<DocumentItem, "id" | "status" | "embedding_status">[],
  pollGeneration: number
): string {
  const ids = getPollingDocumentIds(docs);
  if (ids.length === 0) {
    return "";
  }
  return `${ids.join(",")}#${pollGeneration}`;
}

export function shouldAutoEmbedOnUpload(
  doc: Pick<DocumentItem, "status" | "embedding_status">
): boolean {
  if (doc.status !== "completed") {
    return false;
  }
  const embedding =
    typeof doc.embedding_status === "string"
      ? doc.embedding_status.trim().toLowerCase()
      : "";
  return embedding !== "completed" && embedding !== "processing";
}

export function markDocumentEmbeddingStarted(doc: DocumentItem): DocumentItem {
  return {
    ...doc,
    embedding_status: "processing",
    embedding_error: null,
  };
}

export function upsertDocumentItem(
  docs: readonly DocumentItem[],
  updated: DocumentItem
): DocumentItem[] {
  let found = false;
  const next = docs.map((d) => {
    if (d.id === updated.id) {
      found = true;
      return updated;
    }
    return d;
  });
  return found ? next : [updated, ...next];
}

/**
 * Update a document only if it still exists in state so in-flight polls
 * never resurrect a deleted row.
 */
export function updateExistingDocumentItem(
  docs: readonly DocumentItem[],
  updated: DocumentItem
): DocumentItem[] {
  return docs.map((d) => (d.id === updated.id ? updated : d));
}

export function formatSafeEmbeddingError(
  message: string | null | undefined,
  fallback = "Embedding generation failed. You can retry without re-uploading."
): string {
  if (typeof message !== "string") return fallback;
  const trimmed = message.trim();
  return trimmed || fallback;
}
