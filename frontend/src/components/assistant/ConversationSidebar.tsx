"use client";

import React, { useEffect, useMemo, useState } from "react";
import { ErrorAlert } from "@/components/ui/StateCards";
import {
  formatDate,
  formatRelativeTime,
  getConversationTimeBucket,
  type ConversationTimeBucket,
} from "@/lib/utils/format";
import type { ConversationResponse } from "@/types/api";

const BUCKET_ORDER: ConversationTimeBucket[] = [
  "Today",
  "Yesterday",
  "Previous 7 Days",
  "Earlier",
];

export interface ConversationSidebarProps {
  conversations: ConversationResponse[];
  activeConversationId: string | null;
  loading: boolean;
  error: string | null;
  busyConversationId?: string | null;
  hasMore?: boolean;
  loadingMore?: boolean;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onNewConversation: () => void;
  onSelectConversation: (conversationId: string) => void;
  onRenameConversation?: (
    conversationId: string,
    newTitle: string
  ) => Promise<void> | void;
  onDeleteConversation?: (conversationId: string) => Promise<void> | void;
  onLoadMore?: () => void;
  onRetry?: () => void;
}

export function ConversationSidebar({
  conversations,
  activeConversationId,
  loading,
  error,
  busyConversationId = null,
  hasMore = false,
  loadingMore = false,
  mobileOpen,
  onCloseMobile,
  onNewConversation,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onLoadMore,
  onRetry,
}: ConversationSidebarProps) {
  const [filterQuery, setFilterQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  useEffect(() => {
    if (!mobileOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseMobile();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileOpen, onCloseMobile]);

  const filteredConversations = useMemo(() => {
    const q = filterQuery.trim().toLowerCase();
    if (!q) return conversations;
    return conversations.filter((c) => c.title.toLowerCase().includes(q));
  }, [conversations, filterQuery]);

  const grouped = useMemo(() => {
    const map = new Map<ConversationTimeBucket, ConversationResponse[]>();
    for (const conv of filteredConversations) {
      const bucket = getConversationTimeBucket(conv.updated_at);
      const list = map.get(bucket);
      if (list) list.push(conv);
      else map.set(bucket, [conv]);
    }
    return BUCKET_ORDER.filter((b) => map.has(b)).map((bucket) => ({
      bucket,
      items: map.get(bucket)!,
    }));
  }, [filteredConversations]);

  const startRename = (conv: ConversationResponse) => {
    setConfirmDeleteId(null);
    setEditingId(conv.id);
    setDraftTitle(conv.title);
  };

  const cancelRename = () => {
    setEditingId(null);
    setDraftTitle("");
  };

  const commitRename = async (conv: ConversationResponse) => {
    const trimmed = draftTitle.trim();
    if (!trimmed || trimmed === conv.title || !onRenameConversation) {
      cancelRename();
      return;
    }
    await onRenameConversation(conv.id, trimmed);
    cancelRename();
  };

  const handleConfirmDelete = async (conversationId: string) => {
    if (!onDeleteConversation) return;
    await onDeleteConversation(conversationId);
    setConfirmDeleteId(null);
  };

  const renderPanelContent = (isMobileDrawer: boolean) => (
    <div className="flex h-full flex-col">
      {/* Header + Primary Action */}
      <div className="border-b border-slate-200 p-3.5 dark:border-slate-800">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              Conversations
            </h2>
            {conversations.length > 0 && (
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                {conversations.length}
              </span>
            )}
          </div>
          {isMobileDrawer && (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close conversation history"
              className="rounded-lg px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:text-slate-400 dark:hover:bg-slate-800"
            >
              Close
            </button>
          )}
        </div>

        <button
          type="button"
          onClick={() => {
            onNewConversation();
            if (isMobileDrawer) onCloseMobile();
          }}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white shadow-xs transition-colors hover:bg-indigo-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-slate-900"
        >
          <span aria-hidden="true" className="text-sm leading-none">
            +
          </span>
          New Conversation
        </button>

        {conversations.length > 0 && (
          <div className="relative mt-2.5">
            <input
              type="search"
              value={filterQuery}
              onChange={(e) => setFilterQuery(e.target.value)}
              placeholder="Filter conversations..."
              aria-label="Filter conversations"
              className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:focus:bg-slate-900"
            />
          </div>
        )}
      </div>

      {/* Scrollable Thread List */}
      <div className="flex-1 overflow-y-auto p-2.5">
        {loading && conversations.length === 0 ? (
          <div
            role="status"
            aria-label="Loading conversations"
            className="space-y-2 p-1"
          >
            {[0, 1, 2, 3].map((idx) => (
              <div
                key={idx}
                className="animate-pulse rounded-lg border border-slate-100 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-950/60"
              >
                <div className="h-3.5 w-3/4 rounded bg-slate-200 dark:bg-slate-800" />
                <div className="mt-2 h-2.5 w-1/3 rounded bg-slate-200/80 dark:bg-slate-800/80" />
              </div>
            ))}
          </div>
        ) : error ? (
          <div className="p-1">
            <ErrorAlert message={error} onRetry={onRetry} />
          </div>
        ) : conversations.length === 0 ? (
          <div className="flex h-full min-h-[160px] flex-col items-center justify-center px-4 py-8 text-center">
            <p className="text-xs font-semibold text-slate-700 dark:text-slate-200">
              No saved conversations yet
            </p>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
              Start a conversation above or send your first question to persist a thread.
            </p>
          </div>
        ) : filteredConversations.length === 0 ? (
          <div className="px-3 py-8 text-center">
            <p className="text-xs font-medium text-slate-600 dark:text-slate-300">
              No matching conversations
            </p>
            <button
              type="button"
              onClick={() => setFilterQuery("")}
              className="mt-2 text-[11px] font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
            >
              Clear filter
            </button>
          </div>
        ) : (
          <nav aria-label="Conversation history" className="space-y-4">
            {grouped.map((section) => (
              <section key={section.bucket} aria-label={section.bucket}>
                <h3 className="px-2 pb-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
                  {section.bucket}
                </h3>
                <ul className="space-y-1">
                  {section.items.map((conv) => {
                    const isActive = conv.id === activeConversationId;
                    const isBusy = busyConversationId === conv.id;
                    const isEditing = editingId === conv.id;
                    const isConfirmingDelete = confirmDeleteId === conv.id;

                    return (
                      <li
                        key={conv.id}
                        className={`group rounded-lg border transition-colors ${
                          isActive
                            ? "border-indigo-200 bg-indigo-50/70 dark:border-indigo-800/80 dark:bg-indigo-950/40"
                            : "border-transparent hover:border-slate-200 hover:bg-slate-50 dark:hover:border-slate-800 dark:hover:bg-slate-800/50"
                        }`}
                      >
                        {isEditing ? (
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              void commitRename(conv);
                            }}
                            className="space-y-1.5 p-2"
                          >
                            <input
                              type="text"
                              value={draftTitle}
                              autoFocus
                              maxLength={255}
                              disabled={isBusy}
                              aria-label="Rename conversation title"
                              onChange={(e) => setDraftTitle(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Escape") {
                                  e.preventDefault();
                                  cancelRename();
                                }
                              }}
                              className="w-full rounded-md border border-indigo-400 bg-white px-2 py-1 text-xs text-slate-900 focus:outline-none dark:border-indigo-600 dark:bg-slate-950 dark:text-slate-100"
                            />
                            <div className="flex items-center justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={cancelRename}
                                disabled={isBusy}
                                className="rounded px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-slate-200/70 dark:text-slate-300 dark:hover:bg-slate-700"
                              >
                                Cancel
                              </button>
                              <button
                                type="submit"
                                disabled={isBusy || !draftTitle.trim()}
                                className="rounded bg-indigo-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                              >
                                {isBusy ? "Saving..." : "Save"}
                              </button>
                            </div>
                          </form>
                        ) : (
                          <div className="p-2">
                            <div className="flex items-start gap-1.5">
                              <button
                                type="button"
                                disabled={isBusy}
                                aria-current={isActive ? "page" : undefined}
                                onClick={() => {
                                  onSelectConversation(conv.id);
                                  if (isMobileDrawer) onCloseMobile();
                                }}
                                className="min-w-0 flex-1 rounded text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
                              >
                                <p
                                  className={`truncate text-xs font-medium ${
                                    isActive
                                      ? "text-indigo-950 dark:text-indigo-100"
                                      : "text-slate-800 dark:text-slate-100"
                                  }`}
                                >
                                  {conv.title}
                                </p>
                                <div className="mt-1 flex items-center gap-2 text-[10.5px] text-slate-500 dark:text-slate-400">
                                  <span title={formatDate(conv.updated_at)}>
                                    {formatRelativeTime(conv.updated_at)}
                                  </span>
                                  <span aria-hidden="true">·</span>
                                  <span>
                                    {conv.message_count}{" "}
                                    {conv.message_count === 1 ? "msg" : "msgs"}
                                  </span>
                                  {conv.workspace_id && (
                                    <>
                                      <span aria-hidden="true">·</span>
                                      <span
                                        className="rounded bg-slate-200/70 px-1 py-0.2 font-mono text-[9.5px] text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                                        title={`Workspace ${conv.workspace_id}`}
                                      >
                                        WS
                                      </span>
                                    </>
                                  )}
                                </div>
                              </button>

                              {(onRenameConversation || onDeleteConversation) && (
                                <div
                                  className={`flex shrink-0 items-center gap-0.5 transition-opacity ${
                                    isActive || isConfirmingDelete
                                      ? "opacity-100"
                                      : "opacity-100 lg:opacity-0 lg:group-hover:opacity-100 lg:group-focus-within:opacity-100"
                                  }`}
                                >
                                  {onRenameConversation && (
                                    <button
                                      type="button"
                                      disabled={isBusy}
                                      onClick={() => startRename(conv)}
                                      aria-label={`Rename conversation ${conv.title}`}
                                      title="Rename"
                                      className="rounded p-1 text-slate-400 hover:bg-slate-200/70 hover:text-slate-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:hover:bg-slate-700 dark:hover:text-slate-200"
                                    >
                                      <svg
                                        aria-hidden="true"
                                        viewBox="0 0 16 16"
                                        fill="currentColor"
                                        className="h-3.5 w-3.5"
                                      >
                                        <path d="M11.013 1.427a1.75 1.75 0 0 1 2.474 0l1.086 1.086a1.75 1.75 0 0 1 0 2.474l-8.61 8.61c-.21.21-.47.364-.756.445l-3.251.93a.75.75 0 0 1-.927-.928l.929-3.25c.081-.286.235-.547.445-.758l8.61-8.61Z" />
                                      </svg>
                                    </button>
                                  )}
                                  {onDeleteConversation && (
                                    <button
                                      type="button"
                                      disabled={isBusy}
                                      onClick={() => {
                                        cancelRename();
                                        setConfirmDeleteId(
                                          isConfirmingDelete ? null : conv.id
                                        );
                                      }}
                                      aria-label={`Delete conversation ${conv.title}`}
                                      title="Delete"
                                      className="rounded p-1 text-slate-400 hover:bg-rose-100 hover:text-rose-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 dark:hover:bg-rose-950/60 dark:hover:text-rose-300"
                                    >
                                      <svg
                                        aria-hidden="true"
                                        viewBox="0 0 16 16"
                                        fill="currentColor"
                                        className="h-3.5 w-3.5"
                                      >
                                        <path d="M6.5 1.75a.25.25 0 0 1 .25-.25h2.5a.25.25 0 0 1 .25.25V3h-3V1.75ZM11 3V1.75A1.75 1.75 0 0 0 9.25 0h-2.5A1.75 1.75 0 0 0 5 1.75V3H2.75a.75.75 0 0 0 0 1.5h.3l.815 9.166A1.75 1.75 0 0 0 5.608 15.25h4.784a1.75 1.75 0 0 0 1.743-1.584L12.95 4.5h.3a.75.75 0 0 0 0-1.5H11Z" />
                                      </svg>
                                    </button>
                                  )}
                                </div>
                              )}
                            </div>

                            {isConfirmingDelete && (
                              <div
                                role="region"
                                aria-label="Confirm deletion"
                                className="mt-2 flex items-center justify-between gap-2 rounded-md border border-rose-200 bg-rose-50 px-2 py-1.5 text-[11px] dark:border-rose-900 dark:bg-rose-950/50"
                              >
                                <span className="font-medium text-rose-800 dark:text-rose-200">
                                  Delete thread?
                                </span>
                                <div className="flex items-center gap-1">
                                  <button
                                    type="button"
                                    disabled={isBusy}
                                    onClick={() => setConfirmDeleteId(null)}
                                    onKeyDown={(e) => {
                                      if (e.key === "Escape") {
                                        setConfirmDeleteId(null);
                                      }
                                    }}
                                    className="rounded px-2 py-0.5 font-medium text-slate-600 hover:bg-white dark:text-slate-300 dark:hover:bg-slate-800"
                                  >
                                    Cancel
                                  </button>
                                  <button
                                    type="button"
                                    disabled={isBusy}
                                    onClick={() => void handleConfirmDelete(conv.id)}
                                    className="rounded bg-rose-600 px-2 py-0.5 font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                                  >
                                    {isBusy ? "Deleting..." : "Confirm"}
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}

            {hasMore && onLoadMore && (
              <div className="pt-1">
                <button
                  type="button"
                  disabled={loadingMore}
                  onClick={onLoadMore}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  {loadingMore ? "Loading..." : "Load older conversations"}
                </button>
              </div>
            )}
          </nav>
        )}
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop / Laptop Rail */}
      <aside className="hidden h-full w-72 shrink-0 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white lg:flex dark:border-slate-800 dark:bg-slate-900">
        {renderPanelContent(false)}
      </aside>

      {/* Mobile / Tablet Slide-Over Drawer */}
      {mobileOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Conversation history"
          className="fixed inset-0 z-50 flex lg:hidden"
        >
          <div
            aria-hidden="true"
            onClick={onCloseMobile}
            className="fixed inset-0 bg-slate-950/45 backdrop-blur-[1px]"
          />
          <aside className="relative z-10 flex h-full w-80 max-w-[85vw] flex-col border-r border-slate-200 bg-white shadow-xl dark:border-slate-800 dark:bg-slate-900">
            {renderPanelContent(true)}
          </aside>
        </div>
      )}
    </>
  );
}
