import { useCallback, useEffect, useMemo, useState } from "react";
import { useOutletContext } from "react-router-dom";
import {
    getAdminFailures,
    getAdminSettings,
    getAdminUsers,
    updateAdminSettings,
    updateUserCps,
} from "../api/admin";
import { getGlobalStats } from "../api/stats";
import { usePolling } from "../hooks/usePolling";
import StatCard from "../components/StatCard";
import UsageMeter from "../components/UsageMeter";
import LimitsForm from "../components/LimitsForm";
import CallTable from "../components/CallTable";
import { CallDetailModal } from "./CallHistory";

function pickNumber(obj, keys, fallback = 0) {
    if (!obj || typeof obj !== "object") return fallback;
    for (const key of keys) {
        if (obj[key] !== undefined && obj[key] !== null && obj[key] !== "") {
            const n = Number(obj[key]);
            if (Number.isFinite(n)) return n;
        }
    }
    return fallback;
}

function normalizeUsersList(raw) {
    if (Array.isArray(raw)) return raw;
    const items = raw?.items ?? raw?.users ?? raw?.data ?? [];
    return Array.isArray(items) ? items : [];
}

function normalizeFailures(raw) {
    if (Array.isArray(raw)) return raw;
    const items = raw?.items ?? raw?.failures ?? raw?.calls ?? raw?.data ?? [];
    return Array.isArray(items) ? items : [];
}

function normalizeGlobalStats(raw) {
    if (!raw || typeof raw !== "object") {
        return { totals: null, perUserMap: new Map() };
    }
    const totals =
        raw.totals && typeof raw.totals === "object"
            ? raw.totals
            : raw.summary && typeof raw.summary === "object"
                ? raw.summary
                : raw;

    const perUserRaw =
        raw.per_user ?? raw.by_user ?? raw.users ?? raw.breakdown ?? [];
    const perUserMap = new Map();
    if (Array.isArray(perUserRaw)) {
        perUserRaw.forEach((entry) => {
            const id = entry?.user_id ?? entry?.id;
            if (id !== undefined && id !== null) {
                perUserMap.set(Number(id), entry);
            }
        });
    }
    return { totals, perUserMap };
}

