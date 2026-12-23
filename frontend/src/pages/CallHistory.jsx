import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    cancelBatch,
    cancelCall,
    getCallDetail,
    listBatches,
    listCalls,
} from "../api/calls";
import { usePolling } from "../hooks/usePolling";
import CallTable from "../components/CallTable";
import StatusBadge, { ALL_STATUSES } from "../components/StatusBadge";

function formatTimestamp(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "—";
    return date.toLocaleString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
    });
}

function formatDuration(seconds) {
    if (seconds === null || seconds === undefined || seconds === "") return "—";
    const total = Math.max(0, Math.round(Number(seconds)));
    if (!Number.isFinite(total)) return "—";
    if (total < 60) return `${total}s`;
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    return `${mins}m ${String(secs).padStart(2, "0")}s`;
}

function normalizePaginatedCalls(data, fallbackPage, fallbackPageSize) {
    if (Array.isArray(data)) {
        return {
            items: data,
            total: data.length,
            page: fallbackPage,
            pageSize: fallbackPageSize,
        };
    }
    const items = data?.items ?? data?.calls ?? data?.results ?? data?.data ?? [];
    const list = Array.isArray(items) ? items : [];
    const total = Number(data?.total ?? data?.count ?? list.length);
    return {
        items: list,
        total: Number.isFinite(total) ? total : list.length,
        page: Number(data?.page ?? fallbackPage),
        pageSize: Number(data?.page_size ?? data?.limit ?? fallbackPageSize),
    };
}

function normalizeBatches(data) {
    if (Array.isArray(data)) return data;
    const items = data?.items ?? data?.batches ?? data?.results ?? data?.data ?? [];
    return Array.isArray(items) ? items : [];
}

