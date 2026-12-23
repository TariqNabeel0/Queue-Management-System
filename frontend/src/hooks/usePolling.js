import { useCallback, useEffect, useRef, useState } from "react";

export function usePolling(
    fetcher,
    intervalMs = 2000,
    { enabled = true, immediate = true, pauseWhenHidden = true } = {}
) {
    const [data, setData] = useState(null);
    const [error, setError] = useState(null);
    const [loading, setLoading] = useState(Boolean(enabled && immediate));
    const [lastUpdated, setLastUpdated] = useState(null);

    const fetcherRef = useRef(fetcher);
    const mountedRef = useRef(true);
    const inFlightRef = useRef(false);
    const seqRef = useRef(0);
    const hasLoadedRef = useRef(false);

    useEffect(() => {
        fetcherRef.current = fetcher;
    }, [fetcher]);

    useEffect(() => {
        mountedRef.current = true;
        return () => {
            mountedRef.current = false;
        };
    }, []);

    const execute = useCallback(async ({ force = false } = {}) => {
        if (!force && inFlightRef.current) return undefined;

        inFlightRef.current = true;
        const seq = ++seqRef.current;

        if (!hasLoadedRef.current && mountedRef.current) {
            setLoading(true);
        }

        try {
            const result = await fetcherRef.current();
            if (mountedRef.current && seq === seqRef.current) {
                setData(result);
                setError(null);
                setLastUpdated(new Date());
                hasLoadedRef.current = true;
            }
            return result;
        } catch (err) {
            if (err?.name === "AbortError") return undefined;
            if (mountedRef.current && seq === seqRef.current) {
                setError(err?.message || "Failed to fetch updates.");
                hasLoadedRef.current = true;
            }
            return undefined;
        } finally {
            if (seq === seqRef.current) {
                inFlightRef.current = false;
            }
            if (mountedRef.current && seq === seqRef.current) {
                setLoading(false);
            }
        }
    }, []);

    const refetch = useCallback(() => execute({ force: true }), [execute]);

    useEffect(() => {
        if (!enabled) {
            setLoading(false);
            return undefined;
        }

        let timerId = null;

        const clearTimer = () => {
            if (timerId !== null) {
                window.clearInterval(timerId);
                timerId = null;
            }
        };

        const startTimer = () => {
            clearTimer();
            if (!intervalMs || intervalMs <= 0) return;
            timerId = window.setInterval(() => {
                if (pauseWhenHidden && document.hidden) return;
                execute();
            }, intervalMs);
        };

        if (immediate && (!pauseWhenHidden || !document.hidden)) {
            execute();
        }
        startTimer();

        const handleVisibilityChange = () => {
            if (!pauseWhenHidden) return;
            if (document.hidden) {
                clearTimer();
            } else {
                execute();
                startTimer();
            }
        };

        document.addEventListener("visibilitychange", handleVisibilityChange);

        return () => {
            clearTimer();
            document.removeEventListener("visibilitychange", handleVisibilityChange);
        };
    }, [enabled, intervalMs, immediate, pauseWhenHidden, execute]);

    return { data, error, loading, lastUpdated, refetch };
}