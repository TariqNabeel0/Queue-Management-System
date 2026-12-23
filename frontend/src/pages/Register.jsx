import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const INPUT_CLASS =
    "w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-[13px] text-slate-900 placeholder:text-slate-400 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-200 disabled:bg-slate-100 disabled:text-slate-500";
const INPUT_ERR_CLASS =
    "w-full rounded-md border border-red-400 bg-white px-3 py-2 text-[13px] text-slate-900 placeholder:text-slate-400 focus:border-red-600 focus:outline-none focus:ring-2 focus:ring-red-200 disabled:bg-slate-100";

function validateForm({ fullName, email, password, confirmPassword }) {
    const errors = {};
    if (!fullName.trim()) {
        errors.fullName = "Enter your full name.";
    }
    if (!email.trim() || !EMAIL_PATTERN.test(email.trim())) {
        errors.email = "Enter a valid email address.";
    }
    if (!password || password.length < 8) {
        errors.password = "Password must be at least 8 characters.";
    }
    if (confirmPassword !== password) {
        errors.confirmPassword = "Passwords do not match.";
    }
    return errors;
}

export default function Register() {
    const { register } = useAuth();
    const navigate = useNavigate();

    const [fullName, setFullName] = useState("");
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [confirmPassword, setConfirmPassword] = useState("");
    const [fieldErrors, setFieldErrors] = useState({});
    const [submitError, setSubmitError] = useState(null);
    const [submitting, setSubmitting] = useState(false);

    const clearFieldError = (key) => {
        if (fieldErrors[key]) {
            setFieldErrors((prev) => {
                const next = { ...prev };
                delete next[key];
                return next;
            });
        }
        if (submitError) setSubmitError(null);
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        setSubmitError(null);

        const errors = validateForm({ fullName, email, password, confirmPassword });
        if (Object.keys(errors).length > 0) {
            setFieldErrors(errors);
            return;
        }

        setSubmitting(true);
        try {
            const normalizedEmail = email.trim().toLowerCase();
            await register({
                full_name: fullName.trim(),
                email: normalizedEmail,
                password,
            });
            navigate("/login", {
                replace: true,
                state: { registeredEmail: normalizedEmail },
            });
        } catch (err) {
            setSubmitError(
                err?.message || "Could not create your account. Please try again."
            );
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
            <div className="w-full max-w-[420px] rounded-lg border border-slate-200 bg-white p-7 shadow-sm">
                <div className="mb-5 flex items-center gap-2 text-[15px] font-bold tracking-tight text-slate-900">
                    <span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-blue-700" />
                    <span>CallQueue</span>
                </div>

                <h1 className="text-xl font-bold tracking-tight text-slate-900">
                    Create account
                </h1>
                <p className="mt-1 mb-5 text-[13px] text-slate-600">
                    Register to submit single calls and CSV batches to the shared queue.
                </p>

                {submitError ? (
                    <div
                        role="alert"
                        className="mb-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {submitError}
                    </div>
                ) : null}

                <form onSubmit={handleSubmit} className="flex flex-col gap-3.5" noValidate>
                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="register-name"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Full name
                        </label>
                        <input
                            id="register-name"
                            type="text"
                            autoComplete="name"
                            value={fullName}
                            disabled={submitting}
                            onChange={(e) => {
                                setFullName(e.target.value);
                                clearFieldError("fullName");
                            }}
                            placeholder="Aarav Mehta"
                            className={fieldErrors.fullName ? INPUT_ERR_CLASS : INPUT_CLASS}
                        />
                        {fieldErrors.fullName ? (
                            <span className="text-xs text-red-700">{fieldErrors.fullName}</span>
                        ) : null}
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="register-email"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Email
                        </label>
                        <input
                            id="register-email"
                            type="email"
                            autoComplete="email"
                            value={email}
                            disabled={submitting}
                            onChange={(e) => {
                                setEmail(e.target.value);
                                clearFieldError("email");
                            }}
                            placeholder="you@example.com"
                            className={fieldErrors.email ? INPUT_ERR_CLASS : INPUT_CLASS}
                        />
                        {fieldErrors.email ? (
                            <span className="text-xs text-red-700">{fieldErrors.email}</span>
                        ) : null}
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="register-password"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Password
                        </label>
                        <input
                            id="register-password"
                            type="password"
                            autoComplete="new-password"
                            value={password}
                            disabled={submitting}
                            onChange={(e) => {
                                setPassword(e.target.value);
                                clearFieldError("password");
                            }}
                            placeholder="At least 8 characters"
                            className={fieldErrors.password ? INPUT_ERR_CLASS : INPUT_CLASS}
                        />
                        {fieldErrors.password ? (
                            <span className="text-xs text-red-700">{fieldErrors.password}</span>
                        ) : null}
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="register-confirm"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Confirm password
                        </label>
                        <input
                            id="register-confirm"
                            type="password"
                            autoComplete="new-password"
                            value={confirmPassword}
                            disabled={submitting}
                            onChange={(e) => {
                                setConfirmPassword(e.target.value);
                                clearFieldError("confirmPassword");
                            }}
                            placeholder="Re-enter your password"
                            className={
                                fieldErrors.confirmPassword ? INPUT_ERR_CLASS : INPUT_CLASS
                            }
                        />
                        {fieldErrors.confirmPassword ? (
                            <span className="text-xs text-red-700">
                                {fieldErrors.confirmPassword}
                            </span>
                        ) : null}
                    </div>

                    <button
                        type="submit"
                        disabled={submitting}
                        className="mt-1 inline-flex w-full cursor-pointer items-center justify-center rounded-md bg-blue-700 px-4 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-55"
                    >
                        {submitting ? "Creating account…" : "Create account"}
                    </button>
                </form>

                <p className="mt-5 text-center text-[13px] text-slate-600">
                    Already have an account?{" "}
                    <Link to="/login" className="font-semibold text-blue-700 hover:underline">
                        Sign in
                    </Link>
                </p>
            </div>
        </div>
    );
}