"use client";

import React from "react";
import Link from "next/link";
import { EmptyState, ErrorAlert } from "@/components/ui/StateCards";
import { formatDate, formatRelativeTime } from "@/lib/utils/format";
import type { ConversationResponse } from "@/types/api";

interface RecentConversationsProps {
  conversations: ConversationResponse[];
  total: number;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function RecentConversations({
  conversations,
  total,
  loading,
  error,
  onRetry,
}: RecentConversationsProps) {
  return (
    <section
      aria-labelledby="recent-conversations-heading"
      className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex items-center gap-2">
          <h2
            id="recent-conversations-heading"
            className="text-sm font-semibold text-slate-900 dark:text-slate-100"
          >
            Recent Conversations
          </h2>
          {!loading && !error && total > 0 && (
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              {total}
            </span>
          )}
        </div>

        <Link
          href="/assistant"
          className="text-xs font-medium text-indigo-600 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 dark:text-indigo-400"
        >
          View history
        </Link>
      </div>

      {loading ? (
        <div
          role="status"
          aria-label="Loading recent conversations"
          className="divide-y divide-slate-200 dark:divide-slate-800"
        >
          {[0, 1, 2, 3, 4].map((idx) => (
            <div key={idx} className="animate-pulse px-5 py-3.5">
              <div className="flex items-center justify-between gap-4">
                <div className="h-4 w-2/3 rounded bg-slate-200 dark:bg-slate-800" />
                <div className="h-3 w-12 rounded bg-slate-200/80 dark:bg-slate-800/80" />
              </div>
              <div className="mt-2 h-3 w-1/3 rounded bg-slate-200/70 dark:bg-slate-800/70" />
            </div>
          ))}
        </div>
      ) : error ? (
        <div className="p-4">
          <ErrorAlert message={error} onRetry={onRetry} />
        </div>
      ) : conversations.length === 0 ? (
        <div className="p-4">
          <EmptyState
            title="Your research journey starts here."
            description="Ask grounded questions across your uploaded documents and resume saved threads anytime."
            action={
              <Link
                href="/assistant"
                className="inline-block rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-slate-900"
              >
                Start a conversation
              </Link>
            }
          />
        </div>
      ) : (
        <ul className="divide-y divide-slate-200 dark:divide-slate-800">
          {conversations.map((conv) => (
            <li key={conv.id}>
              <Link
                href={`/assistant?conversation=${encodeURIComponent(conv.id)}`}
                className="group flex items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-slate-50 focus:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-500 dark:hover:bg-slate-800/50 dark:focus:bg-slate-800/50"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="truncate text-sm font-medium text-slate-900 group-hover:text-indigo-700 dark:text-slate-100 dark:group-hover:text-indigo-300">
                      {conv.title}
                    </p>
                    {conv.workspace_id && (
                      <span
                        className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                        title={`Workspace ${conv.workspace_id}`}
                      >
                        WS
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                    {conv.message_count}{" "}
                    {conv.message_count === 1 ? "message" : "messages"} ·{" "}
                    <span title={formatDate(conv.updated_at)}>
                      Updated {formatRelativeTime(conv.updated_at)}
                    </span>
                  </p>
                </div>

                <span
                  aria-hidden="true"
                  className="shrink-0 text-xs font-medium text-slate-400 transition-transform group-hover:translate-x-0.5 group-hover:text-indigo-600 dark:text-slate-500 dark:group-hover:text-indigo-400"
                >
                  →
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