function UserCpsRow({ user, stats, globalPersonalCps, onSaveOverride }) {
    const overrideValue = user.personal_cps_override;
    const [draft, setDraft] = useState(
        overrideValue !== null && overrideValue !== undefined
            ? String(overrideValue)
            : ""
    );
    const [editing, setEditing] = useState(false);
    const [saving, setSaving] = useState(false);
    const [rowFeedback, setRowFeedback] = useState(null);

    useEffect(() => {
        if (!editing) {
            setDraft(
                overrideValue !== null && overrideValue !== undefined
                    ? String(overrideValue)
                    : ""
            );
        }
    }, [overrideValue, editing]);

    const queueDepth = pickNumber(
        user,
        ["queued_count", "queue_depth", "queued"],
        pickNumber(stats, ["queued", "queued_count"], 0)
    );
    const activeCount = pickNumber(
        stats,
        ["active", "active_count"],
        pickNumber(user, ["active_count", "active"], 0)
    );
    const completedCount = pickNumber(
        stats,
        ["completed", "completed_count"],
        pickNumber(user, ["completed_count", "completed"], 0)
    );
    const failedCount = pickNumber(
        stats,
        ["failed", "failed_count"],
        pickNumber(user, ["failed_count", "failed"], 0)
    );

    const effectiveCps =
        overrideValue !== null && overrideValue !== undefined
            ? overrideValue
            : user.effective_personal_cps ?? globalPersonalCps;

    const handleSave = async () => {
        setRowFeedback(null);
        const trimmed = draft.trim();
        if (trimmed !== "" && !/^\d+$/.test(trimmed)) {
            setRowFeedback({ tone: "error", text: "Whole number or blank" });
            return;
        }

        setSaving(true);
        try {
            await onSaveOverride(user.id, trimmed === "" ? null : Number(trimmed));
            setEditing(false);
            setRowFeedback({ tone: "ok", text: "Saved" });
        } catch (err) {
            setRowFeedback({
                tone: "error",
                text: err?.message || "Save failed",
            });
        } finally {
            setSaving(false);
        }
    };

    const handleClear = async () => {
        setRowFeedback(null);
        setSaving(true);
        try {
            await onSaveOverride(user.id, null);
            setDraft("");
            setEditing(false);
            setRowFeedback({ tone: "ok", text: "Cleared" });
        } catch (err) {
            setRowFeedback({
                tone: "error",
                text: err?.message || "Clear failed",
            });
        } finally {
            setSaving(false);
        }
    };

    return (
        <tr className="border-b border-slate-100 last:border-none hover:bg-slate-50">
            <td className="px-3 py-2.5">
                <div className="flex flex-col">
                    <div className="flex items-center gap-2">
                        <span className="font-medium text-slate-900">
                            {user.full_name || user.email}
                        </span>
                        <span
                            className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${user.role === "admin"
                                    ? "border-blue-200 bg-blue-50 text-blue-700"
                                    : "border-slate-200 bg-slate-100 text-slate-600"
                                }`}
                        >
                            {user.role || "user"}
                        </span>
                    </div>
                    <span className="text-xs text-slate-500">{user.email}</span>
                </div>
            </td>

            <td className="whitespace-nowrap px-3 py-2.5">
                <div className="flex items-center gap-2">
                    <span className="font-mono text-[13px] font-semibold text-slate-900 tabular-nums">
                        {queueDepth}
                    </span>
                    {queueDepth > 0 ? (
                        <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-800">
                            In ring
                        </span>
                    ) : (
                        <span className="text-[11px] text-slate-400">Idle</span>
                    )}
                </div>
            </td>

            <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs text-slate-700 tabular-nums">
                {activeCount} / {completedCount} /{" "}
                <span className={failedCount > 0 ? "text-red-700" : ""}>
                    {failedCount}
                </span>
            </td>

            <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs text-slate-800 tabular-nums">
                {effectiveCps ?? "—"}{" "}
                <span className="font-sans text-[11px] text-slate-500">
                    {overrideValue !== null && overrideValue !== undefined
                        ? "(override)"
                        : "(default)"}
                </span>
            </td>

            <td className="whitespace-nowrap px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-1.5">
                    <input
                        type="number"
                        min="0"
                        max="1000"
                        step="1"
                        value={draft}
                        placeholder="Default"
                        disabled={saving}
                        onFocus={() => setEditing(true)}
                        onChange={(e) => {
                            setDraft(e.target.value);
                            setEditing(true);
                            if (rowFeedback) setRowFeedback(null);
                        }}
                        aria-label={`Personal CPS override for ${user.email}`}
                        className="w-24 rounded-md border border-slate-300 bg-white px-2 py-1 font-mono text-xs text-slate-900 tabular-nums focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-200 disabled:bg-slate-100"
                    />
                    <button
                        type="button"
                        disabled={saving}
                        onClick={handleSave}
                        className="cursor-pointer rounded-md bg-blue-700 px-2.5 py-1 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-55"
                    >
                        {saving ? "…" : "Set"}
                    </button>
                    {overrideValue !== null && overrideValue !== undefined ? (
                        <button
                            type="button"
                            disabled={saving}
                            onClick={handleClear}
                            className="cursor-pointer rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-55"
                        >
                            Clear
                        </button>
                    ) : null}
                    {rowFeedback ? (
                        <span
                            className={`text-[11px] font-medium ${rowFeedback.tone === "error"
                                    ? "text-red-700"
                                    : "text-emerald-700"
                                }`}
                        >
                            {rowFeedback.text}
                        </span>
                    ) : null}
                </div>
            </td>
        </tr>
    );
}

export default function AdminSettings() {
    const { liveStats, refreshLive } = useOutletContext() || {};

    const [settingsData, setSettingsData] = useState(null);
    const [settingsLoading, setSettingsLoading] = useState(true);
    const [settingsError, setSettingsError] = useState(null);

    const [failureStatus, setFailureStatus] = useState("");
    const [failuresUnavailable, setFailuresUnavailable] = useState(false);
    const [selectedCall, setSelectedCall] = useState(null);

    const loadSettings = useCallback(async () => {
        setSettingsLoading(true);
        setSettingsError(null);
        try {
            const data = await getAdminSettings();
            setSettingsData(data);
        } catch (err) {
            setSettingsError(err?.message || "Could not load admin settings.");
        } finally {
            setSettingsLoading(false);
        }
    }, []);

    useEffect(() => {
        loadSettings();
    }, [loadSettings]);

    const fetchAdminOverview = useCallback(async () => {
        const [usersRes, globalRes] = await Promise.allSettled([
            getAdminUsers(),
            getGlobalStats(),
        ]);
        if (usersRes.status === "rejected" && globalRes.status === "rejected") {
            throw usersRes.reason;
        }
        return {
            users:
                usersRes.status === "fulfilled"
                    ? normalizeUsersList(usersRes.value)
                    : [],
            globalStats:
                globalRes.status === "fulfilled" ? globalRes.value : null,
            partialError:
                usersRes.status === "rejected"
                    ? usersRes.reason.message
                    : globalRes.status === "rejected"
                        ? globalRes.reason.message
                        : null,
        };
    }, []);

    const {
        data: overview,
        error: overviewError,
        loading: overviewLoading,
        refetch: refetchOverview,
    } = usePolling(fetchAdminOverview, 2000);

    const fetchFailures = useCallback(async () => {
        try {
            const params = { limit: 25 };
            if (failureStatus) params.status = failureStatus;
            const res = await getAdminFailures(params);
            setFailuresUnavailable(false);
            return normalizeFailures(res);
        } catch (err) {
            if (err?.status === 404) {
                setFailuresUnavailable(true);
                return [];
            }
            throw err;
        }
    }, [failureStatus]);

    const {
        data: failuresData,
        error: failuresError,
        loading: failuresLoading,
        refetch: refetchFailures,
    } = usePolling(fetchFailures, 5000);

    useEffect(() => {
        refetchFailures();
    }, [failureStatus, refetchFailures]);

    const handleSaveSettings = async (payload) => {
        const updated = await updateAdminSettings(payload);
        setSettingsData(updated ?? payload);
        refreshLive?.();
        refetchOverview();
        return updated ?? payload;
    };

    const handleSaveUserOverride = async (userId, overrideVal) => {
        await updateUserCps(userId, overrideVal);
        await refetchOverview();
        refreshLive?.();
    };

    const { totals, perUserMap } = useMemo(
        () => normalizeGlobalStats(overview?.globalStats),
        [overview?.globalStats]
    );

    const users = overview?.users ?? [];
    const failures = failuresData ?? [];

    const globalCpsUsed = pickNumber(liveStats, [
        "global_cps_used",
        "global_cps_current",
        "cps_used",
    ]);
    const globalCpsLimit = pickNumber(liveStats, [
        "global_cps_limit",
        "global_cps",
        "cps_limit",
    ]);
    const globalPersonalCps = pickNumber(liveStats, [
        "personal_cps_limit",
        "personal_cps",
    ]);
    const concurrencyUsed = pickNumber(liveStats, [
        "concurrency_in_use",
        "concurrency_used",
        "active_calls",
    ]);
    const concurrencyLimit = pickNumber(liveStats, [
        "global_concurrency_limit",
        "global_concurrency",
        "concurrency_limit",
    ]);

    return (
        <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                    <h1 className="text-xl font-bold tracking-tight text-slate-900">
                        Admin Settings
                    </h1>
                    <p className="mt-0.5 text-[13px] text-slate-600">
                        Configure global CPS, personal CPS, concurrency limits, per-user
                        overrides, and inspect the Round Robin ring.
                    </p>
                </div>

                <button
                    type="button"
                    onClick={() => {
                        loadSettings();
                        refetchOverview();
                        refetchFailures();
                        refreshLive?.();
                    }}
                    className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                >
                    Refresh all
                </button>
            </div>

            {/* Live Global Meters */}
            <section className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <UsageMeter
                    label="Global Concurrency"
                    used={concurrencyUsed}
                    limit={concurrencyLimit}
                    unit="slots"
                    note="Active across all users"
                />
                <UsageMeter
                    label="Global CPS"
                    used={globalCpsUsed}
                    limit={globalCpsLimit}
                    unit="calls/s"
                    note="Starts per second across all users"
                />
            </section>

            {/* Global Counters */}
            <section
                aria-label="Global call counters across all users"
                className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5"
            >
                <StatCard
                    label="Total Submitted"
                    value={totals ? pickNumber(totals, ["submitted", "total_submitted", "total"]) : null}
                    sub="All users"
                    loading={overviewLoading}
                />
                <StatCard
                    label="Total Queued"
                    value={totals ? pickNumber(totals, ["queued", "queued_count"]) : null}
                    sub="Across ring"
                    tone="warn"
                    loading={overviewLoading}
                />
                <StatCard
                    label="Total Active"
                    value={totals ? pickNumber(totals, ["active", "active_count", "in_progress"]) : null}
                    sub="Occupying slots"
                    tone="accent"
                    loading={overviewLoading}
                />
                <StatCard
                    label="Total Completed"
                    value={totals ? pickNumber(totals, ["completed", "completed_count"]) : null}
                    sub="Ended normally"
                    tone="ok"
                    loading={overviewLoading}
                />
                <StatCard
                    label="Total Failed"
                    value={totals ? pickNumber(totals, ["failed", "failed_count"]) : null}
                    sub="Failed / dropped"
                    tone="danger"
                    loading={overviewLoading}
                />
            </section>

            {/* Settings Form */}
            {settingsError ? (
                <div
                    role="alert"
                    className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700"
                >
                    {settingsError}
                </div>
            ) : settingsLoading && !settingsData ? (
                <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white py-10 text-slate-600">
                    <div className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-blue-700" />
                    <span className="text-xs">Loading settings…</span>
                </div>
            ) : (
                <LimitsForm settings={settingsData} onSave={handleSaveSettings} />
            )}

            {/* Per-User Queue Depth & CPS Overrides */}
            <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <h2 className="text-sm font-semibold text-slate-900">
                            Users, Queue Depth &amp; Personal CPS Overrides
                        </h2>
                        <p className="text-xs text-slate-500">
                            Users with queued rows enter the Round Robin ring. Leave override
                            blank (or click Clear) to inherit the global personal CPS setting.
                        </p>
                    </div>
                    <span className="text-xs text-slate-500 tabular-nums">
                        {users.length} user(s)
                    </span>
                </div>

                {overviewError || overview?.partialError ? (
                    <div
                        role="alert"
                        className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {overviewError || overview?.partialError}
                    </div>
                ) : null}

                {overviewLoading && users.length === 0 ? (
                    <div className="flex flex-col items-center justify-center gap-2 py-8 text-slate-600">
                        <div className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-blue-700" />
                        <span className="text-xs">Loading users…</span>
                    </div>
                ) : users.length === 0 ? (
                    <p className="py-6 text-center text-xs text-slate-500">
                        No users found.
                    </p>
                ) : (
                    <div className="w-full overflow-x-auto rounded-md border border-slate-200">
                        <table className="w-full border-collapse text-[13px]">
                            <thead className="bg-slate-100">
                                <tr>
                                    <th className="border-b border-slate-200 px-3 py-2 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                        User
                                    </th>
                                    <th className="border-b border-slate-200 px-3 py-2 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                        Queue Depth
                                    </th>
                                    <th className="border-b border-slate-200 px-3 py-2 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                        Active / Done / Failed
                                    </th>
                                    <th className="border-b border-slate-200 px-3 py-2 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                        Effective CPS
                                    </th>
                                    <th className="border-b border-slate-200 px-3 py-2 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                        Override
                                    </th>
                                </tr>
                            </thead>
                            <tbody>
                                {users.map((u) => (
                                    <UserCpsRow
                                        key={u.id}
                                        user={u}
                                        stats={perUserMap.get(Number(u.id))}
                                        globalPersonalCps={globalPersonalCps}
                                        onSaveOverride={handleSaveUserOverride}
                                    />
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>

            {/* Recent Failures View (Demo-day debugging) */}
            <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <h2 className="text-sm font-semibold text-slate-900">
                            Recent Failures
                        </h2>
                        <p className="text-xs text-slate-500">
                            Latest non-success terminal calls across all users for quick
                            debugging.
                        </p>
                    </div>

                    <select
                        aria-label="Filter failure status"
                        value={failureStatus}
                        onChange={(e) => setFailureStatus(e.target.value)}
                        className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-200"
                    >
                        <option value="">All failure statuses</option>
                        <option value="failed">failed</option>
                        <option value="busy">busy</option>
                        <option value="no_answer">no_answer</option>
                        <option value="invalid">invalid</option>
                    </select>
                </div>

                {failuresUnavailable ? (
                    <div className="rounded-md border border-slate-200 bg-slate-50 px-3.5 py-3 text-xs text-slate-600">
                        <span className="font-mono font-semibold">
                            GET /api/admin/failures
                        </span>{" "}
                        returned 404. Once that Phase 6 endpoint is mounted on the backend,
                        recent failure reasons will appear here automatically.
                    </div>
                ) : failuresError ? (
                    <div
                        role="alert"
                        className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {failuresError}
                    </div>
                ) : (
                    <CallTable
                        calls={failures}
                        loading={failuresLoading}
                        compact
                        showOwner
                        showBatch
                        showDuration
                        showError
                        onSelectCall={(call) => setSelectedCall(call)}
                        emptyTitle="No recent failures"
                        emptyMessage="Failed, busy, no_answer, and invalid calls will appear here."
                    />
                )}
            </section>

            <CallDetailModal
                callId={selectedCall?.id ?? null}
                initialCall={selectedCall}
                onClose={() => setSelectedCall(null)}
                onCanceled={() => {
                    refetchOverview();
                    refetchFailures();
                }}
            />
        </div>
    );
}