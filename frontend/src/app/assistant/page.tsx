"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { CitationList } from "@/components/assistant/CitationList";
import { ConversationSidebar } from "@/components/assistant/ConversationSidebar";
import { RetrievalMetadataBadge } from "@/components/assistant/RetrievalMetadataBadge";
import { ErrorAlert, LoadingState } from "@/components/ui/StateCards";
import {
  ApiError,
  askAssistant,
  continueConversation,
  deleteConversation,
  getConversation,
  listConversationMessages,
  listConversations,
  listDocuments,
  updateConversation,
} from "@/lib/api/client";
import type {
  AskRequest,
  AskResponse,
  ConversationResponse,
  ConversationRetrievalMetadata,
  DocumentItem,
  MessageResponse,
  SourceCitation,
} from "@/types/api";

const CONVERSATIONS_PAGE_SIZE = 20;
const MESSAGES_PAGE_SIZE = 100;

const STARTER_PROMPTS = [
  "Summarize the key findings across my uploaded documents.",
  "What technical requirements or deadlines are mentioned?",
  "Compare the main procedures described in my files.",
];

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: SourceCitation[];
  metadata?: ConversationRetrievalMetadata | null;
}

function mapPersistedMessage(msg: MessageResponse): ChatMessage {
  return {
    id: msg.id,
    role: msg.role,
    content: msg.content,
    citations: msg.citations ?? [],
    metadata: msg.retrieval_metadata ?? null,
  };
}

function mapAskResponseMetadata(
  res: AskResponse
): ConversationRetrievalMetadata {
  return {
    grounded: res.grounded,
    insufficient_context: res.insufficient_context,
    retrieval_info: res.retrieval_info,
    generation_metadata: res.generation_metadata,
  };
}

function deriveConversationTitle(question: string, maxLength = 80): string {
  const normalized = question.trim().replace(/\s+/g, " ");
  if (!normalized) return "New Conversation";
  if (normalized.length <= maxLength) return normalized;
  return `${normalized.slice(0, maxLength - 3).trimEnd()}...`;
}

