import { useEffect, useState } from "react";

const DEFAULT_VALUES = {
    global_cps: "5",
    personal_cps: "2",
    global_concurrency: "10",
    scheduler_enabled: true,
    provider_mode: "mock",
    mock_min_duration_seconds: "20",
    mock_max_duration_seconds: "300",
    mock_failure_rate_percent: "10",
    stale_call_timeout_seconds: "900",
    dispatch_claim_timeout_seconds: "60",
};

function parseBool(value, fallback = true) {
    if (typeof value === "boolean") return value;
    if (typeof value === "string") {
        const normalized = value.trim().toLowerCase();
        if (normalized === "true" || normalized === "1") return true;
        if (normalized === "false" || normalized === "0") return false;
    }
    if (typeof value === "number") return value !== 0;
    return fallback;
}

function normalizeSettings(raw) {
    let map = {};
    let updatedAt = null;
    let updatedBy = null;

    if (Array.isArray(raw)) {
        raw.forEach((row) => {
            if (row?.key !== undefined) {
                map[row.key] = row.value;
                if (row.updated_at && (!updatedAt || row.updated_at > updatedAt)) {
                    updatedAt = row.updated_at;
                    updatedBy = row.updated_by ?? null;
                }
            }
        });
    } else if (raw && typeof raw === "object") {
        map = raw.settings && typeof raw.settings === "object" ? raw.settings : raw;
        updatedAt = raw.updated_at ?? null;
        updatedBy = raw.updated_by ?? null;
    }

    return {
        values: {
            global_cps: String(map.global_cps ?? DEFAULT_VALUES.global_cps),
            personal_cps: String(map.personal_cps ?? DEFAULT_VALUES.personal_cps),
            global_concurrency: String(
                map.global_concurrency ?? DEFAULT_VALUES.global_concurrency
            ),
            scheduler_enabled: parseBool(
                map.scheduler_enabled,
                DEFAULT_VALUES.scheduler_enabled
            ),
            provider_mode: String(
                map.provider_mode ?? DEFAULT_VALUES.provider_mode
            ).toLowerCase(),
            mock_min_duration_seconds: String(
                map.mock_min_duration_seconds ?? DEFAULT_VALUES.mock_min_duration_seconds
            ),
            mock_max_duration_seconds: String(
                map.mock_max_duration_seconds ?? DEFAULT_VALUES.mock_max_duration_seconds
            ),
            mock_failure_rate_percent: String(
                map.mock_failure_rate_percent ?? DEFAULT_VALUES.mock_failure_rate_percent
            ),
            stale_call_timeout_seconds: String(
                map.stale_call_timeout_seconds ??
                DEFAULT_VALUES.stale_call_timeout_seconds
            ),
            dispatch_claim_timeout_seconds: String(
                map.dispatch_claim_timeout_seconds ??
                DEFAULT_VALUES.dispatch_claim_timeout_seconds
            ),
        },
        updatedAt,
        updatedBy,
    };
}

function validateNonNegativeInt(raw, label, { min = 0, max = 100000 } = {}) {
    const str = String(raw).trim();
    if (str === "" || !/^\d+$/.test(str)) {
        return `${label} must be a whole number.`;
    }
    const num = Number(str);
    if (num < min || num > max) {
        return `${label} must be between ${min} and ${max.toLocaleString()}.`;
    }
    return null;
}

function validateAll(values) {
    const errors = {};

    const eGlobalCps = validateNonNegativeInt(values.global_cps, "Global CPS", {
        min: 0,
        max: 1000,
    });
    if (eGlobalCps) errors.global_cps = eGlobalCps;

    const ePersonalCps = validateNonNegativeInt(
        values.personal_cps,
        "Personal CPS",
        { min: 0, max: 1000 }
    );
    if (ePersonalCps) errors.personal_cps = ePersonalCps;

    if (
        !eGlobalCps &&
        !ePersonalCps &&
        Number(values.personal_cps) > Number(values.global_cps)
    ) {
        errors.personal_cps = "Personal CPS cannot exceed Global CPS.";
    }

    const eConcurrency = validateNonNegativeInt(
        values.global_concurrency,
        "Global concurrency",
        { min: 0, max: 10000 }
    );
    if (eConcurrency) errors.global_concurrency = eConcurrency;

    const eMinDur = validateNonNegativeInt(
        values.mock_min_duration_seconds,
        "Min mock duration",
        { min: 1, max: 3600 }
    );
    if (eMinDur) errors.mock_min_duration_seconds = eMinDur;

    const eMaxDur = validateNonNegativeInt(
        values.mock_max_duration_seconds,
        "Max mock duration",
        { min: 1, max: 7200 }
    );
    if (eMaxDur) errors.mock_max_duration_seconds = eMaxDur;

    if (
        !eMinDur &&
        !eMaxDur &&
        Number(values.mock_min_duration_seconds) >
        Number(values.mock_max_duration_seconds)
    ) {
        errors.mock_max_duration_seconds =
            "Max duration must be greater than or equal to min duration.";
    }

    const eFailRate = validateNonNegativeInt(
        values.mock_failure_rate_percent,
        "Failure rate",
        { min: 0, max: 100 }
    );
    if (eFailRate) errors.mock_failure_rate_percent = eFailRate;

    const eStale = validateNonNegativeInt(
        values.stale_call_timeout_seconds,
        "Stale call timeout",
        { min: 10, max: 86400 }
    );
    if (eStale) errors.stale_call_timeout_seconds = eStale;

    const eClaim = validateNonNegativeInt(
        values.dispatch_claim_timeout_seconds,
        "Dispatch claim timeout",
        { min: 5, max: 3600 }
    );
    if (eClaim) errors.dispatch_claim_timeout_seconds = eClaim;

    return errors;
}

