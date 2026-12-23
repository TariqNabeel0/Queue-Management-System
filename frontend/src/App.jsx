import { useCallback } from "react";
import {
    Navigate,
    NavLink,
    Outlet,
    Route,
    Routes,
    useLocation,
} from "react-router-dom";
import { useAuth } from "./context/AuthContext";
import { usePolling } from "./hooks/usePolling";
import { getHealth, getLiveStats } from "./api/stats";
import Login from "./pages/Login";
import Register from "./pages/Register";
import Dashboard from "./pages/Dashboard";
import CallHistory from "./pages/CallHistory";
import AdminSettings from "./pages/AdminSettings";

const PILL_BASE =
    "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold tabular-nums whitespace-nowrap";

const PILL_TONES = {
    neutral: "border-slate-200 bg-slate-100 text-slate-600",
    ok: "border-emerald-200 bg-emerald-50 text-emerald-700",
    warn: "border-amber-200 bg-amber-50 text-amber-700",
    danger: "border-red-200 bg-red-50 text-red-700",
    info: "border-sky-200 bg-sky-50 text-sky-700",
};

function navLinkClass({ isActive }) {
    return `rounded-md px-2.5 py-1.5 text-[13px] font-medium whitespace-nowrap transition-colors ${isActive
            ? "bg-blue-50 text-blue-700"
            : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
        }`;
}

function FullScreenLoader() {
    return (
        <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
            <div className="flex flex-col items-center justify-center gap-2 text-center text-slate-600">
                <div
                    className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-blue-700"
                    aria-label="Loading"
                />
                <span>Loading session...</span>
            </div>
        </div>
    );
}

function ProtectedRoute({ children }) {
    const { user, loading } = useAuth();
    const location = useLocation();

    if (loading) return <FullScreenLoader />;
    if (!user) {
        return <Navigate to="/login" state={{ from: location }} replace />;
    }
    return children;
}

function PublicOnlyRoute({ children }) {
    const { user, loading } = useAuth();

    if (loading) return <FullScreenLoader />;
    if (user) {
        return <Navigate to="/" replace />;
    }
    return children;
}

function AdminRoute({ children }) {
    const { isAdmin } = useAuth();
    if (!isAdmin) {
        return <Navigate to="/" replace />;
    }
    return children;
}

