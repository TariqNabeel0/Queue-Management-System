import { useCallback, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { cancelCall, listCalls } from "../api/calls";
import { getSummaryStats } from "../api/stats";
import { useAuth } from "../context/AuthContext";
import { usePolling } from "../hooks/usePolling";
import StatCard from "../components/StatCard";
import UsageMeter from "../components/UsageMeter";
import SingleCallForm from "../components/SingleCallForm";
import CsvUploadForm from "../components/CsvUploadForm";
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

function normalizeRecentCalls(data) {
    if (Array.isArray(data)) return data;
    const items = data?.items ?? data?.calls ?? data?.results ?? data?.data ?? [];
    return Array.isArray(items) ? items : [];
}

function formatTickTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "—";
    return d.toLocaleTimeString();
}

export default function Dashboard() {
    const { user } = useAuth();
    const { liveStats, health, liveError, liveLoading, lastUpdated, refreshLive } =
        useOutletContext() || {};

    const [selectedCall, setSelectedCall] = useState(null);
    const [actionMessage, setActionMessage] = useState(null);

    const fetchDashboardData = useCallback(async () => {
        const [summaryRes, recentRes] = await Promise.allSettled([
            getSummaryStats(),
            listCalls({ page: 1, page_size: 8 }),
        ]);

        if (summaryRes.status === "rejected" && recentRes.status === "rejected") {
            throw summaryRes.reason;
        }

        return {
            summary: summaryRes.status === "fulfilled" ? summaryRes.value : null,
            recentCalls:
                recentRes.status === "fulfilled"
                    ? normalizeRecentCalls(recentRes.value)
                    : null,
            partialError:
                summaryRes.status === "rejected"
                    ? summaryRes.reason.message
                    : recentRes.status === "rejected"
                        ? recentRes.reason.message
                        : null,
        };
    }, []);

    const {
        data: dashData,
        error: dashError,
        loading: dashLoading,
        refetch: refreshDash,
    } = usePolling(fetchDashboardData, 2000);

    const handleRefreshAll = () => {
        refreshLive?.();
        refreshDash();
    };

    const handleSubmissionSuccess = () => {
        refreshDash();
        refreshLive?.();
    };

    const handleCancelCall = async (callId) => {
        setActionMessage(null);
        try {
            await cancelCall(callId);
            setActionMessage({
                tone: "success",
                text: `Call #${callId} canceled.`,
            });
            refreshDash();
            refreshLive?.();
        } catch (err) {
            setActionMessage({
                tone: "error",
                text: err?.message || `Failed to cancel call #${callId}.`,
            });
        }
    };

    const summary = dashData?.summary ?? null;
    const recentCalls = dashData?.recentCalls ?? [];

    const submitted = pickNumber(summary, ["submitted", "total_submitted", "total"]);
    const queued = pickNumber(summary, ["queued", "queued_count"]);
    const active = pickNumber(summary, ["active", "active_count", "in_progress"]);
    const completed = pickNumber(summary, ["completed", "completed_count"]);
    const failed = pickNumber(summary, ["failed", "failed_count"]);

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

    const personalCpsUsed = pickNumber(liveStats, [
        "personal_cps_used",
        "personal_cps_current",
        "user_cps_used",
    ]);
    const personalCpsLimit = pickNumber(
        liveStats,
        ["personal_cps_limit", "effective_personal_cps", "personal_cps"],
        pickNumber(user, ["effective_personal_cps", "personal_cps_override"], 0)
    );

    const concurrencyUsed = pickNumber(liveStats, [
        "concurrency_in_use",
        "concurrency_used",
        "active_calls",
        "global_active",
    ]);
    const concurrencyLimit = pickNumber(liveStats, [
        "global_concurrency_limit",
        "global_concurrency",
        "concurrency_limit",
    ]);

    const concurrencyFull =
        concurrencyLimit > 0 && concurrencyUsed >= concurrencyLimit;
    const personalCpsFull =
        personalCpsLimit > 0 && personalCpsUsed >= personalCpsLimit;

    const globalCpsNote =
        concurrencyFull && globalCpsUsed === 0
            ? "Concurrency full — CPS budget intentionally unused."
            : null;

    const personalCpsNote =
        personalCpsFull && globalCpsUsed < globalCpsLimit
            ? "Capped by your personal CPS limit."
            : null;

    const concurrencyNote = concurrencyFull
        ? "All slots occupied — waiting for calls to end."
        : `${Math.max(0, concurrencyLimit - concurrencyUsed)} free slot(s)`;

    const lastTickAt =
        liveStats?.last_tick_at ?? health?.scheduler_last_tick_at ?? null;
    const heartbeatAge =
        liveStats?.heartbeat_age_seconds ??
        health?.scheduler_heartbeat_age_seconds ??
        null;
    const lastTickClaimed =
        liveStats?.last_tick_claimed ?? liveStats?.rows_claimed_last_tick ?? null;
    const ringUsersCount = Array.isArray(liveStats?.users_in_ring)
        ? liveStats.users_in_ring.length
        : liveStats?.users_in_ring_count ?? liveStats?.ring_size ?? null;

    const anyError = liveError || dashError || dashData?.partialError || null;

    return (
        <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                    <h1 className="text-xl font-bold tracking-tight text-slate-900">
                        Dashboard
                    </h1>
                    <p className="mt-0.5 text-[13px] text-slate-600">
                        Live queue counters, shared rate limits, and outbound call
                        submission.
                    </p>
                </div>

                <button
                    type="button"
                    onClick={handleRefreshAll}
                    className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100"
                >
                    Refresh now
                </button>
            </div>

            {anyError ? (
                <div
                    role="alert"
                    className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700"
                >
                    <strong>Connection warning:</strong> {anyError} (showing last known
                    values where available)
                </div>
            ) : null}

            {actionMessage ? (
                <div
                    role={actionMessage.tone === "error" ? "alert" : "status"}
                    className={`flex items-center justify-between gap-3 rounded-md border px-3.5 py-2 text-xs ${actionMessage.tone === "error"
                            ? "border-red-200 bg-red-50 text-red-700"
                            : "border-emerald-200 bg-emerald-50 text-emerald-800"
                        }`}
                >
                    <span>{actionMessage.text}</span>
                    <button
                        type="button"
                        onClick={() => setActionMessage(null)}
                        className="cursor-pointer font-semibold hover:underline"
                    >
                        Dismiss
                    </button>
                </div>
            ) : null}

            {/* Personal Counters */}
            <section
                aria-label="Your call counters"
                className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5"
            >
                <StatCard
                    label="Submitted"
                    value={summary ? submitted : null}
                    sub="All requests (your account)"
                    loading={dashLoading}
                />
                <StatCard
                    label="Queued"
                    value={summary ? queued : null}
                    sub="Waiting for a turn"
                    tone={queued > 0 ? "warn" : "default"}
                    loading={dashLoading}
                />
                <StatCard
                    label="Active"
                    value={summary ? active : null}
                    sub="Occupying a slot"
                    tone={active > 0 ? "accent" : "default"}
                    loading={dashLoading}
                />
                <StatCard
                    label="Completed"
                    value={summary ? completed : null}
                    sub="Ended normally"
                    tone="ok"
                    loading={dashLoading}
                />
                <StatCard
                    label="Failed"
                    value={summary ? failed : null}
                    sub="Failed / dropped"
                    tone={failed > 0 ? "danger" : "default"}
                    loading={dashLoading}
                />
            </section>

            {/* Live Limit Meters */}
            <section
                aria-label="Live CPS and concurrency usage"
                className="grid grid-cols-1 gap-3 lg:grid-cols-3"
            >
                <UsageMeter
                    label="Global Concurrency"
                    used={concurrencyUsed}
                    limit={concurrencyLimit}
                    unit="slots"
                    note={concurrencyNote}
                />
                <UsageMeter
                    label="Global CPS"
                    used={globalCpsUsed}
                    limit={globalCpsLimit}
                    unit="calls/s"
                    note={globalCpsNote || "Shared rate across all users"}
                />
                <UsageMeter
                    label="Your Personal CPS"
                    used={personalCpsUsed}
                    limit={personalCpsLimit}
                    unit="calls/s"
                    note={
                        personalCpsNote ||
                        (user?.personal_cps_override !== null &&
                            user?.personal_cps_override !== undefined
                            ? "Per-user override active"
                            : "Per-second rate for your queue")
                    }
                />
            </section>

            {/* Scheduler Diagnostics Strip */}
            <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-xs text-slate-600 shadow-sm">
                <span>
                    Last tick:{" "}
                    <strong className="font-mono font-semibold text-slate-900">
                        {formatTickTime(lastTickAt)}
                    </strong>
                    {heartbeatAge !== null ? (
                        <span className="ml-1 font-mono text-[11px] text-slate-500">
                            ({Number(heartbeatAge).toFixed(1)}s ago)
                        </span>
                    ) : null}
                </span>

                <span>
                    Claimed last tick:{" "}
                    <strong className="font-mono font-semibold text-slate-900">
                        {lastTickClaimed !== null ? lastTickClaimed : "—"}
                    </strong>
                </span>

                <span>
                    Users in Round Robin ring:{" "}
                    <strong className="font-mono font-semibold text-slate-900">
                        {ringUsersCount !== null ? ringUsersCount : "—"}
                    </strong>
                </span>

                <span className="ml-auto text-[11px] text-slate-500">
                    {liveLoading && !lastUpdated
                        ? "Connecting…"
                        : lastUpdated
                            ? `Synced ${lastUpdated.toLocaleTimeString()} · 2s poll`
                            : "Polling paused"}
                </span>
            </div>

            {/* Submission Forms */}
            <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <SingleCallForm onSuccess={handleSubmissionSuccess} />
                <CsvUploadForm onSuccess={handleSubmissionSuccess} />
            </section>

            {/* Recent Activity */}
            <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <h2 className="text-sm font-semibold text-slate-900">
                            Recent Activity
                        </h2>
                        <p className="text-xs text-slate-500">
                            Your latest 8 calls across all batches.
                        </p>
                    </div>
                    <Link
                        to="/history"
                        className="text-xs font-semibold text-blue-700 hover:underline"
                    >
                        View full call history →
                    </Link>
                </div>

                <CallTable
                    calls={recentCalls}
                    loading={dashLoading}
                    compact
                    showBatch
                    onCancel={handleCancelCall}
                    onSelectCall={(call) => setSelectedCall(call)}
                    emptyTitle="No calls submitted yet"
                    emptyMessage="Use the Single Call or Bulk CSV Upload form above to queue calls."
                />
            </section>

            {/* On-screen CPS vs Concurrency Legend */}
            <section className="rounded-lg border border-slate-200 bg-slate-100/70 p-4">
                <h2 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-slate-600">
                    How the Queue Limits Work
                </h2>
                <div className="grid grid-cols-1 gap-4 text-xs text-slate-600 lg:grid-cols-3">
                    <div>
                        <h3 className="mb-0.5 text-[13px] font-semibold text-slate-900">
                            CPS (Rate Limit)
                        </h3>
                        <p>
                            Controls how many calls may <strong>start per second</strong>.
                            Resets on the clock each second. When concurrency is full, CPS
                            reads <strong>0</strong> intentionally because no slots exist.
                        </p>
                    </div>
                    <div>
                        <h3 className="mb-0.5 text-[13px] font-semibold text-slate-900">
                            Concurrency (Capacity Limit)
                        </h3>
                        <p>
                            Controls how many calls may <strong>exist at once</strong>{" "}
                            (dispatching, initiated, ringing, in_progress, or unverified). A
                            slot is only released once a call reaches a terminal status.
                        </p>
                    </div>
                    <div>
                        <h3 className="mb-0.5 text-[13px] font-semibold text-slate-900">
                            Round Robin Fairness
                        </h3>
                        <p>
                            Each tick serves users with queued rows in rotation (FIFO within
                            each user). A user hitting personal CPS is skipped so other users
                            still receive turns in the same second.
                        </p>
                    </div>
                </div>
            </section>

            <CallDetailModal
                callId={selectedCall?.id ?? null}
                initialCall={selectedCall}
                onClose={() => setSelectedCall(null)}
                onCanceled={() => {
                    refreshDash();
                    refreshLive?.();
                }}
            />
        </div>
    );
}