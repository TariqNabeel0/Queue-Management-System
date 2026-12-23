import { useState } from "react";
import StatusBadge from "./StatusBadge";

function formatTimestamp(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "—";
    return date.toLocaleString(undefined, {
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

export default function CallTable({
    calls = [],
    loading = false,
    emptyTitle = "No calls found",
    emptyMessage = "Submit a phone number or upload a CSV to queue outbound calls.",
    onCancel = null,
    onSelectCall = null,
    showBatch = true,
    showOwner = false,
    showError = true,
    showDuration = true,
    compact = false,
}) {
    const [confirmingId, setConfirmingId] = useState(null);
    const [busyId, setBusyId] = useState(null);

    const cellPad = compact ? "px-2.5 py-2" : "px-3 py-2.5";

    const handleConfirmCancel = async (callId) => {
        if (typeof onCancel !== "function") return;
        setBusyId(callId);
        try {
            await onCancel(callId);
        } finally {
            setBusyId(null);
            setConfirmingId(null);
        }
    };

    if (loading && (!calls || calls.length === 0)) {
        return (
            <div className="flex flex-col items-center justify-center gap-2 rounded-md border border-slate-200 bg-white px-5 py-10 text-center text-slate-600">
                <div
                    className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-blue-700"
                    aria-label="Loading calls"
                />
                <span className="text-xs">Loading calls…</span>
            </div>
        );
    }

    if (!calls || calls.length === 0) {
        return (
            <div className="flex flex-col items-center justify-center gap-1 rounded-md border border-slate-200 bg-white px-5 py-10 text-center">
                <p className="text-sm font-semibold text-slate-800">{emptyTitle}</p>
                <p className="text-xs text-slate-500">{emptyMessage}</p>
            </div>
        );
    }

    return (
        <div className="w-full overflow-x-auto rounded-md border border-slate-200 bg-white">
            <table className="w-full border-collapse text-[13px]">
                <thead className="bg-slate-100">
                    <tr>
                        <th
                            className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                        >
                            ID
                        </th>
                        <th
                            className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                        >
                            Phone Number
                        </th>
                        {showOwner ? (
                            <th
                                className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                            >
                                User
                            </th>
                        ) : null}
                        <th
                            className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                        >
                            Status
                        </th>
                        {showBatch ? (
                            <th
                                className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                            >
                                Batch
                            </th>
                        ) : null}
                        {showDuration ? (
                            <th
                                className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                            >
                                Duration
                            </th>
                        ) : null}
                        <th
                            className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                        >
                            Queued At
                        </th>
                        {!compact ? (
                            <th
                                className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                            >
                                Dispatched At
                            </th>
                        ) : null}
                        {showError ? (
                            <th
                                className={`whitespace-nowrap border-b border-slate-200 text-left text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                            >
                                Note / Reason
                            </th>
                        ) : null}
                        {onSelectCall || onCancel ? (
                            <th
                                className={`whitespace-nowrap border-b border-slate-200 text-right text-[11px] font-bold uppercase tracking-wider text-slate-600 ${cellPad}`}
                            >
                                Actions
                            </th>
                        ) : null}
                    </tr>
                </thead>
                <tbody>
                    {calls.map((call) => {
                        const isQueued = call.status === "queued";
                        const isConfirming = confirmingId === call.id;
                        const isBusy = busyId === call.id;
                        const noteText = call.invalid_reason || call.last_error || "";
                        const originalDiffers =
                            call.original_input && call.original_input !== call.phone_number;

                        return (
                            <tr
                                key={call.id}
                                className="border-b border-slate-100 transition-colors last:border-none hover:bg-slate-50"
                            >
                                <td
                                    className={`whitespace-nowrap font-mono text-xs text-slate-500 tabular-nums ${cellPad}`}
                                >
                                    #{call.id}
                                </td>
                                <td className={`whitespace-nowrap ${cellPad}`}>
                                    <div className="font-mono font-medium text-slate-900">
                                        {call.phone_number || call.original_input || "—"}
                                    </div>
                                    {originalDiffers ? (
                                        <div className="text-[11px] text-slate-400">
                                            raw: {call.original_input}
                                        </div>
                                    ) : null}
                                </td>
                                {showOwner ? (
                                    <td className={`max-w-[160px] truncate text-xs text-slate-600 ${cellPad}`}>
                                        {call.user_email || call.user_name || (call.user_id ? `User #${call.user_id}` : "—")}
                                    </td>
                                ) : null}
                                <td className={`whitespace-nowrap ${cellPad}`}>
                                    <StatusBadge status={call.status} />
                                </td>
                                {showBatch ? (
                                    <td
                                        className={`whitespace-nowrap font-mono text-xs text-slate-600 tabular-nums ${cellPad}`}
                                    >
                                        {call.batch_id ? `#${call.batch_id}` : "—"}
                                    </td>
                                ) : null}
                                {showDuration ? (
                                    <td
                                        className={`whitespace-nowrap font-mono text-xs text-slate-700 tabular-nums ${cellPad}`}
                                    >
                                        {formatDuration(call.duration_seconds)}
                                    </td>
                                ) : null}
                                <td
                                    className={`whitespace-nowrap text-xs text-slate-600 tabular-nums ${cellPad}`}
                                >
                                    {formatTimestamp(call.queued_at || call.created_at)}
                                </td>
                                {!compact ? (
                                    <td
                                        className={`whitespace-nowrap text-xs text-slate-600 tabular-nums ${cellPad}`}
                                    >
                                        {formatTimestamp(call.dispatched_at)}
                                    </td>
                                ) : null}
                                {showError ? (
                                    <td className={`max-w-[220px] ${cellPad}`}>
                                        {noteText ? (
                                            <span
                                                title={noteText}
                                                className="block truncate text-xs text-red-700"
                                            >
                                                {noteText}
                                            </span>
                                        ) : (
                                            <span className="text-xs text-slate-400">—</span>
                                        )}
                                    </td>
                                ) : null}
                                {onSelectCall || onCancel ? (
                                    <td className={`whitespace-nowrap text-right ${cellPad}`}>
                                        <div className="inline-flex items-center justify-end gap-1.5">
                                            {isQueued && onCancel ? (
                                                isConfirming ? (
                                                    <>
                                                        <button
                                                            type="button"
                                                            disabled={isBusy}
                                                            onClick={() => handleConfirmCancel(call.id)}
                                                            className="cursor-pointer rounded-md bg-red-700 px-2 py-1 text-xs font-semibold text-white transition-colors hover:bg-red-800 disabled:cursor-not-allowed disabled:opacity-55"
                                                        >
                                                            {isBusy ? "Canceling…" : "Confirm"}
                                                        </button>
                                                        <button
                                                            type="button"
                                                            disabled={isBusy}
                                                            onClick={() => setConfirmingId(null)}
                                                            className="cursor-pointer rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100 disabled:opacity-55"
                                                        >
                                                            Keep
                                                        </button>
                                                    </>
                                                ) : (
                                                    <button
                                                        type="button"
                                                        onClick={() => setConfirmingId(call.id)}
                                                        className="cursor-pointer rounded-md border border-red-200 bg-white px-2 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-50"
                                                    >
                                                        Cancel
                                                    </button>
                                                )
                                            ) : null}

                                            {onSelectCall ? (
                                                <button
                                                    type="button"
                                                    onClick={() => onSelectCall(call)}
                                                    className="cursor-pointer rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100"
                                                >
                                                    Details
                                                </button>
                                            ) : null}
                                        </div>
                                    </td>
                                ) : null}
                            </tr>
                        );
                    })}
                </tbody>
            </table>
        </div>
    );
}