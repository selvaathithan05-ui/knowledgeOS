"use client";

import React, { useRef, useState } from "react";
import { ApiError, uploadDocumentWithProgress } from "@/lib/api/client";
import type { DocumentItem } from "@/types/api";

const ALLOWED_EXTS = [".pdf", ".txt"];

export function DocumentUploader({
  onUploaded,
}: {
  onUploaded: (doc: DocumentItem) => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setSuccessMsg(null);

    const lower = file.name.toLowerCase();
    if (!ALLOWED_EXTS.some((ext) => lower.endsWith(ext))) {
      setError("Unsupported file type. Only .pdf and .txt files are supported.");
      return;
    }
    if (file.size === 0) {
      setError("Selected file is empty.");
      return;
    }

    setUploading(true);
    setProgress(0);
    try {
      const res = await uploadDocumentWithProgress(file, setProgress);
      const embedSuffix =
        res.document.status === "completed" &&
        res.document.embedding_status !== "completed"
          ? " Starting embedding..."
          : "";
      setSuccessMsg(
        `Uploaded "${res.document.original_filename}" (${res.document.chunk_count} chunks extracted).${embedSuffix}`
      );
      onUploaded(res.document);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to upload document.");
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragActive(true);
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragActive(false);
          handleFile(e.dataTransfer.files?.[0]);
        }}
        className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors ${
          dragActive
            ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/30"
            : "border-slate-300 bg-slate-50/60 dark:border-slate-700 dark:bg-slate-950/40"
        }`}
      >
        <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">
          Drag & drop a PDF or TXT file here
        </p>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          Supported formats: .pdf, .txt (text-extractable PDFs)
        </p>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.txt,application/pdf,text/plain"
          disabled={uploading}
          onChange={(e) => handleFile(e.target.files?.[0])}
          className="hidden"
        />
        <button
          type="button"
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
          className="mt-4 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {uploading ? `Uploading (${progress}%)...` : "Select File"}
        </button>

        {uploading && (
          <div className="mt-4 h-2 w-full max-w-xs overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
            <div
              className="h-full bg-indigo-600 transition-all"
              style={{ width: `${progress}%` }}
            />
          </div>
        )}
      </div>

      {error && (
        <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
          {error}
        </p>
      )}
      {successMsg && (
        <p className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
          {successMsg}
        </p>
      )}
    </div>
  );
}
