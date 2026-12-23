import { useState } from "react";
import { createCall } from "../api/calls";

function validatePhoneInput(raw) {
    const trimmed = raw.trim();
    if (!trimmed) {
        return "Enter a phone number.";
    }
    if (!/^[+\d\s().-]+$/.test(trimmed)) {
        return "Use digits and optional +, spaces, dashes, or parentheses only.";
    }
    const digits = trimmed.replace(/\D/g, "");
    if (digits.length < 7) {
        return "Phone number looks too short (minimum 7 digits).";
    }
    if (digits.length > 15) {
        return "Phone number looks too long (maximum 15 digits).";
    }
    return null;
}

export default function SingleCallForm({ onSuccess }) {
    const [phoneNumber, setPhoneNumber] = useState("");
    const [fieldError, setFieldError] = useState(null);
    const [submitError, setSubmitError] = useState(null);
    const [successInfo, setSuccessInfo] = useState(null);
    const [submitting, setSubmitting] = useState(false);

    const handleChange = (e) => {
        const value = e.target.value;
        setPhoneNumber(value);
        if (fieldError) setFieldError(null);
        if (submitError) setSubmitError(null);
        if (successInfo) setSuccessInfo(null);
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        setSuccessInfo(null);
        setSubmitError(null);

        const validationError = validatePhoneInput(phoneNumber);
        if (validationError) {
            setFieldError(validationError);
            return;
        }

        setSubmitting(true);
        try {
            const result = await createCall(phoneNumber.trim());
            setSuccessInfo({
                id: result?.id ?? result?.call?.id ?? null,
                phone:
                    result?.phone_number ?? result?.call?.phone_number ?? phoneNumber.trim(),
                status: result?.status ?? result?.call?.status ?? "queued",
            });
            setPhoneNumber("");
            setFieldError(null);
            if (typeof onSuccess === "function") {
                onSuccess(result);
            }
        } catch (err) {
            setSubmitError(err?.message || "Could not queue call request.");
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">Single Call</h3>
                <span className="text-xs text-slate-500">Always queues immediately</span>
            </div>

            <form onSubmit={handleSubmit} className="flex flex-col gap-3" noValidate>
                <div className="flex flex-col gap-1">
                    <label
                        htmlFor="single-phone-input"
                        className="text-xs font-semibold text-slate-600"
                    >
                        Phone number
                    </label>
                    <div className="flex flex-col gap-2 sm:flex-row">
                        <input
                            id="single-phone-input"
                            type="tel"
                            inputMode="tel"
                            value={phoneNumber}
                            onChange={handleChange}
                            placeholder="+1 415 555 0199"
                            disabled={submitting}
                            aria-invalid={Boolean(fieldError)}
                            className={`w-full rounded-md border bg-white px-2.5 py-2 font-mono text-[13px] text-slate-900 placeholder:font-sans placeholder:text-slate-400 focus:outline-none focus:ring-2 disabled:bg-slate-100 disabled:text-slate-500 ${fieldError
                                    ? "border-red-400 focus:border-red-600 focus:ring-red-200"
                                    : "border-slate-300 focus:border-blue-700 focus:ring-blue-200"
                                }`}
                        />
                        <button
                            type="submit"
                            disabled={submitting}
                            className="inline-flex shrink-0 cursor-pointer items-center justify-center rounded-md bg-blue-700 px-4 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-55"
                        >
                            {submitting ? "Queueing…" : "Queue call"}
                        </button>
                    </div>
                    {fieldError ? (
                        <p className="text-xs text-red-700" role="alert">
                            {fieldError}
                        </p>
                    ) : (
                        <p className="text-xs text-slate-500">
                            Spaces, dashes, and brackets are accepted and normalized by the
                            backend.
                        </p>
                    )}
                </div>

                {submitError ? (
                    <div
                        role="alert"
                        className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {submitError}
                    </div>
                ) : null}

                {successInfo ? (
                    <div
                        role="status"
                        className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
                    >
                        Queued{" "}
                        <span className="font-mono font-semibold">{successInfo.phone}</span>
                        {successInfo.id ? (
                            <span className="font-mono"> (ID #{successInfo.id})</span>
                        ) : null}{" "}
                        with status{" "}
                        <span className="font-semibold">{successInfo.status}</span>.
                    </div>
                ) : null}
            </form>
        </div>
    );
}