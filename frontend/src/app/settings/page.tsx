"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ErrorAlert, LoadingState, StatusBadge } from "@/components/ui/StateCards";
import { useAuth } from "@/context/AuthContext";
import {
  API_BASE_URL,
  ApiError,
  changePassword,
  getDatabaseHealth,
  getHealth,
} from "@/lib/api/client";
import { formatDate } from "@/lib/utils/format";
import type { DatabaseHealthResponse, HealthResponse } from "@/types/api";

export default function SettingsPage() {
  const { user, logout } = useAuth();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [dbHealth, setDbHealth] = useState<DatabaseHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [pwLoading, setPwLoading] = useState(false);
  const [pwError, setPwError] = useState<string | null>(null);
  const [pwSuccess, setPwSuccess] = useState<string | null>(null);

  const fetchHealthData = useCallback(async () => {
    try {
      const [h, db] = await Promise.allSettled([getHealth(), getDatabaseHealth()]);
      if (h.status === "fulfilled") {
        setHealth(h.value);
        setError(null);
      } else {
        throw h.reason;
      }
      if (db.status === "fulfilled") setDbHealth(db.value);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to connect to KnowledgeOS API."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const checkHealth = useCallback(() => {
    setLoading(true);
    setError(null);
    void fetchHealthData();
  }, [fetchHealthData]);

  useEffect(() => {
    let active = true;
    Promise.allSettled([getHealth(), getDatabaseHealth()])
      .then(([h, db]) => {
        if (!active) return;
        if (h.status === "fulfilled") {
          setHealth(h.value);
          setError(null);
        } else {
          const reason = h.reason;
          setError(
            reason instanceof ApiError
              ? reason.message
              : "Unable to connect to KnowledgeOS API."
          );
        }
        if (db.status === "fulfilled") setDbHealth(db.value);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwError(null);
    setPwSuccess(null);
    setPwLoading(true);
    try {
      const res = await changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setPwSuccess(res.message);
      setCurrentPassword("");
      setNewPassword("");
    } catch (err) {
      setPwError(
        err instanceof ApiError ? err.message : "Failed to update password."
      );
    } finally {
      setPwLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Settings & Profile</h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Account details, password management, and backend service diagnostics.
          </p>
        </div>
        <button
          type="button"
          onClick={checkHealth}
          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900"
        >
          Refresh Status
        </button>
      </div>

      {/* User Profile Card */}
      {user && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-sm font-semibold">User Profile</h2>
              <p className="mt-1 text-sm font-medium">{user.full_name}</p>
              <p className="text-xs text-slate-500">{user.email}</p>
              <p className="mt-1 text-[11px] text-slate-400">
                Member since {formatDate(user.created_at)}
              </p>
            </div>
            <button
              type="button"
              onClick={() => void logout()}
              className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
            >
              Sign out
            </button>
          </div>
        </div>
      )}

      {/* Password Change */}
      <form
        onSubmit={handlePasswordChange}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
      >
        <h2 className="text-sm font-semibold">Change Password</h2>
        {pwError && <ErrorAlert message={pwError} />}
        {pwSuccess && (
          <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
            {pwSuccess}
          </p>
        )}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <label className="block text-xs font-medium text-slate-700 dark:text-slate-300">
            Current Password
            <input
              type="password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label className="block text-xs font-medium text-slate-700 dark:text-slate-300">
            New Password
            <input
              type="password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Min 8 chars, letter + digit"
              className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
        </div>
        <button
          type="submit"
          disabled={pwLoading}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {pwLoading ? "Updating..." : "Update Password"}
        </button>
      </form>

      {/* System Health */}
      {loading ? (
        <LoadingState label="Checking backend connectivity..." />
      ) : error ? (
        <ErrorAlert message={error} onRetry={checkHealth} />
      ) : (
        <div className="rounded-xl border border-slate-200 bg-white divide-y divide-slate-200 dark:border-slate-800 dark:bg-slate-900 dark:divide-slate-800">
          <div className="flex items-center justify-between p-4 text-sm">
            <span className="font-medium">Backend API URL</span>
            <code className="rounded bg-slate-100 px-2 py-1 text-xs dark:bg-slate-800">
              {API_BASE_URL}
            </code>
          </div>
          <div className="flex items-center justify-between p-4 text-sm">
            <span className="font-medium">API Service</span>
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-500">
                {health?.service} v{health?.version} ({health?.environment})
              </span>
              <StatusBadge label={health?.status || "unavailable"} />
            </div>
          </div>
          <div className="flex items-center justify-between p-4 text-sm">
            <span className="font-medium">PostgreSQL</span>
            <StatusBadge label={dbHealth?.postgres || "unavailable"} />
          </div>
          <div className="flex items-center justify-between p-4 text-sm">
            <span className="font-medium">Qdrant Vector DB</span>
            <StatusBadge label={dbHealth?.qdrant || "unavailable"} />
          </div>
        </div>
      )}
    </div>
  );
}