function AppLayout() {
    const { user, isAdmin, logout } = useAuth();

    const fetchShellSnapshot = useCallback(async () => {
        const [liveRes, healthRes] = await Promise.allSettled([
            getLiveStats(),
            getHealth(),
        ]);

        if (liveRes.status === "rejected" && healthRes.status === "rejected") {
            throw liveRes.reason;
        }

        return {
            liveStats: liveRes.status === "fulfilled" ? liveRes.value : null,
            health: healthRes.status === "fulfilled" ? healthRes.value : null,
            liveError: liveRes.status === "rejected" ? liveRes.reason.message : null,
        };
    }, []);

    const {
        data: snapshot,
        error: shellError,
        loading: liveLoading,
        lastUpdated,
        refetch: refreshLive,
    } = usePolling(fetchShellSnapshot, 2000, { enabled: Boolean(user) });

    const liveStats = snapshot?.liveStats ?? null;
    const health = snapshot?.health ?? null;

    const providerMode = (liveStats?.provider_mode || "mock").toLowerCase();
    const isLiveMode = providerMode === "live";

    const schedulerEnabled =
        liveStats?.scheduler_enabled !== undefined
            ? Boolean(liveStats.scheduler_enabled)
            : health?.scheduler_running ?? null;

    const heartbeatAge =
        liveStats?.heartbeat_age_seconds ??
        health?.scheduler_heartbeat_age_seconds ??
        null;

    const circuitBreakerOpen = Boolean(liveStats?.circuit_breaker_open);
    const pausedReason = liveStats?.scheduler_paused_reason || null;

    const schedulerHealthy =
        schedulerEnabled === true &&
        !circuitBreakerOpen &&
        (heartbeatAge === null || heartbeatAge < 10);

    let schedulerLabel = "Scheduler: Unknown";
    let schedulerTone = PILL_TONES.neutral;
    if (circuitBreakerOpen) {
        schedulerLabel = "Scheduler: Paused (Auth)";
        schedulerTone = PILL_TONES.danger;
    } else if (schedulerEnabled === false) {
        schedulerLabel = "Scheduler: Stopped";
        schedulerTone = PILL_TONES.warn;
    } else if (schedulerHealthy) {
        schedulerLabel =
            heartbeatAge !== null
                ? `Scheduler: Running (${Number(heartbeatAge).toFixed(1)}s)`
                : "Scheduler: Running";
        schedulerTone = PILL_TONES.ok;
    } else if (heartbeatAge !== null && heartbeatAge >= 10) {
        schedulerLabel = `Scheduler: Stale (${Number(heartbeatAge).toFixed(0)}s)`;
        schedulerTone = PILL_TONES.danger;
    }

    return (
        <div className="flex min-h-screen flex-col">
            <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
                <div className="mx-auto flex min-h-14 max-w-[1320px] flex-wrap items-center justify-between gap-4 px-3.5 py-2 md:px-5 md:py-0">
                    <div className="flex items-center gap-5">
                        <NavLink
                            to="/"
                            className="inline-flex items-center gap-2 text-[15px] font-bold tracking-tight text-slate-900 no-underline"
                        >
                            <span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-blue-700" />
                            <span>CallQueue</span>
                        </NavLink>

                        <nav className="flex items-center gap-1" aria-label="Main navigation">
                            <NavLink to="/" end className={navLinkClass}>
                                Dashboard
                            </NavLink>
                            <NavLink to="/history" className={navLinkClass}>
                                Call History
                            </NavLink>
                            {isAdmin && (
                                <NavLink to="/admin" className={navLinkClass}>
                                    Admin
                                </NavLink>
                            )}
                        </nav>
                    </div>

                    <div className="flex flex-wrap items-center gap-2.5">
                        <span
                            className={`${PILL_BASE} ${isLiveMode ? PILL_TONES.danger : PILL_TONES.info
                                }`}
                            title={
                                isLiveMode
                                    ? "Live mode: real phone calls will be placed"
                                    : "Mock mode: simulated calls only"
                            }
                        >
                            <span className="h-[7px] w-[7px] rounded-full bg-current" />
                            {isLiveMode ? "LIVE MODE" : "MOCK MODE"}
                        </span>

                        <span className={`${PILL_BASE} ${schedulerTone}`}>
                            <span className="h-[7px] w-[7px] rounded-full bg-current" />
                            {schedulerLabel}
                        </span>

                        <div className="flex items-center gap-2 text-[13px] text-slate-600 md:border-l md:border-slate-200 md:pl-3">
                            <span className="max-w-[180px] truncate">
                                {user?.full_name || user?.email}
                            </span>
                            <span
                                className={`rounded border px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${isAdmin
                                        ? "border-blue-200 bg-blue-50 text-blue-700"
                                        : "border-slate-200 bg-slate-100 text-slate-600"
                                    }`}
                            >
                                {user?.role || "user"}
                            </span>
                            <button
                                type="button"
                                onClick={() => logout()}
                                className="cursor-pointer rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-900 transition-colors hover:bg-slate-100"
                            >
                                Sign out
                            </button>
                        </div>
                    </div>
                </div>
            </header>

            {(circuitBreakerOpen || schedulerEnabled === false) && (
                <div className="mx-auto w-full max-w-[1320px] px-3.5 pt-3.5 md:px-5">
                    {circuitBreakerOpen ? (
                        <div
                            role="alert"
                            className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2.5 text-[13px] text-red-700"
                        >
                            <strong>Scheduler paused by circuit breaker.</strong>{" "}
                            {pausedReason ||
                                "Repeated provider authentication failures (401/403) detected. Check backend credentials before resuming."}
                        </div>
                    ) : (
                        <div
                            role="status"
                            className="rounded-md border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-[13px] text-amber-800"
                        >
                            <strong>Scheduler is currently paused.</strong> New submissions
                            are still accepted and stored in the queue, and will dispatch once
                            the scheduler is re-enabled.
                        </div>
                    )}
                </div>
            )}

            <main className="mx-auto w-full max-w-[1320px] flex-1 p-3.5 md:p-5">
                <Outlet
                    context={{
                        liveStats,
                        health,
                        liveError: shellError || snapshot?.liveError || null,
                        liveLoading,
                        lastUpdated,
                        refreshLive,
                    }}
                />
            </main>
        </div>
    );
}

export default function App() {
    return (
        <Routes>
            <Route
                path="/login"
                element={
                    <PublicOnlyRoute>
                        <Login />
                    </PublicOnlyRoute>
                }
            />
            <Route
                path="/register"
                element={
                    <PublicOnlyRoute>
                        <Register />
                    </PublicOnlyRoute>
                }
            />

            <Route
                path="/"
                element={
                    <ProtectedRoute>
                        <AppLayout />
                    </ProtectedRoute>
                }
            >
                <Route index element={<Dashboard />} />
                <Route path="history" element={<CallHistory />} />
                <Route
                    path="admin"
                    element={
                        <AdminRoute>
                            <AdminSettings />
                        </AdminRoute>
                    }
                />
            </Route>

            <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
    );
}