const INPUT_CLASS =
    "w-full rounded-md border border-slate-300 bg-white px-2.5 py-2 text-[13px] text-slate-900 tabular-nums focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-200 disabled:bg-slate-100 disabled:text-slate-500";
const INPUT_ERR_CLASS =
    "w-full rounded-md border border-red-400 bg-white px-2.5 py-2 text-[13px] text-slate-900 tabular-nums focus:border-red-600 focus:outline-none focus:ring-2 focus:ring-red-200 disabled:bg-slate-100";

export default function LimitsForm({ settings, onSave }) {
    const initial = normalizeSettings(settings);
    const [values, setValues] = useState(initial.values);
    const [baseline, setBaseline] = useState(initial.values);
    const [meta, setMeta] = useState({
        updatedAt: initial.updatedAt,
        updatedBy: initial.updatedBy,
    });
    const [dirty, setDirty] = useState(false);
    const [errors, setErrors] = useState({});
    const [saving, setSaving] = useState(false);
    const [saveError, setSaveError] = useState(null);
    const [saveSuccess, setSaveSuccess] = useState(null);

    useEffect(() => {
        if (!settings || dirty) return;
        const normalized = normalizeSettings(settings);
        setValues(normalized.values);
        setBaseline(normalized.values);
        setMeta({
            updatedAt: normalized.updatedAt,
            updatedBy: normalized.updatedBy,
        });
    }, [settings, dirty]);

    const updateField = (key, value) => {
        setValues((prev) => ({ ...prev, [key]: value }));
        setDirty(true);
        setSaveSuccess(null);
        setSaveError(null);
        if (errors[key]) {
            setErrors((prev) => {
                const next = { ...prev };
                delete next[key];
                return next;
            });
        }
    };

    const handleReset = () => {
        setValues(baseline);
        setErrors({});
        setDirty(false);
        setSaveError(null);
        setSaveSuccess(null);
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        setSaveError(null);
        setSaveSuccess(null);

        const validationErrors = validateAll(values);
        if (Object.keys(validationErrors).length > 0) {
            setErrors(validationErrors);
            return;
        }

        const payload = {
            global_cps: Number(values.global_cps),
            personal_cps: Number(values.personal_cps),
            global_concurrency: Number(values.global_concurrency),
            scheduler_enabled: Boolean(values.scheduler_enabled),
            provider_mode: values.provider_mode === "live" ? "live" : "mock",
            mock_min_duration_seconds: Number(values.mock_min_duration_seconds),
            mock_max_duration_seconds: Number(values.mock_max_duration_seconds),
            mock_failure_rate_percent: Number(values.mock_failure_rate_percent),
            stale_call_timeout_seconds: Number(values.stale_call_timeout_seconds),
            dispatch_claim_timeout_seconds: Number(
                values.dispatch_claim_timeout_seconds
            ),
        };

        setSaving(true);
        try {
            const updated = await onSave(payload);
            const normalized = normalizeSettings(updated ?? payload);
            setValues(normalized.values);
            setBaseline(normalized.values);
            setMeta({
                updatedAt: normalized.updatedAt ?? new Date().toISOString(),
                updatedBy: normalized.updatedBy,
            });
            setDirty(false);
            setErrors({});
            setSaveSuccess(
                `Saved at ${new Date().toLocaleTimeString()} — changes take effect on the next scheduler tick.`
            );
        } catch (err) {
            setSaveError(err?.message || "Failed to update settings.");
        } finally {
            setSaving(false);
        }
    };

    const isSwitchingToLive =
        values.provider_mode === "live" && baseline.provider_mode !== "live";
    const lastUpdatedLabel = meta.updatedAt
        ? new Date(meta.updatedAt).toLocaleString()
        : null;

    return (
        <form
            onSubmit={handleSubmit}
            className="flex flex-col gap-5 rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
            noValidate
        >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                <div>
                    <h3 className="text-sm font-semibold text-slate-900">
                        Scheduler Limits & Runtime Settings
                    </h3>
                    <p className="text-xs text-slate-500">
                        Lowering limits never aborts active calls; setting any limit to 0
                        pauses dispatching cleanly.
                    </p>
                </div>
                {lastUpdatedLabel ? (
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                        Last updated: {lastUpdatedLabel}
                    </span>
                ) : null}
            </div>

            {/* Core rate & capacity limits */}
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                <div className="flex flex-col gap-1">
                    <label
                        htmlFor="global_cps"
                        className="text-xs font-semibold text-slate-700"
                    >
                        Global CPS (calls/sec)
                    </label>
                    <input
                        id="global_cps"
                        type="number"
                        min="0"
                        max="1000"
                        step="1"
                        value={values.global_cps}
                        disabled={saving}
                        onChange={(e) => updateField("global_cps", e.target.value)}
                        className={errors.global_cps ? INPUT_ERR_CLASS : INPUT_CLASS}
                    />
                    {errors.global_cps ? (
                        <span className="text-xs text-red-700">{errors.global_cps}</span>
                    ) : (
                        <span className="text-[11px] text-slate-500">
                            Max calls started/sec across all users.
                        </span>
                    )}
                </div>

                <div className="flex flex-col gap-1">
                    <label
                        htmlFor="personal_cps"
                        className="text-xs font-semibold text-slate-700"
                    >
                        Personal CPS (calls/sec)
                    </label>
                    <input
                        id="personal_cps"
                        type="number"
                        min="0"
                        max="1000"
                        step="1"
                        value={values.personal_cps}
                        disabled={saving}
                        onChange={(e) => updateField("personal_cps", e.target.value)}
                        className={errors.personal_cps ? INPUT_ERR_CLASS : INPUT_CLASS}
                    />
                    {errors.personal_cps ? (
                        <span className="text-xs text-red-700">{errors.personal_cps}</span>
                    ) : (
                        <span className="text-[11px] text-slate-500">
                            Default max calls/sec per user (&le; Global CPS).
                        </span>
                    )}
                </div>

                <div className="flex flex-col gap-1">
                    <label
                        htmlFor="global_concurrency"
                        className="text-xs font-semibold text-slate-700"
                    >
                        Global Concurrency (slots)
                    </label>
                    <input
                        id="global_concurrency"
                        type="number"
                        min="0"
                        max="10000"
                        step="1"
                        value={values.global_concurrency}
                        disabled={saving}
                        onChange={(e) => updateField("global_concurrency", e.target.value)}
                        className={errors.global_concurrency ? INPUT_ERR_CLASS : INPUT_CLASS}
                    />
                    {errors.global_concurrency ? (
                        <span className="text-xs text-red-700">
                            {errors.global_concurrency}
                        </span>
                    ) : (
                        <span className="text-[11px] text-slate-500">
                            Max simultaneous occupying calls.
                        </span>
                    )}
                </div>
            </div>

            {/* Mode & Scheduler switch */}
            <div className="grid grid-cols-1 gap-4 border-t border-slate-100 pt-4 md:grid-cols-2">
                <div className="flex flex-col gap-1">
                    <label
                        htmlFor="provider_mode"
                        className="text-xs font-semibold text-slate-700"
                    >
                        Provider Mode
                    </label>
                    <select
                        id="provider_mode"
                        value={values.provider_mode}
                        disabled={saving}
                        onChange={(e) => updateField("provider_mode", e.target.value)}
                        className={INPUT_CLASS}
                    >
                        <option value="mock">mock — simulated calls</option>
                        <option value="live">live — Ravan AI real calls</option>
                    </select>
                    {isSwitchingToLive ? (
                        <span className="text-xs font-medium text-red-700">
                            Warning: live mode places real outbound calls using Ravan AI
                            credentials. Verify provider limits first.
                        </span>
                    ) : null}
                </div>

                <div className="flex flex-col justify-center gap-1 pt-1">
                    <label className="inline-flex cursor-pointer items-center gap-2.5 text-[13px] font-semibold text-slate-800">
                        <input
                            type="checkbox"
                            checked={values.scheduler_enabled}
                            disabled={saving}
                            onChange={(e) =>
                                updateField("scheduler_enabled", e.target.checked)
                            }
                            className="h-4 w-4 rounded border-slate-300 text-blue-700 focus:ring-blue-500"
                        />
                        Scheduler Enabled (master dispatch switch)
                    </label>
                    <span className="text-[11px] text-slate-500">
                        Uncheck to pause dispatching without losing queued rows.
                    </span>
                </div>
            </div>

            {/* Mock provider & timeouts */}
            <div className="border-t border-slate-100 pt-4">
                <h4 className="mb-3 text-xs font-bold uppercase tracking-wider text-slate-500">
                    Mock Provider & Recovery Timeouts
                </h4>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="mock_min_duration_seconds"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Mock min (s)
                        </label>
                        <input
                            id="mock_min_duration_seconds"
                            type="number"
                            min="1"
                            value={values.mock_min_duration_seconds}
                            disabled={saving}
                            onChange={(e) =>
                                updateField("mock_min_duration_seconds", e.target.value)
                            }
                            className={
                                errors.mock_min_duration_seconds ? INPUT_ERR_CLASS : INPUT_CLASS
                            }
                        />
                        {errors.mock_min_duration_seconds ? (
                            <span className="text-xs text-red-700">
                                {errors.mock_min_duration_seconds}
                            </span>
                        ) : null}
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="mock_max_duration_seconds"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Mock max (s)
                        </label>
                        <input
                            id="mock_max_duration_seconds"
                            type="number"
                            min="1"
                            value={values.mock_max_duration_seconds}
                            disabled={saving}
                            onChange={(e) =>
                                updateField("mock_max_duration_seconds", e.target.value)
                            }
                            className={
                                errors.mock_max_duration_seconds ? INPUT_ERR_CLASS : INPUT_CLASS
                            }
                        />
                        {errors.mock_max_duration_seconds ? (
                            <span className="text-xs text-red-700">
                                {errors.mock_max_duration_seconds}
                            </span>
                        ) : null}
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="mock_failure_rate_percent"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Mock failure (%)
                        </label>
                        <input
                            id="mock_failure_rate_percent"
                            type="number"
                            min="0"
                            max="100"
                            value={values.mock_failure_rate_percent}
                            disabled={saving}
                            onChange={(e) =>
                                updateField("mock_failure_rate_percent", e.target.value)
                            }
                            className={
                                errors.mock_failure_rate_percent ? INPUT_ERR_CLASS : INPUT_CLASS
                            }
                        />
                        {errors.mock_failure_rate_percent ? (
                            <span className="text-xs text-red-700">
                                {errors.mock_failure_rate_percent}
                            </span>
                        ) : null}
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="stale_call_timeout_seconds"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Stale timeout (s)
                        </label>
                        <input
                            id="stale_call_timeout_seconds"
                            type="number"
                            min="10"
                            value={values.stale_call_timeout_seconds}
                            disabled={saving}
                            onChange={(e) =>
                                updateField("stale_call_timeout_seconds", e.target.value)
                            }
                            className={
                                errors.stale_call_timeout_seconds ? INPUT_ERR_CLASS : INPUT_CLASS
                            }
                        />
                        {errors.stale_call_timeout_seconds ? (
                            <span className="text-xs text-red-700">
                                {errors.stale_call_timeout_seconds}
                            </span>
                        ) : null}
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="dispatch_claim_timeout_seconds"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Claim timeout (s)
                        </label>
                        <input
                            id="dispatch_claim_timeout_seconds"
                            type="number"
                            min="5"
                            value={values.dispatch_claim_timeout_seconds}
                            disabled={saving}
                            onChange={(e) =>
                                updateField("dispatch_claim_timeout_seconds", e.target.value)
                            }
                            className={
                                errors.dispatch_claim_timeout_seconds
                                    ? INPUT_ERR_CLASS
                                    : INPUT_CLASS
                            }
                        />
                        {errors.dispatch_claim_timeout_seconds ? (
                            <span className="text-xs text-red-700">
                                {errors.dispatch_claim_timeout_seconds}
                            </span>
                        ) : null}
                    </div>
                </div>
            </div>

            {saveError ? (
                <div
                    role="alert"
                    className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                >
                    {saveError}
                </div>
            ) : null}

            {saveSuccess ? (
                <div
                    role="status"
                    className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
                >
                    {saveSuccess}
                </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 pt-3">
                <button
                    type="button"
                    onClick={handleReset}
                    disabled={!dirty || saving}
                    className="cursor-pointer rounded-md border border-slate-300 bg-white px-3.5 py-2 text-[13px] font-semibold text-slate-700 transition-colors hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                    Reset
                </button>
                <button
                    type="submit"
                    disabled={saving}
                    className="cursor-pointer rounded-md bg-blue-700 px-4 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-55"
                >
                    {saving ? "Saving…" : "Save limits"}
                </button>
            </div>
        </form>
    );
}