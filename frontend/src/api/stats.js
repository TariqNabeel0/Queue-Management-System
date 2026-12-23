import { apiRequest } from "./client";

export function getSummaryStats() {
    return apiRequest("/api/stats/summary");
}

export function getLiveStats() {
    return apiRequest("/api/stats/live");
}

export function getGlobalStats() {
    return apiRequest("/api/stats/global");
}

export function getHealth() {
    return apiRequest("/api/health", { skipUnauthorized: true });
}