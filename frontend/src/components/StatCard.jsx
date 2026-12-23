const VALUE_TONES = {
    default: "text-slate-900",
    accent: "text-blue-700",
    ok: "text-emerald-700",
    warn: "text-amber-700",
    danger: "text-red-700",
};

export default function StatCard({
    label,
    value,
    sub = null,
    tone = "default",
    loading = false,
}) {
    const displayValue =
        loading && (value === null || value === undefined)
            ? "…"
            : value === null || value === undefined
                ? "—"
                : typeof value === "number"
                    ? value.toLocaleString()
                    : value;

    return (
        <div className="rounded-lg border border-slate-200 bg-white px-4 py-3.5 shadow-sm">
            <div className="mb-1 text-xs font-medium text-slate-600">{label}</div>
            <div
                className={`text-[26px] font-bold leading-tight tracking-tight tabular-nums ${VALUE_TONES[tone] || VALUE_TONES.default
                    }`}
            >
                {displayValue}
            </div>
            {sub ? <div className="mt-1 text-xs text-slate-500">{sub}</div> : null}
        </div>
    );
}