export function CallDetailModal({ callId, initialCall = null, onClose, onCanceled }) {
    const [detail, setDetail] = useState(initialCall);
    const [loading, setLoading] = useState(Boolean(callId));
    const [error, setError] = useState(null);
    const [canceling, setCanceling] = useState(false);
    const [actionError, setActionError] = useState(null);
    const [expandedEventIds, setExpandedEventIds] = useState(() => new Set());

    const loadDetail = useCallback(async () => {
        if (!callId) return;
        setLoading(true);
        setError(null);
        try {
            const response = await getCallDetail(callId);
            setDetail(response);
        } catch (err) {
            setError(err?.message || "Failed to load call details.");
        } finally {
            setLoading(false);
        }
    }, [callId]);

    useEffect(() => {
        setDetail(initialCall);
        setActionError(null);
        setExpandedEventIds(new Set());
        loadDetail();
    }, [callId, initialCall, loadDetail]);

    useEffect(() => {
        if (!callId) return undefined;
        const onKeyDown = (e) => {
            if (e.key === "Escape") onClose?.();
        };
        window.addEventListener("keydown", onKeyDown);
        return () => window.removeEventListener("keydown", onKeyDown);
    }, [callId, onClose]);

    if (!callId) return null;

    const callRecord = detail?.call ?? detail ?? initialCall ?? {};
    const events = Array.isArray(detail?.events ?? detail?.timeline ?? detail?.call_events)
        ? detail?.events ?? detail?.timeline ?? detail?.call_events
        : [];

    const handleCancel = async () => {
        setCanceling(true);
        setActionError(null);
        try {
            await cancelCall(callId);
            await loadDetail();
            onCanceled?.(callId);
        } catch (err) {
            setActionError(err?.message || "Unable to cancel this call.");
        } finally {
            setCanceling(false);
        }
    };

    const togglePayload = (eventKey) => {
        setExpandedEventIds((prev) => {
            const next = new Set(prev);
            if (next.has(eventKey)) next.delete(eventKey);
            else next.add(eventKey);
            return next;
        });
    };

    return (
        <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-5"
            onMouseDown={(e) => {
                if (e.target === e.currentTarget) onClose?.();
            }}
            role="dialog"
            aria-modal="true"
            aria-labelledby="call-detail-title"
        >
            <div className="max-h-[85vh] w-full max-w-[680px] overflow-y-auto rounded-lg border border-slate-200 bg-white p-5 shadow-xl">
                <div className="mb-4 flex items-start justify-between gap-3 border-b border-slate-200 pb-3">
                    <div>
                        <div className="flex flex-wrap items-center gap-2">
                            <h2
                                id="call-detail-title"
                                className="font-mono text-base font-bold text-slate-900"
                            >
                                Call #{callId}
                            </h2>
                            {callRecord?.status ? (
                                <StatusBadge status={callRecord.status} />
                            ) : null}
                        </div>
                        <p className="mt-0.5 font-mono text-xs text-slate-600">
                            {callRecord?.phone_number || callRecord?.original_input || "—"}
                        </p>
                    </div>

                    <div className="flex items-center gap-2">
                        {callRecord?.status === "queued" ? (
                            <button
                                type="button"
                                disabled={canceling}
                                onClick={handleCancel}
                                className="cursor-pointer rounded-md border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-55"
                            >
                                {canceling ? "Canceling…" : "Cancel call"}
                            </button>
                        ) : null}
                        <button
                            type="button"
                            onClick={loadDetail}
                            disabled={loading}
                            className="cursor-pointer rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-55"
                        >
                            Refresh
                        </button>
                        <button
                            type="button"
                            onClick={onClose}
                            aria-label="Close modal"
                            className="cursor-pointer rounded-md px-2 py-1 text-sm font-semibold text-slate-500 hover:bg-slate-100 hover:text-slate-900"
                        >
                            ×
                        </button>
                    </div>
                </div>

                {actionError ? (
                    <div
                        role="alert"
                        className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {actionError}
                    </div>
                ) : null}

                {error ? (
                    <div
                        role="alert"
                        className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {error}
                    </div>
                ) : null}

                {loading && !detail ? (
                    <div className="flex flex-col items-center justify-center gap-2 py-10 text-slate-600">
                        <div className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-blue-700" />
                        <span className="text-xs">Loading call details…</span>
                    </div>
                ) : (
                    <>
                        <dl className="mb-5 grid grid-cols-1 gap-x-4 gap-y-3 text-[13px] sm:grid-cols-2">
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Original Input
                                </dt>
                                <dd className="mt-0.5 font-mono text-xs text-slate-800">
                                    {callRecord?.original_input || "—"}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Batch ID
                                </dt>
                                <dd className="mt-0.5 font-mono text-xs text-slate-800">
                                    {callRecord?.batch_id ? `#${callRecord.batch_id}` : "—"}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Provider Call ID
                                </dt>
                                <dd className="mt-0.5 break-all font-mono text-xs text-slate-800">
                                    {callRecord?.provider_call_id || "—"}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Attempts / Duration
                                </dt>
                                <dd className="mt-0.5 font-mono text-xs text-slate-800 tabular-nums">
                                    {callRecord?.attempt_count ?? 0} attempt(s) ·{" "}
                                    {formatDuration(callRecord?.duration_seconds)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Queued At
                                </dt>
                                <dd className="mt-0.5 text-xs text-slate-700 tabular-nums">
                                    {formatTimestamp(callRecord?.queued_at || callRecord?.created_at)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Claimed At
                                </dt>
                                <dd className="mt-0.5 text-xs text-slate-700 tabular-nums">
                                    {formatTimestamp(callRecord?.claimed_at)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Dispatched At (CPS window)
                                </dt>
                                <dd className="mt-0.5 text-xs text-slate-700 tabular-nums">
                                    {formatTimestamp(callRecord?.dispatched_at)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                    Ended At
                                </dt>
                                <dd className="mt-0.5 text-xs text-slate-700 tabular-nums">
                                    {formatTimestamp(callRecord?.ended_at)}
                                </dd>
                            </div>
                        </dl>

                        {callRecord?.invalid_reason || callRecord?.last_error ? (
                            <div className="mb-5 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                                <strong className="font-semibold">
                                    {callRecord.invalid_reason ? "Invalid reason:" : "Last error:"}
                                </strong>{" "}
                                {callRecord.invalid_reason || callRecord.last_error}
                            </div>
                        ) : null}

                        <div>
                            <h3 className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500">
                                Event Timeline ({events.length})
                            </h3>
                            {events.length === 0 ? (
                                <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-4 text-center text-xs text-slate-500">
                                    No events recorded for this call yet.
                                </div>
                            ) : (
                                <ul className="flex flex-col gap-2">
                                    {events.map((ev, idx) => {
                                        const key = ev.id ?? `${ev.event_type}-${idx}`;
                                        const hasPayload =
                                            ev.raw_payload !== null &&
                                            ev.raw_payload !== undefined &&
                                            (typeof ev.raw_payload !== "object" ||
                                                Object.keys(ev.raw_payload).length > 0);
                                        const isExpanded = expandedEventIds.has(key);

                                        return (
                                            <li
                                                key={key}
                                                className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                                            >
                                                <div className="flex flex-wrap items-center justify-between gap-2">
                                                    <div className="flex flex-wrap items-center gap-1.5">
                                                        <span className="rounded border border-slate-300 bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-slate-700">
                                                            {ev.source || "system"}
                                                        </span>
                                                        <span className="font-semibold text-slate-900">
                                                            {ev.event_type || "event"}
                                                        </span>
                                                        {ev.provider_status ? (
                                                            <span className="font-mono text-[11px] text-slate-500">
                                                                ({ev.provider_status}
                                                                {ev.mapped_status ? ` → ${ev.mapped_status}` : ""})
                                                            </span>
                                                        ) : ev.mapped_status ? (
                                                            <StatusBadge status={ev.mapped_status} />
                                                        ) : null}
                                                    </div>

                                                    <div className="flex items-center gap-2">
                                                        <span className="text-[11px] text-slate-500 tabular-nums">
                                                            {formatTimestamp(ev.received_at || ev.created_at)}
                                                        </span>
                                                        {hasPayload ? (
                                                            <button
                                                                type="button"
                                                                onClick={() => togglePayload(key)}
                                                                className="cursor-pointer font-semibold text-blue-700 hover:underline"
                                                            >
                                                                {isExpanded ? "Hide JSON" : "Payload"}
                                                            </button>
                                                        ) : null}
                                                    </div>
                                                </div>

                                                {hasPayload && isExpanded ? (
                                                    <pre className="mt-2 max-h-48 overflow-auto rounded border border-slate-200 bg-white p-2 font-mono text-[11px] text-slate-700">
                                                        {typeof ev.raw_payload === "string"
                                                            ? ev.raw_payload
                                                            : JSON.stringify(ev.raw_payload, null, 2)}
                                                    </pre>
                                                ) : null}
                                            </li>
                                        );
                                    })}
                                </ul>
                            )}
                        </div>
                    </>
                )}
            </div>
        </div>
    );
}

const FILTER_INPUT_CLASS =
    "rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[13px] text-slate-900 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-200";

export default function CallHistory() {
    const [searchParams, setSearchParams] = useSearchParams();
    const initialBatch = searchParams.get("batch") || "";
    const initialCallParam = searchParams.get("call");

    const [activeTab, setActiveTab] = useState("calls");
    const [statusFilter, setStatusFilter] = useState("");
    const [batchFilter, setBatchFilter] = useState(initialBatch);
    const [dateFrom, setDateFrom] = useState("");
    const [dateTo, setDateTo] = useState("");
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState(25);

    const [selectedCall, setSelectedCall] = useState(
        initialCallParam ? { id: Number(initialCallParam) || initialCallParam } : null
    );
    const [actionFeedback, setActionFeedback] = useState(null);
    const [confirmingBatchId, setConfirmingBatchId] = useState(null);
    const [busyBatchId, setBusyBatchId] = useState(null);

    const fetchCalls = useCallback(() => {
        const params = {
            page,
            page_size: pageSize,
        };
        if (statusFilter) params.status = statusFilter;
        if (batchFilter.trim()) params.batch_id = batchFilter.trim();
        if (dateFrom) params.date_from = dateFrom;
        if (dateTo) params.date_to = dateTo;
        return listCalls(params);
    }, [page, pageSize, statusFilter, batchFilter, dateFrom, dateTo]);

    const {
        data: callsData,
        error: callsError,
        loading: callsLoading,
        refetch: refetchCalls,
    } = usePolling(fetchCalls, 2000, { enabled: activeTab === "calls" });

    const fetchBatches = useCallback(() => listBatches(), []);
    const {
        data: batchesData,
        error: batchesError,
        loading: batchesLoading,
        refetch: refetchBatches,
    } = usePolling(fetchBatches, 2000, { enabled: activeTab === "batches" });

    const queryKey = `${statusFilter}|${batchFilter}|${dateFrom}|${dateTo}|${page}|${pageSize}`;
    const prevQueryKeyRef = useRef(queryKey);
    useEffect(() => {
        if (prevQueryKeyRef.current !== queryKey) {
            prevQueryKeyRef.current = queryKey;
            if (activeTab === "calls") {
                refetchCalls();
            }
        }
    }, [queryKey, activeTab, refetchCalls]);

    const parsedCalls = normalizePaginatedCalls(callsData, page, pageSize);
    const totalPages = Math.max(
        1,
        Math.ceil(parsedCalls.total / Math.max(1, parsedCalls.pageSize))
    );
    const batches = normalizeBatches(batchesData);

    const handleClearFilters = () => {
        setStatusFilter("");
        setBatchFilter("");
        setDateFrom("");
        setDateTo("");
        setPage(1);
        const nextParams = new URLSearchParams(searchParams);
        nextParams.delete("batch");
        setSearchParams(nextParams, { replace: true });
    };

    const handleCancelCall = async (callId) => {
        setActionFeedback(null);
        try {
            await cancelCall(callId);
            setActionFeedback({
                tone: "success",
                text: `Call #${callId} canceled.`,
            });
            refetchCalls();
        } catch (err) {
            setActionFeedback({
                tone: "error",
                text: err?.message || `Could not cancel call #${callId}.`,
            });
        }
    };

    const handleCancelBatch = async (batchId) => {
        setBusyBatchId(batchId);
        setActionFeedback(null);
        try {
            const res = await cancelBatch(batchId);
            const count = res?.canceled_count ?? res?.cancelled_count ?? null;
            setActionFeedback({
                tone: "success",
                text:
                    count !== null
                        ? `Canceled ${count} queued call(s) in batch #${batchId}.`
                        : `Canceled remaining queued calls in batch #${batchId}.`,
            });
            refetchBatches();
            refetchCalls();
        } catch (err) {
            setActionFeedback({
                tone: "error",
                text: err?.message || `Could not cancel batch #${batchId}.`,
            });
        } finally {
            setBusyBatchId(null);
            setConfirmingBatchId(null);
        }
    };

    const handleInspectBatch = (batchId) => {
        setBatchFilter(String(batchId));
        setStatusFilter("");
        setPage(1);
        setActiveTab("calls");
        const nextParams = new URLSearchParams(searchParams);
        nextParams.set("batch", String(batchId));
        setSearchParams(nextParams, { replace: true });
    };

    const hasFilters = Boolean(statusFilter || batchFilter || dateFrom || dateTo);

    return (
        <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                    <h1 className="text-xl font-bold tracking-tight text-slate-900">
                        Call History
                    </h1>
                    <p className="mt-0.5 text-[13px] text-slate-600">
                        Your submitted outbound calls and upload batches. Polls every 2
                        seconds while this tab is visible.
                    </p>
                </div>

                <div className="inline-flex rounded-md border border-slate-300 bg-white p-0.5">
                    <button
                        type="button"
                        onClick={() => setActiveTab("calls")}
                        className={`cursor-pointer rounded px-3 py-1.5 text-xs font-semibold transition-colors ${activeTab === "calls"
                                ? "bg-blue-700 text-white"
                                : "text-slate-600 hover:text-slate-900"
                            }`}
                    >
                        Calls
                    </button>
                    <button
                        type="button"
                        onClick={() => setActiveTab("batches")}
                        className={`cursor-pointer rounded px-3 py-1.5 text-xs font-semibold transition-colors ${activeTab === "batches"
                                ? "bg-blue-700 text-white"
                                : "text-slate-600 hover:text-slate-900"
                            }`}
                    >
                        Batches
                    </button>
                </div>
            </div>

            {actionFeedback ? (
                <div
                    role={actionFeedback.tone === "error" ? "alert" : "status"}
                    className={`flex items-center justify-between gap-3 rounded-md border px-3.5 py-2 text-xs ${actionFeedback.tone === "error"
                            ? "border-red-200 bg-red-50 text-red-700"
                            : "border-emerald-200 bg-emerald-50 text-emerald-800"
                        }`}
                >
                    <span>{actionFeedback.text}</span>
                    <button
                        type="button"
                        onClick={() => setActionFeedback(null)}
                        className="cursor-pointer font-semibold hover:underline"
                    >
                        Dismiss
                    </button>
                </div>
            ) : null}

            {activeTab === "calls" ? (
                <>
                    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
                        <div className="flex flex-wrap items-end gap-3">
                            <div className="flex flex-col gap-1">
                                <label
                                    htmlFor="filter-status"
                                    className="text-xs font-semibold text-slate-600"
                                >
                                    Status
                                </label>
                                <select
                                    id="filter-status"
                                    value={statusFilter}
                                    onChange={(e) => {
                                        setStatusFilter(e.target.value);
                                        setPage(1);
                                    }}
                                    className={FILTER_INPUT_CLASS}
                                >
                                    <option value="">All statuses</option>
                                    {ALL_STATUSES.map((status) => (
                                        <option key={status} value={status}>
                                            {status}
                                        </option>
                                    ))}
                                </select>
                            </div>

                            <div className="flex flex-col gap-1">
                                <label
                                    htmlFor="filter-batch"
                                    className="text-xs font-semibold text-slate-600"
                                >
                                    Batch ID
                                </label>
                                <input
                                    id="filter-batch"
                                    type="number"
                                    min="1"
                                    placeholder="Any"
                                    value={batchFilter}
                                    onChange={(e) => {
                                        setBatchFilter(e.target.value);
                                        setPage(1);
                                    }}
                                    className={`${FILTER_INPUT_CLASS} w-28 font-mono`}
                                />
                            </div>

                            <div className="flex flex-col gap-1">
                                <label
                                    htmlFor="filter-from"
                                    className="text-xs font-semibold text-slate-600"
                                >
                                    From date
                                </label>
                                <input
                                    id="filter-from"
                                    type="date"
                                    value={dateFrom}
                                    onChange={(e) => {
                                        setDateFrom(e.target.value);
                                        setPage(1);
                                    }}
                                    className={FILTER_INPUT_CLASS}
                                />
                            </div>

                            <div className="flex flex-col gap-1">
                                <label
                                    htmlFor="filter-to"
                                    className="text-xs font-semibold text-slate-600"
                                >
                                    To date
                                </label>
                                <input
                                    id="filter-to"
                                    type="date"
                                    value={dateTo}
                                    onChange={(e) => {
                                        setDateTo(e.target.value);
                                        setPage(1);
                                    }}
                                    className={FILTER_INPUT_CLASS}
                                />
                            </div>

                            <div className="flex flex-col gap-1">
                                <label
                                    htmlFor="filter-page-size"
                                    className="text-xs font-semibold text-slate-600"
                                >
                                    Per page
                                </label>
                                <select
                                    id="filter-page-size"
                                    value={pageSize}
                                    onChange={(e) => {
                                        setPageSize(Number(e.target.value));
                                        setPage(1);
                                    }}
                                    className={FILTER_INPUT_CLASS}
                                >
                                    <option value={25}>25</option>
                                    <option value={50}>50</option>
                                    <option value={100}>100</option>
                                </select>
                            </div>

                            {hasFilters ? (
                                <button
                                    type="button"
                                    onClick={handleClearFilters}
                                    className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                                >
                                    Clear filters
                                </button>
                            ) : null}

                            <button
                                type="button"
                                onClick={refetchCalls}
                                className="ml-auto cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                            >
                                Refresh
                            </button>
                        </div>
                    </div>

                    {callsError ? (
                        <div
                            role="alert"
                            className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700"
                        >
                            {callsError}
                        </div>
                    ) : null}

                    <CallTable
                        calls={parsedCalls.items}
                        loading={callsLoading}
                        onCancel={handleCancelCall}
                        onSelectCall={(call) => setSelectedCall(call)}
                        emptyTitle={
                            hasFilters ? "No calls match your filters" : "No calls yet"
                        }
                        emptyMessage={
                            hasFilters
                                ? "Try clearing your filters or selecting a broader date range."
                                : "Queue a single phone number or upload a CSV from the Dashboard."
                        }
                    />

                    <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-600">
                        <span className="tabular-nums">
                            Showing{" "}
                            <strong className="font-semibold text-slate-900">
                                {parsedCalls.items.length}
                            </strong>{" "}
                            of{" "}
                            <strong className="font-semibold text-slate-900">
                                {parsedCalls.total.toLocaleString()}
                            </strong>{" "}
                            call(s) · Page {page} of {totalPages}
                        </span>

                        <div className="flex items-center gap-2">
                            <button
                                type="button"
                                disabled={page <= 1}
                                onClick={() => setPage((p) => Math.max(1, p - 1))}
                                className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-45"
                            >
                                Previous
                            </button>
                            <button
                                type="button"
                                disabled={page >= totalPages}
                                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                                className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-45"
                            >
                                Next
                            </button>
                        </div>
                    </div>
                </>
            ) : (
                <>
                    {batchesError ? (
                        <div
                            role="alert"
                            className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700"
                        >
                            {batchesError}
                        </div>
                    ) : null}

                    {batchesLoading && batches.length === 0 ? (
                        <div className="flex flex-col items-center justify-center gap-2 rounded-md border border-slate-200 bg-white py-10 text-slate-600">
                            <div className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-blue-700" />
                            <span className="text-xs">Loading batches…</span>
                        </div>
                    ) : batches.length === 0 ? (
                        <div className="flex flex-col items-center justify-center gap-1 rounded-md border border-slate-200 bg-white px-5 py-10 text-center">
                            <p className="text-sm font-semibold text-slate-800">
                                No batches yet
                            </p>
                            <p className="text-xs text-slate-500">
                                Every single-call submission or CSV upload creates a batch here.
                            </p>
                        </div>
                    ) : (
                        <div className="w-full overflow-x-auto rounded-md border border-slate-200 bg-white">
                            <table className="w-full border-collapse text-[13px]">
                                <thead className="bg-slate-100">
                                    <tr>
                                        <th className="border-b border-slate-200 px-3 py-2.5 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                            Batch
                                        </th>
                                        <th className="border-b border-slate-200 px-3 py-2.5 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                            Source
                                        </th>
                                        <th className="border-b border-slate-200 px-3 py-2.5 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                            Rows (Valid / Invalid)
                                        </th>
                                        <th className="border-b border-slate-200 px-3 py-2.5 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                            Progress
                                        </th>
                                        <th className="border-b border-slate-200 px-3 py-2.5 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                            Submitted
                                        </th>
                                        <th className="border-b border-slate-200 px-3 py-2.5 text-right text-[11px] font-bold uppercase tracking-wider text-slate-600">
                                            Actions
                                        </th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {batches.map((batch) => {
                                        const total = Number(batch.total_rows ?? 0);
                                        const valid = Number(batch.valid_rows ?? 0);
                                        const invalid = Number(batch.invalid_rows ?? 0);
                                        const queued = Number(
                                            batch.queued_count ?? batch.queued ?? 0
                                        );
                                        const completed = Number(
                                            batch.completed_count ?? batch.completed ?? 0
                                        );
                                        const failed = Number(batch.failed_count ?? batch.failed ?? 0);
                                        const canceled = Number(
                                            batch.canceled_count ?? batch.canceled ?? 0
                                        );
                                        const done =
                                            Number(
                                                batch.terminal_count ?? completed + failed + canceled
                                            ) || 0;
                                        const progressPct =
                                            valid > 0 ? Math.min(100, Math.round((done / valid) * 100)) : 0;
                                        const canCancel =
                                            batch.queued_count !== undefined
                                                ? queued > 0
                                                : batch.queued !== undefined
                                                    ? queued > 0
                                                    : true;
                                        const isConfirming = confirmingBatchId === batch.id;
                                        const isBusy = busyBatchId === batch.id;

                                        return (
                                            <tr
                                                key={batch.id}
                                                className="border-b border-slate-100 last:border-none hover:bg-slate-50"
                                            >
                                                <td className="px-3 py-2.5 font-mono text-xs font-semibold text-slate-800 tabular-nums">
                                                    #{batch.id}
                                                </td>
                                                <td className="px-3 py-2.5">
                                                    <div className="flex flex-col">
                                                        <span className="font-medium capitalize text-slate-800">
                                                            {batch.source || "unknown"}
                                                        </span>
                                                        {batch.file_name ? (
                                                            <span className="max-w-[200px] truncate text-[11px] text-slate-500">
                                                                {batch.file_name}
                                                            </span>
                                                        ) : null}
                                                    </div>
                                                </td>
                                                <td className="whitespace-nowrap px-3 py-2.5 text-xs tabular-nums">
                                                    <span className="font-semibold text-slate-900">
                                                        {total}
                                                    </span>{" "}
                                                    <span className="text-slate-500">
                                                        ({valid} valid /{" "}
                                                        <span className={invalid > 0 ? "text-red-700" : ""}>
                                                            {invalid} invalid
                                                        </span>
                                                        )
                                                    </span>
                                                </td>
                                                <td className="min-w-[180px] px-3 py-2.5">
                                                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                                                        <div
                                                            className="h-full rounded-full bg-blue-700 transition-[width] duration-200"
                                                            style={{ width: `${progressPct}%` }}
                                                        />
                                                    </div>
                                                    <div className="mt-1 text-[11px] text-slate-500 tabular-nums">
                                                        {batch.queued_count !== undefined ||
                                                            batch.queued !== undefined
                                                            ? `${queued} queued · ${completed} done · ${failed} failed`
                                                            : `${progressPct}% complete`}
                                                    </div>
                                                </td>
                                                <td className="whitespace-nowrap px-3 py-2.5 text-xs text-slate-600 tabular-nums">
                                                    {formatTimestamp(batch.created_at)}
                                                </td>
                                                <td className="whitespace-nowrap px-3 py-2.5 text-right">
                                                    <div className="inline-flex items-center gap-1.5">
                                                        {canCancel ? (
                                                            isConfirming ? (
                                                                <>
                                                                    <button
                                                                        type="button"
                                                                        disabled={isBusy}
                                                                        onClick={() => handleCancelBatch(batch.id)}
                                                                        className="cursor-pointer rounded-md bg-red-700 px-2 py-1 text-xs font-semibold text-white hover:bg-red-800 disabled:opacity-55"
                                                                    >
                                                                        {isBusy ? "Canceling…" : "Confirm"}
                                                                    </button>
                                                                    <button
                                                                        type="button"
                                                                        disabled={isBusy}
                                                                        onClick={() => setConfirmingBatchId(null)}
                                                                        className="cursor-pointer rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                                                                    >
                                                                        Keep
                                                                    </button>
                                                                </>
                                                            ) : (
                                                                <button
                                                                    type="button"
                                                                    onClick={() => setConfirmingBatchId(batch.id)}
                                                                    className="cursor-pointer rounded-md border border-red-200 bg-white px-2 py-1 text-xs font-semibold text-red-700 hover:bg-red-50"
                                                                >
                                                                    Cancel queued
                                                                </button>
                                                            )
                                                        ) : null}
                                                        <button
                                                            type="button"
                                                            onClick={() => handleInspectBatch(batch.id)}
                                                            className="cursor-pointer rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                                                        >
                                                            View calls
                                                        </button>
                                                    </div>
                                                </td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>
                    )}
                </>
            )}

            <CallDetailModal
                callId={selectedCall?.id ?? null}
                initialCall={selectedCall}
                onClose={() => {
                    setSelectedCall(null);
                    if (searchParams.has("call")) {
                        const nextParams = new URLSearchParams(searchParams);
                        nextParams.delete("call");
                        setSearchParams(nextParams, { replace: true });
                    }
                }}
                onCanceled={() => {
                    refetchCalls();
                    refetchBatches();
                }}
            />
        </div>
    );
}