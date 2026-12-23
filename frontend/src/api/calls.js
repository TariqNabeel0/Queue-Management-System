import { apiRequest, buildQueryString, uploadRequest } from "./client";

export function createCall(phoneNumber) {
    return apiRequest("/api/calls", {
        method: "POST",
        body: { phone_number: phoneNumber },
    });
}

export function uploadCallsCsv(file, { onProgress } = {}) {
    const formData = new FormData();
    formData.append("file", file);
    return uploadRequest("/api/calls/upload", formData, { onProgress });
}

export function listCalls(params = {}) {
    return apiRequest(`/api/calls${buildQueryString(params)}`);
}

export function getCallDetail(callId) {
    return apiRequest(`/api/calls/${callId}`);
}

export function cancelCall(callId) {
    return apiRequest(`/api/calls/${callId}/cancel`, {
        method: "POST",
    });
}

export function listBatches(params = {}) {
    return apiRequest(`/api/batches${buildQueryString(params)}`);
}

export function cancelBatch(batchId) {
    return apiRequest(`/api/batches/${batchId}/cancel`, {
        method: "POST",
    });
} 