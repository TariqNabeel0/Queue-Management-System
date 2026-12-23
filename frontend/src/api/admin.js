import { apiRequest, buildQueryString } from "./client";

export function getAdminSettings() {
    return apiRequest("/api/admin/settings");
}

export function updateAdminSettings(settings) {
    return apiRequest("/api/admin/settings", {
        method: "PUT",
        body: settings,
    });
}

export function getAdminUsers() {
    return apiRequest("/api/admin/users");
}

export function updateUserCps(userId, personalCpsOverride) {
    return apiRequest(`/api/admin/users/${userId}/cps`, {
        method: "PUT",
        body: { personal_cps_override: personalCpsOverride },
    });
}

export function getAdminFailures(params = {}) {
    return apiRequest(`/api/admin/failures${buildQueryString(params)}`);
}