function AssistantWorkspace() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const urlConversationId = searchParams.get("conversation");

  // Sidebar state
  const [conversations, setConversations] = useState<ConversationResponse[]>([]);
  const [totalConversations, setTotalConversations] = useState(0);
  const [sidebarLoading, setSidebarLoading] = useState(true);
  const [sidebarLoadingMore, setSidebarLoadingMore] = useState(false);
  const [sidebarError, setSidebarError] = useState<string | null>(null);
  const [busyConversationId, setBusyConversationId] = useState<string | null>(null);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  // Active conversation & messages state
  const [activeConversation, setActiveConversation] =
    useState<ConversationResponse | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [totalMessages, setTotalMessages] = useState(0);
  const [earliestOffset, setEarliestOffset] = useState(0);
  const [messagesLoading, setMessagesLoading] = useState(false);
  const [loadingEarlierMessages, setLoadingEarlierMessages] = useState(false);

  // Composer & controls state
  const [question, setQuestion] = useState("");
  const [responseStyle, setResponseStyle] = useState<"concise" | "detailed">(
    "concise"
  );
  const [selectedDocId, setSelectedDocId] = useState<string>("");
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Race-condition & scroll refs
  const activeIdRef = useRef<string | null>(null);
  const loadedUrlIdRef = useRef<string | null>(null);
  const loadSeqRef = useRef(0);
  const sendSeqRef = useRef(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const shouldScrollToBottomRef = useRef(false);

  useEffect(() => {
    activeIdRef.current = activeConversation?.id ?? null;
  }, [activeConversation]);

  const fetchConversationsPage = useCallback(
    async (offset: number, append: boolean) => {
      if (append) {
        setSidebarLoadingMore(true);
      } else {
        setSidebarLoading(true);
        setSidebarError(null);
      }
      try {
        const res = await listConversations({
          limit: CONVERSATIONS_PAGE_SIZE,
          offset,
        });
        setTotalConversations(res.total);
        setConversations((prev) => {
          if (!append) return res.items;
          const seen = new Set(prev.map((c) => c.id));
          return [...prev, ...res.items.filter((c) => !seen.has(c.id))];
        });
        setSidebarError(null);
      } catch (err) {
        setSidebarError(
          err instanceof ApiError
            ? err.message
            : "Failed to load conversation history."
        );
      } finally {
        setSidebarLoading(false);
        setSidebarLoadingMore(false);
      }
    },
    []
  );

  // Initial load of sidebar conversations & document filter list
  useEffect(() => {
    let active = true;
    listConversations({ limit: CONVERSATIONS_PAGE_SIZE, offset: 0 })
      .then((res) => {
        if (!active) return;
        setTotalConversations(res.total);
        setConversations(res.items);
        setSidebarError(null);
      })
      .catch((err) => {
        if (!active) return;
        setSidebarError(
          err instanceof ApiError
            ? err.message
            : "Failed to load conversation history."
        );
      })
      .finally(() => {
        if (active) setSidebarLoading(false);
      });

    listDocuments()
      .then((res) => {
        if (active) setDocuments(res.items);
      })
      .catch(() => {
        // Non-blocking: document filter dropdown remains empty if unavailable
      });

    return () => {
      active = false;
    };
  }, []);

  const loadConversationById = useCallback(
    async (conversationId: string) => {
      const seq = ++loadSeqRef.current;
      loadedUrlIdRef.current = conversationId;
      setMessagesLoading(true);
      setError(null);

      try {
        const detail = await getConversation(conversationId, {
          limit: MESSAGES_PAGE_SIZE,
          offset: 0,
        });
        if (seq !== loadSeqRef.current) return;

        let loadedMessages = detail.messages;
        let startOffset = 0;

        // If conversation exceeds first page, fetch the most recent chronological window
        if (detail.total_messages > detail.messages.length) {
          startOffset = Math.max(0, detail.total_messages - MESSAGES_PAGE_SIZE);
          const tail = await listConversationMessages(conversationId, {
            limit: MESSAGES_PAGE_SIZE,
            offset: startOffset,
          });
          if (seq !== loadSeqRef.current) return;
          loadedMessages = tail.items;
        }

        shouldScrollToBottomRef.current = true;
        setActiveConversation(detail.conversation);
        setMessages(loadedMessages.map(mapPersistedMessage));
        setTotalMessages(detail.total_messages);
        setEarliestOffset(startOffset);

        // Ensure sidebar includes the loaded conversation metadata if not on current page
        setConversations((prev) => {
          const exists = prev.some((c) => c.id === detail.conversation.id);
          return exists
            ? prev.map((c) =>
                c.id === detail.conversation.id ? detail.conversation : c
              )
            : [detail.conversation, ...prev];
        });
      } catch (err) {
        if (seq !== loadSeqRef.current) return;
        loadedUrlIdRef.current = null;
        setActiveConversation(null);
        setMessages([]);
        setTotalMessages(0);
        setEarliestOffset(0);

        if (
          err instanceof ApiError &&
          (err.status === 404 || err.status === 422)
        ) {
          setError("Conversation not found or no longer accessible.");
          router.replace("/assistant", { scroll: false });
        } else {
          setError(
            err instanceof ApiError
              ? err.message
              : "Failed to load conversation messages."
          );
        }
      } finally {
        if (seq === loadSeqRef.current) {
          setMessagesLoading(false);
        }
      }
    },
    [router]
  );

  // Sync URL query param (?conversation=<id>) -> active conversation state
  useEffect(() => {
    const trimmed = urlConversationId?.trim() || null;
    let cancelled = false;

    if (!trimmed) {
      if (loadedUrlIdRef.current !== null || activeIdRef.current !== null) {
        loadSeqRef.current += 1;
        loadedUrlIdRef.current = null;
        Promise.resolve().then(() => {
          if (cancelled) return;
          setActiveConversation(null);
          setMessages([]);
          setTotalMessages(0);
          setEarliestOffset(0);
          setMessagesLoading(false);
        });
      }
      return () => {
        cancelled = true;
      };
    }

    if (trimmed === activeIdRef.current || trimmed === loadedUrlIdRef.current) {
      return;
    }

    Promise.resolve().then(() => {
      if (!cancelled) {
        void loadConversationById(trimmed);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [urlConversationId, loadConversationById]);

  useEffect(() => {
    if (shouldScrollToBottomRef.current) {
      shouldScrollToBottomRef.current = false;
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, sending]);

  const handleLoadEarlierMessages = async () => {
    if (!activeConversation || earliestOffset <= 0 || loadingEarlierMessages) {
      return;
    }
    const targetConvId = activeConversation.id;
    const nextOffset = Math.max(0, earliestOffset - MESSAGES_PAGE_SIZE);
    const fetchLimit = earliestOffset - nextOffset;
    setLoadingEarlierMessages(true);
    try {
      const older = await listConversationMessages(targetConvId, {
        limit: fetchLimit,
        offset: nextOffset,
      });
      if (activeIdRef.current !== targetConvId) return;
      setMessages((prev) => {
        const existingIds = new Set(prev.map((m) => m.id));
        const prepended = older.items
          .map(mapPersistedMessage)
          .filter((m) => !existingIds.has(m.id));
        return [...prepended, ...prev];
      });
      setEarliestOffset(nextOffset);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to load earlier messages."
      );
    } finally {
      setLoadingEarlierMessages(false);
    }
  };

  const handleNewConversation = useCallback(() => {
    loadSeqRef.current += 1;
    sendSeqRef.current += 1;
    activeIdRef.current = null;
    loadedUrlIdRef.current = null;
    setActiveConversation(null);
    setMessages([]);
    setTotalMessages(0);
    setEarliestOffset(0);
    setMessagesLoading(false);
    setSending(false);
    setError(null);
    if (urlConversationId) {
      router.push("/assistant", { scroll: false });
    }
    inputRef.current?.focus();
  }, [router, urlConversationId]);

  const handleSelectConversation = useCallback(
    (conversationId: string) => {
      if (sending) return;
      if (conversationId === activeIdRef.current) {
        setMobileSidebarOpen(false);
        return;
      }
      router.push(`/assistant?conversation=${encodeURIComponent(conversationId)}`, {
        scroll: false,
      });
    },
    [router, sending]
  );

  const handleRenameConversation = async (
    conversationId: string,
    newTitle: string
  ) => {
    setBusyConversationId(conversationId);
    setError(null);
    try {
      const updated = await updateConversation(conversationId, {
        title: newTitle,
      });
      setConversations((prev) =>
        prev.map((c) => (c.id === conversationId ? updated : c))
      );
      setActiveConversation((prev) =>
        prev && prev.id === conversationId ? updated : prev
      );
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to rename conversation."
      );
    } finally {
      setBusyConversationId(null);
    }
  };

  const handleDeleteConversation = async (conversationId: string) => {
    setBusyConversationId(conversationId);
    setError(null);
    try {
      await deleteConversation(conversationId);
      setConversations((prev) => prev.filter((c) => c.id !== conversationId));
      setTotalConversations((prev) => Math.max(0, prev - 1));

      if (activeIdRef.current === conversationId) {
        loadSeqRef.current += 1;
        activeIdRef.current = null;
        loadedUrlIdRef.current = null;
        setActiveConversation(null);
        setMessages([]);
        setTotalMessages(0);
        setEarliestOffset(0);
        router.replace("/assistant", { scroll: false });
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to delete conversation."
      );
    } finally {
      setBusyConversationId(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed || sending || messagesLoading) return;

    const currentConvId = activeConversation?.id ?? null;
    const submitSeq = ++sendSeqRef.current;
    const tempUserMsgId = `temp-u-${Date.now()}`;

    setError(null);
    shouldScrollToBottomRef.current = true;
    setMessages((prev) => [
      ...prev,
      {
        id: tempUserMsgId,
        role: "user",
        content: trimmed,
      },
    ]);
    setQuestion("");
    setSending(true);

    const askPayload: AskRequest = {
      question: trimmed,
      conversation_id: null,
      filters: selectedDocId ? { document_id: selectedDocId } : null,
      response_config: { response_style: responseStyle },
    };

    try {
      const res = currentConvId
        ? await continueConversation(currentConvId, {
            question: trimmed,
            filters: askPayload.filters,
            response_config: askPayload.response_config,
          })
        : await askAssistant(askPayload);

      if (submitSeq !== sendSeqRef.current) {
        void fetchConversationsPage(0, false);
        return;
      }

      const resolvedConvId =
        typeof res.conversation_id === "string"
          ? res.conversation_id.trim()
          : "";
      if (!resolvedConvId) {
        throw new Error(
          "Conversation identifier was missing from assistant response."
        );
      }

      loadedUrlIdRef.current = resolvedConvId;
      activeIdRef.current = resolvedConvId;

      const assistantMsg: ChatMessage = {
        id: `a-${Date.now()}`,
        role: "assistant",
        content: res.answer,
        citations: res.sources,
        metadata: mapAskResponseMetadata(res),
      };

      shouldScrollToBottomRef.current = true;
      setMessages((prev) => [...prev, assistantMsg]);
      setTotalMessages((prev) => prev + 2);

      const nowIso = new Date().toISOString();
      if (!currentConvId) {
        setActiveConversation({
          id: resolvedConvId,
          owner_id: "",
          workspace_id: null,
          title: deriveConversationTitle(trimmed),
          message_count: 2,
          created_at: nowIso,
          updated_at: nowIso,
        });
        router.replace(
          `/assistant?conversation=${encodeURIComponent(resolvedConvId)}`,
          { scroll: false }
        );
        // Hydrate exact server-derived conversation metadata (owner_id, workspace_id, title)
        void getConversation(resolvedConvId, { limit: 1, offset: 0 })
          .then((detail) => {
            if (activeIdRef.current === resolvedConvId) {
              setActiveConversation(detail.conversation);
            }
          })
          .catch(() => {});
      } else {
        setActiveConversation((prev) =>
          prev && prev.id === resolvedConvId
            ? {
                ...prev,
                message_count: prev.message_count + 2,
                updated_at: nowIso,
              }
            : prev
        );
      }

      // Refresh sidebar so backend-derived timestamps and message_count stay exact
      void fetchConversationsPage(0, false);
    } catch (err) {
      if (submitSeq !== sendSeqRef.current) return;

      // Roll back optimistic user message to match backend's atomic failed-turn rollback
      setMessages((prev) => prev.filter((m) => m.id !== tempUserMsgId));
      setQuestion((cur) => (cur.trim() ? cur : trimmed));

      if (err instanceof ApiError && err.status === 404 && currentConvId) {
        activeIdRef.current = null;
        loadedUrlIdRef.current = null;
        setActiveConversation(null);
        router.replace("/assistant", { scroll: false });
        setError("This conversation no longer exists.");
      } else {
        setError(
          err instanceof ApiError
            ? err.message
            : err instanceof Error && err.message
            ? err.message
            : "Failed to generate answer from KnowledgeOS."
        );
      }
    } finally {
      if (submitSeq === sendSeqRef.current) {
        setSending(false);
      }
    }
  };

  return (
    <div className="flex h-[calc(100vh-7rem)] gap-4 lg:h-[calc(100vh-3rem)]">
      <ConversationSidebar
        conversations={conversations}
        activeConversationId={activeConversation?.id ?? null}
        loading={sidebarLoading}
        error={sidebarError}
        busyConversationId={busyConversationId}
        hasMore={conversations.length < totalConversations}
        loadingMore={sidebarLoadingMore}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        onNewConversation={handleNewConversation}
        onSelectConversation={handleSelectConversation}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={handleDeleteConversation}
        onLoadMore={() => void fetchConversationsPage(conversations.length, true)}
        onRetry={() => void fetchConversationsPage(0, false)}
      />

      {/* Main Conversation Canvas */}
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        {/* Header & Controls */}
        <div className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800 dark:bg-slate-900">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setMobileSidebarOpen(true)}
                aria-label="Open conversation history"
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 lg:hidden dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              >
                History
              </button>
              <h1 className="truncate text-lg font-bold tracking-tight sm:text-xl">
                {activeConversation ? activeConversation.title : "AI Assistant"}
              </h1>
              {activeConversation?.workspace_id && (
                <span
                  className="shrink-0 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-medium text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300"
                  title={`Scoped to workspace ${activeConversation.workspace_id}`}
                >
                  Workspace scoped
                </span>
              )}
            </div>
            <p className="mt-0.5 truncate text-xs text-slate-500 dark:text-slate-400">
              {activeConversation
                ? `Saved thread · ${totalMessages} ${
                    totalMessages === 1 ? "message" : "messages"
                  }`
                : "New conversation (automatically saved to your workspace history)"}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedDocId}
              onChange={(e) => setSelectedDocId(e.target.value)}
              aria-label="Filter by document"
              disabled={sending}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="">All Documents</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.original_filename}
                </option>
              ))}
            </select>

            <select
              value={responseStyle}
              onChange={(e) =>
                setResponseStyle(e.target.value as "concise" | "detailed")
              }
              aria-label="Response style"
              disabled={sending}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="concise">Concise</option>
              <option value="detailed">Detailed</option>
            </select>

            <button
              type="button"
              onClick={handleNewConversation}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              New Conversation
            </button>
          </div>
        </div>

        {/* Chat Messages */}
        <div
          role="log"
          aria-live="polite"
          aria-label="Conversation messages"
          className="flex-1 space-y-4 overflow-y-auto rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
        >
          {messagesLoading ? (
            <div className="flex h-full items-center justify-center">
              <LoadingState label="Loading conversation history..." />
            </div>
          ) : messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center px-4 text-center">
              <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                {activeConversation
                  ? "This conversation has no messages yet"
                  : "Ask KnowledgeOS anything"}
              </h2>
              <p className="mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">
                Answers are grounded in your uploaded and embedded documents, with verifiable source citations and persistent thread history.
              </p>

              <div className="mt-5 flex max-w-xl flex-wrap justify-center gap-2">
                {STARTER_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => {
                      setQuestion(prompt);
                      inputRef.current?.focus();
                    }}
                    className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs text-slate-700 transition-colors hover:border-indigo-300 hover:bg-indigo-50/60 hover:text-indigo-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300 dark:hover:border-indigo-700 dark:hover:bg-indigo-950/40 dark:hover:text-indigo-100"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <>
              {earliestOffset > 0 && (
                <div className="flex justify-center pb-2">
                  <button
                    type="button"
                    disabled={loadingEarlierMessages}
                    onClick={() => void handleLoadEarlierMessages()}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                  >
                    {loadingEarlierMessages
                      ? "Loading earlier messages..."
                      : `Load earlier messages (${earliestOffset} remaining)`}
                  </button>
                </div>
              )}

              {messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex ${
                    msg.role === "user" ? "justify-end" : "justify-start"
                  }`}
                >
                  <div
                    className={`max-w-3xl rounded-2xl px-4 py-3 text-sm ${
                      msg.role === "user"
                        ? "bg-indigo-600 text-white"
                        : "border border-slate-200 bg-slate-50 text-slate-900 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-100"
                    }`}
                  >
                    <p className="whitespace-pre-wrap leading-relaxed">
                      {msg.content}
                    </p>
                    {msg.role === "assistant" && msg.citations && (
                      <CitationList sources={msg.citations} />
                    )}
                    {msg.role === "assistant" && (
                      <RetrievalMetadataBadge metadata={msg.metadata} />
                    )}
                  </div>
                </div>
              ))}
            </>
          )}

          {sending && (
            <div className="flex justify-start">
              <div className="flex items-center gap-2 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
                <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
                <span>Retrieving context and generating grounded answer...</span>
              </div>
            </div>
          )}
          <div ref={messagesEndRef} />
        </div>

        {error && <ErrorAlert message={error} />}

        {/* Input Bar */}
        <form onSubmit={handleSubmit} className="flex gap-2">
          <input
            ref={inputRef}
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder={
              activeConversation
                ? `Continue "${activeConversation.title}"...`
                : "Ask a question about your documents..."
            }
            disabled={sending || messagesLoading}
            className="flex-1 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm focus:border-indigo-500 focus:outline-none disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900"
          />
          <button
            type="submit"
            disabled={sending || messagesLoading || !question.trim()}
            className="rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-indigo-700 disabled:opacity-50"
          >
            {sending ? "Sending..." : "Send"}
          </button>
        </form>
      </div>
    </div>
  );
}

export default function AssistantPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-[calc(100vh-7rem)] items-center justify-center lg:h-[calc(100vh-3rem)]">
          <LoadingState label="Initializing AI Assistant..." />
        </div>
      }
    >
      <AssistantWorkspace />
    </Suspense>
  );
}
