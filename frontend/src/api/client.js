const TOKEN_STORAGE_KEY = "callqueue_access_token";
const API_BASE_URL = (
    import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/+$/, "");

let unauthorizedHandler = null;

export class ApiError extends Error {
    constructor(message, { status = 0, code = null, data = null } = {}) {
        super(message);
        this.name = "ApiError";
        this.status = status;
        this.code = code;
        this.data = data;
    }
}

export function getToken() {
    try {
        return localStorage.getItem(TOKEN_STORAGE_KEY);
    } catch {
        return null;
    }
}

export function setToken(token) {
    try {
        if (token) {
            localStorage.setItem(TOKEN_STORAGE_KEY, token);
        } else {
            localStorage.removeItem(TOKEN_STORAGE_KEY);
        }
    } catch {
        // Ignore storage errors in restricted browsing contexts.
    }
}

export function clearToken() {
    setToken(null);
}

export function setUnauthorizedHandler(handler) {
    unauthorizedHandler = handler;
}

export function buildQueryString(params = {}) {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
        if (value === undefined || value === null || value === "") return;
        search.append(key, String(value));
    });
    const query = search.toString();
    return query ? `?${query}` : "";
}

function buildUrl(path) {
    if (/^https?:\/\//i.test(path)) return path;
    const normalizedPath = path.startsWith("/") ? path : `/${path}`;
    return `${API_BASE_URL}${normalizedPath}`;
}

function parseTextBody(text, contentType = "") {
    if (!text) return null;
    const trimmed = text.trim();
    const looksJson =
        contentType.toLowerCase().includes("application/json") ||
        trimmed.startsWith("{") ||
        trimmed.startsWith("[");

    if (looksJson) {
        try {
            return JSON.parse(trimmed);
        } catch {
            return text;
        }
    }
    return text;
}

function extractErrorDetails(data, fallbackMessage) {
    if (!data) return { code: null, message: fallbackMessage };
    if (typeof data === "string") return { code: null, message: data };

    if (data.error && typeof data.error === "object") {
        return {
            code: data.error.code ?? null,
            message: data.error.message || fallbackMessage,
        };
    }

    if (Array.isArray(data.detail)) {
        const messages = data.detail
            .map((item) => {
                if (typeof item === "string") return item;
                const field = Array.isArray(item?.loc)
                    ? item.loc.slice(1).join(".")
                    : "";
                return field ? `${field}: ${item.msg}` : item?.msg;
            })
            .filter(Boolean);
        return {
            code: "validation_error",
            message: messages.length ? messages.join(" • ") : fallbackMessage,
        };
    }

    if (data.detail && typeof data.detail === "object") {
        return {
            code: data.detail.code ?? null,
            message: data.detail.message || fallbackMessage,
        };
    }

    if (typeof data.detail === "string") {
        return { code: data.code ?? null, message: data.detail };
    }

    if (typeof data.message === "string") {
        return { code: data.code ?? null, message: data.message };
    }

    return { code: data.code ?? null, message: fallbackMessage };
}

function notifyUnauthorized() {
    if (getToken()) {
        clearToken();
        unauthorizedHandler?.("Your session expired. Please sign in again.");
    }
}

export async function apiRequest(
    path,
    {
        method = "GET",
        body = undefined,
        headers = {},
        skipUnauthorized = false,
        signal,
    } = {}
) {
    const finalHeaders = new Headers(headers);
    const token = getToken();

    if (token && !finalHeaders.has("Authorization")) {
        finalHeaders.set("Authorization", `Bearer ${token}`);
    }

    let payload = body;
    if (body !== undefined && !(body instanceof FormData)) {
        if (!finalHeaders.has("Content-Type")) {
            finalHeaders.set("Content-Type", "application/json");
        }
        payload = typeof body === "string" ? body : JSON.stringify(body);
    }

    let response;
    try {
        response = await fetch(buildUrl(path), {
            method,
            headers: finalHeaders,
            body: payload,
            signal,
        });
    } catch (err) {
        if (err?.name === "AbortError") throw err;
        throw new ApiError("Unable to reach the server. Check your connection.", {
            status: 0,
            code: "network_error",
        });
    }

    if (response.status === 204) {
        return null;
    }

    const rawText = await response.text();
    const data = parseTextBody(rawText, response.headers.get("content-type") || "");

    if (!response.ok) {
        const fallback = `Request failed (${response.status})`;
        const { code, message } = extractErrorDetails(data, fallback);

        if (response.status === 401 && !skipUnauthorized) {
            notifyUnauthorized();
        }

        throw new ApiError(message, {
            status: response.status,
            code,
            data,
        });
    }

    return data;
}

export function uploadRequest(
    path,
    formData,
    { onProgress, skipUnauthorized = false } = {}
) {
    return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", buildUrl(path));

        const token = getToken();
        if (token) {
            xhr.setRequestHeader("Authorization", `Bearer ${token}`);
        }

        if (typeof onProgress === "function") {
            xhr.upload.onprogress = (event) => {
                if (event.lengthComputable && event.total > 0) {
                    onProgress(Math.round((event.loaded / event.total) * 100));
                }
            };
        }

        xhr.onload = () => {
            const contentType = xhr.getResponseHeader("content-type") || "";
            const data = parseTextBody(xhr.responseText, contentType);

            if (xhr.status >= 200 && xhr.status < 300) {
                if (typeof onProgress === "function") onProgress(100);
                resolve(data);
                return;
            }

            const fallback = `Upload failed (${xhr.status})`;
            const { code, message } = extractErrorDetails(data, fallback);

            if (xhr.status === 401 && !skipUnauthorized) {
                notifyUnauthorized();
            }

            reject(
                new ApiError(message, {
                    status: xhr.status,
                    code,
                    data,
                })
            );
        };

        xhr.onerror = () => {
            reject(
                new ApiError("Network error while uploading file.", {
                    status: 0,
                    code: "network_error",
                })
            );
        };

        xhr.onabort = () => {
            reject(
                new ApiError("Upload canceled.", {
                    status: 0,
                    code: "upload_aborted",
                })
            );
        };

        xhr.send(formData);
    });
}