export const TERMINAL_STATUSES = new Set([
    "completed",
    "failed",
    "busy",
    "no_answer",
    "canceled",
    "invalid",
]);

export const OCCUPYING_STATUSES = new Set([
    "dispatching",
    "initiated",
    "ringing",
    "in_progress",
    "unverified",
]);

export const STATUS_META = {
    queued: {
        label: "Queued",
        badgeClass: "border-slate-300 bg-slate-100 text-slate-700",
        occupiesSlot: false,
        terminal: false,
    },
    dispatching: {
        label: "Dispatching",
        badgeClass: "border-indigo-200 bg-indigo-50 text-indigo-800",
        occupiesSlot: true,
        terminal: false,
    },
    initiated: {
        label: "Initiated",
        badgeClass: "border-sky-200 bg-sky-50 text-sky-800",
        occupiesSlot: true,
        terminal: false,
    },
    ringing: {
        label: "Ringing",
        badgeClass: "border-amber-200 bg-amber-50 text-amber-800",
        occupiesSlot: true,
        terminal: false,
    },
    in_progress: {
        label: "In Progress",
        badgeClass: "border-blue-300 bg-blue-100 text-blue-800",
        occupiesSlot: true,
        terminal: false,
    },
    unverified: {
        label: "Unverified",
        badgeClass: "border-orange-300 bg-orange-100 text-orange-800",
        occupiesSlot: true,
        terminal: false,
    },
    completed: {
        label: "Completed",
        badgeClass: "border-emerald-200 bg-emerald-100 text-emerald-800",
        occupiesSlot: false,
        terminal: true,
    },
    failed: {
        label: "Failed",
        badgeClass: "border-red-200 bg-red-100 text-red-800",
        occupiesSlot: false,
        terminal: true,
    },
    busy: {
        label: "Busy",
        badgeClass: "border-pink-200 bg-pink-100 text-pink-800",
        occupiesSlot: false,
        terminal: true,
    },
    no_answer: {
        label: "No Answer",
        badgeClass: "border-yellow-200 bg-yellow-100 text-yellow-800",
        occupiesSlot: false,
        terminal: true,
    },
    canceled: {
        label: "Canceled",
        badgeClass: "border-slate-300 bg-slate-200 text-slate-600",
        occupiesSlot: false,
        terminal: true,
    },
    invalid: {
        label: "Invalid",
        badgeClass: "border-fuchsia-200 bg-fuchsia-100 text-fuchsia-800",
        occupiesSlot: false,
        terminal: true,
    },
};

export const ALL_STATUSES = Object.keys(STATUS_META);

function formatFallbackLabel(raw) {
    if (!raw) return "Unknown";
    return String(raw)
        .replace(/[_-]+/g, " ")
        .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export default function StatusBadge({ status, className = "" }) {
    const key = typeof status === "string" ? status.toLowerCase() : "";
    const meta = STATUS_META[key];

    const badgeClass = meta
        ? meta.badgeClass
        : "border-slate-300 bg-slate-100 text-slate-600";
    const label = meta ? meta.label : formatFallbackLabel(status);
    const title = meta
        ? meta.occupiesSlot
            ? "Occupies a concurrency slot"
            : meta.terminal
                ? "Terminal status"
                : "Waiting in queue"
        : `Unrecognized status: ${String(status)}`;

    return (
        <span
            title={title}
            className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold tracking-[0.01em] ${badgeClass} ${className}`}
        >
            {label}
        </span>
    );
}