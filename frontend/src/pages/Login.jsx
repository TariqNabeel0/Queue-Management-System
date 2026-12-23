import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

const INPUT_CLASS =
    "w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-[13px] text-slate-900 placeholder:text-slate-400 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-200 disabled:bg-slate-100 disabled:text-slate-500";

export default function Login() {
    const { login, authMessage, clearAuthMessage } = useAuth();
    const navigate = useNavigate();
    const location = useLocation();

    const registeredEmail = location.state?.registeredEmail || "";
    const fromPath = location.state?.from?.pathname;
    const safeRedirect =
        typeof fromPath === "string" && fromPath.startsWith("/") ? fromPath : "/";

    const [email, setEmail] = useState(registeredEmail);
    const [password, setPassword] = useState("");
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState(null);

    useEffect(() => {
        return () => {
            clearAuthMessage?.();
        };
    }, [clearAuthMessage]);

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError(null);
        clearAuthMessage?.();

        const trimmedEmail = email.trim();
        if (!trimmedEmail) {
            setError("Enter your email address.");
            return;
        }
        if (!password) {
            setError("Enter your password.");
            return;
        }

        setSubmitting(true);
        try {
            await login({ email: trimmedEmail, password });
            navigate(safeRedirect, { replace: true });
        } catch (err) {
            setError(
                err?.status === 401
                    ? "Invalid email or password."
                    : err?.message || "Unable to sign in right now."
            );
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
            <div className="w-full max-w-[400px] rounded-lg border border-slate-200 bg-white p-7 shadow-sm">
                <div className="mb-5 flex items-center gap-2 text-[15px] font-bold tracking-tight text-slate-900">
                    <span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-blue-700" />
                    <span>CallQueue</span>
                </div>

                <h1 className="text-xl font-bold tracking-tight text-slate-900">
                    Sign in
                </h1>
                <p className="mt-1 mb-5 text-[13px] text-slate-600">
                    Access the outbound call queue dashboard.
                </p>

                {registeredEmail ? (
                    <div
                        role="status"
                        className="mb-4 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
                    >
                        Account created for{" "}
                        <span className="font-semibold">{registeredEmail}</span>. Sign in to
                        continue.
                    </div>
                ) : null}

                {authMessage ? (
                    <div
                        role="alert"
                        className="mb-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
                    >
                        {authMessage}
                    </div>
                ) : null}

                {error ? (
                    <div
                        role="alert"
                        className="mb-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {error}
                    </div>
                ) : null}

                <form onSubmit={handleSubmit} className="flex flex-col gap-3.5" noValidate>
                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="login-email"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Email
                        </label>
                        <input
                            id="login-email"
                            type="email"
                            autoComplete="email"
                            required
                            value={email}
                            disabled={submitting}
                            onChange={(e) => {
                                setEmail(e.target.value);
                                if (error) setError(null);
                            }}
                            placeholder="you@example.com"
                            className={INPUT_CLASS}
                        />
                    </div>

                    <div className="flex flex-col gap-1">
                        <label
                            htmlFor="login-password"
                            className="text-xs font-semibold text-slate-700"
                        >
                            Password
                        </label>
                        <input
                            id="login-password"
                            type="password"
                            autoComplete="current-password"
                            required
                            value={password}
                            disabled={submitting}
                            onChange={(e) => {
                                setPassword(e.target.value);
                                if (error) setError(null);
                            }}
                            placeholder="Enter your password"
                            className={INPUT_CLASS}
                        />
                    </div>

                    <button
                        type="submit"
                        disabled={submitting}
                        className="mt-1 inline-flex w-full cursor-pointer items-center justify-center rounded-md bg-blue-700 px-4 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-55"
                    >
                        {submitting ? "Signing in…" : "Sign in"}
                    </button>
                </form>

                <p className="mt-5 text-center text-[13px] text-slate-600">
                    Need an account?{" "}
                    <Link to="/register" className="font-semibold text-blue-700 hover:underline">
                        Create one
                    </Link>
                </p>
            </div>
        </div>
    );
}