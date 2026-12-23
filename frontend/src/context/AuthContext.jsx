import {
    createContext,
    useCallback,
    useContext,
    useEffect,
    useMemo,
    useState,
} from "react";
import {
    clearToken,
    getToken,
    setToken,
    setUnauthorizedHandler,
} from "../api/client";
import { getMe, loginUser, registerUser } from "../api/auth";

const DEV_BYPASS_AUTH = import.meta.env.VITE_BYPASS_AUTH === "true";

const DEV_USER = {
    id: 1,
    email: "preview@local.dev",
    full_name: "Dev Preview",
    role: "admin", // Change to "user" to preview the non-admin view
    personal_cps_override: null,
    effective_personal_cps: 2,
    is_active: true,
};

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
    const [token, setTokenState] = useState(() =>
        DEV_BYPASS_AUTH ? null : getToken()
    );
    const [user, setUser] = useState(() => (DEV_BYPASS_AUTH ? DEV_USER : null));
    const [loading, setLoading] = useState(() =>
        DEV_BYPASS_AUTH ? false : Boolean(getToken())
    );
    const [authMessage, setAuthMessage] = useState(null);

    const logout = useCallback((message = null) => {
        clearToken();
        setTokenState(null);
        setUser(null);
        setLoading(false);
        setAuthMessage(message);
    }, []);

    const clearAuthMessage = useCallback(() => {
        setAuthMessage(null);
    }, []);

    useEffect(() => {
        if (DEV_BYPASS_AUTH) return undefined;
        setUnauthorizedHandler((message) => {
            logout(message);
        });
        return () => setUnauthorizedHandler(null);
    }, [logout]);

    const refreshUser = useCallback(async () => {
        if (DEV_BYPASS_AUTH) return DEV_USER;
        const profile = await getMe();
        setUser(profile);
        return profile;
    }, []);

    useEffect(() => {
        if (DEV_BYPASS_AUTH) {
            setLoading(false);
            return undefined;
        }

        const existingToken = getToken();
        if (!existingToken) {
            setLoading(false);
            return undefined;
        }

        let cancelled = false;
        setLoading(true);

        getMe()
            .then((profile) => {
                if (!cancelled) {
                    setUser(profile);
                    setTokenState(existingToken);
                }
            })
            .catch((err) => {
                if (cancelled) return;
                if (err?.status === 401) {
                    logout("Your session expired. Please sign in again.");
                } else {
                    setAuthMessage(
                        err?.message || "Unable to verify your session right now."
                    );
                }
            })
            .finally(() => {
                if (!cancelled) setLoading(false);
            });

        return () => {
            cancelled = true;
        };
    }, [logout]);

    const login = useCallback(async ({ email, password }) => {
        const data = await loginUser({ email, password });
        const accessToken = data?.access_token || data?.token;

        if (!accessToken) {
            throw new Error("Login response did not include an access token.");
        }

        setToken(accessToken);
        setTokenState(accessToken);
        setAuthMessage(null);

        try {
            const profile = await getMe();
            setUser(profile);
            return profile;
        } catch (err) {
            clearToken();
            setTokenState(null);
            setUser(null);
            throw err;
        }
    }, []);

    const register = useCallback(async ({ email, password, full_name }) => {
        return registerUser({ email, password, full_name });
    }, []);

    const isAdmin = user?.role === "admin";

    const value = useMemo(
        () => ({
            token,
            user,
            isAdmin,
            loading,
            authMessage,
            clearAuthMessage,
            login,
            register,
            logout,
            refreshUser,
        }),
        [
            token,
            user,
            isAdmin,
            loading,
            authMessage,
            clearAuthMessage,
            login,
            register,
            logout,
            refreshUser,
        ]
    );

    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
    const ctx = useContext(AuthContext);
    if (!ctx) {
        throw new Error("useAuth must be used inside <AuthProvider>.");
    }
    return ctx;
}