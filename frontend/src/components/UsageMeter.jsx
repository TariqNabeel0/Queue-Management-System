export default function UsageMeter({
    label,
    used = 0,
    limit = 0,
    unit = "",
    description = null,
    note = null,
    highlightSaturated = true,
}) {
    const safeUsed = Number.isFinite(Number(used)) ? Math.max(0, Number(used)) : 0;
    const safeLimit = Number.isFinite(Number(limit)) ? Math.max(0, Number(limit)) : 0;

    const isPaused = safeLimit === 0;
    const rawPct = safeLimit > 0 ? (safeUsed / safeLimit) * 100 : 0;
    const clampedPct = Math.min(100, Math.max(0, rawPct));
    const isSaturated = highlightSaturated && !isPaused && safeUsed >= safeLimit;
    const isWarning = !isSaturated && !isPaused && rawPct >= 80;

    const containerClass = isSaturated
        ? "border-red-200 bg-red-50"
        : isWarning
            ? "border-amber-200 bg-amber-50"
            : isPaused
                ? "border-slate-300 bg-slate-100"
                : "border-slate-200 bg-white";

    const fillClass = isSaturated
        ? "bg-red-700"
        : isWarning
            ? "bg-amber-600"
            : "bg-blue-700";

    const valueColorClass = isSaturated
        ? "text-red-700"
        : isWarning
            ? "text-amber-700"
            : "text-slate-900";

    return (
        <div
            className={`rounded-lg border px-4 py-3.5 shadow-sm transition-colors ${containerClass}`}
        >
            <div className="mb-2 flex items-baseline justify-between gap-2">
                <span className="text-[13px] font-semibold text-slate-900">{label}</span>
                <span className={`font-mono text-base font-bold tabular-nums ${valueColorClass}`}>
                    {safeUsed} / {safeLimit}
                    {unit ? (
                        <span className="ml-1 font-sans text-xs font-medium text-slate-500">
                            {unit}
                        </span>
                    ) : null}
                </span>
            </div>

            <div
                className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200"
                role="progressbar"
                aria-valuenow={safeUsed}
                aria-valuemin={0}
                aria-valuemax={safeLimit}
                aria-label={label}
            >
                <div
                    className={`h-full rounded-full transition-[width] duration-200 ease-out ${fillClass}`}
                    style={{ width: `${isPaused ? 0 : clampedPct}%` }}
                />
            </div>

            <div className="mt-2 flex items-center justify-between gap-2 text-xs text-slate-600">
                <span className="truncate">
                    {note || description || (isPaused ? "Limit set to 0 — paused" : `${Math.round(clampedPct)}% utilized`)}
                </span>

                {isPaused ? (
                    <span className="shrink-0 rounded bg-slate-600 px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white">
                        Paused
                    </span>
                ) : isSaturated ? (
                    <span className="shrink-0 rounded bg-red-700 px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white">
                        Full
                    </span>
                ) : isWarning ? (
                    <span className="shrink-0 rounded bg-amber-600 px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-white">
                        High
                    </span>
                ) : null}
            </div>
        </div>
    );
}