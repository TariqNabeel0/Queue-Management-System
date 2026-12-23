import { apiRequest } from "./client";

export function registerUser({ email, password, full_name }) {
    return apiRequest("/api/auth/register", {
        method: "POST",
        body: { email, password, full_name },
        skipUnauthorized: true,
    });
}

export function loginUser({ email, password }) {
    return apiRequest("/api/auth/login", {
        method: "POST",
        body: { email, password },
        skipUnauthorized: true,
    });
}

export function getMe() {
    return apiRequest("/api/auth/me");
}