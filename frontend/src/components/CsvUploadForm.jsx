import { useRef, useState } from "react";
import { uploadCallsCsv } from "../api/calls";

const SAMPLE_CSV_CONTENT = [
    "phone_number",
    "+14155550101",
    "+1 415-555-0102",
    "+91 98765 43210",
    "(415) 555-0199",
].join("\n");

function isCsvFile(file) {
    const nameOk = file.name.toLowerCase().endsWith(".csv");
    const allowedMimes = new Set([
        "",
        "text/csv",
        "application/csv",
        "text/plain",
        "application/vnd.ms-excel",
    ]);
    return nameOk && allowedMimes.has((file.type || "").toLowerCase());
}

function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function normalizeUploadReport(data) {
    if (!data || typeof data !== "object") {
        return {
            batchId: null,
            total: 0,
            queued: 0,
            rejected: 0,
            duplicates: null,
            rejections: [],
        };
    }

    const rejectionsRaw =
        data.rejected_rows ??
        data.invalid_rows_detail ??
        data.rejections ??
        data.invalid_items ??
        data.errors ??
        [];

    const rejections = Array.isArray(rejectionsRaw)
        ? rejectionsRaw.map((item, idx) => ({
            rowNumber: item?.row_number ?? item?.row ?? item?.line ?? idx + 2,
            input:
                item?.original_input ??
                item?.phone_number ??
                item?.value ??
                item?.raw ??
                "—",
            reason:
                item?.invalid_reason ??
                item?.reason ??
                item?.error ??
                item?.message ??
                "Invalid value",
        }))
        : [];

    const queued = Number(
        data.queued_count ?? data.valid_rows ?? data.valid_count ?? data.queued ?? 0
    );
    const rejected = Number(
        data.rejected_count ??
        data.invalid_rows ??
        data.invalid_count ??
        data.rejected ??
        rejections.length
    );
    const total = Number(data.total_rows ?? data.total ?? queued + rejected);
    const duplicates =
        data.duplicate_count ?? data.duplicates_count ?? data.duplicates ?? null;

    return {
        batchId: data.batch_id ?? data.batch?.id ?? null,
        total,
        queued,
        rejected,
        duplicates: duplicates !== null ? Number(duplicates) : null,
        rejections,
    };
}

export default function CsvUploadForm({
    onSuccess,
    maxRows = 10000,
    maxFileSizeBytes = 10 * 1024 * 1024,
}) {
    const inputRef = useRef(null);
    const [selectedFile, setSelectedFile] = useState(null);
    const [dragActive, setDragActive] = useState(false);
    const [uploading, setUploading] = useState(false);
    const [progress, setProgress] = useState(0);
    const [error, setError] = useState(null);
    const [report, setReport] = useState(null);

    const handleDownloadSample = () => {
        const blob = new Blob([SAMPLE_CSV_CONTENT], {
            type: "text/csv;charset=utf-8;",
        });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.setAttribute("download", "sample-calls.csv");
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(url);
    };

    const selectFile = (file) => {
        setError(null);
        setReport(null);
        setProgress(0);

        if (!file) {
            setSelectedFile(null);
            return;
        }
        if (!isCsvFile(file)) {
            setSelectedFile(null);
            setError("Please select a valid .csv file.");
            return;
        }
        if (file.size === 0) {
            setSelectedFile(null);
            setError("The selected CSV file is empty.");
            return;
        }
        if (file.size > maxFileSizeBytes) {
            setSelectedFile(null);
            setError(
                `File exceeds the ${formatBytes(maxFileSizeBytes)} client upload limit.`
            );
            return;
        }

        setSelectedFile(file);
    };

    const handleFileChange = (e) => {
        selectFile(e.target.files?.[0] ?? null);
    };

    const handleDrop = (e) => {
        e.preventDefault();
        setDragActive(false);
        if (uploading) return;
        selectFile(e.dataTransfer.files?.[0] ?? null);
    };

    const handleUpload = async (e) => {
        e.preventDefault();
        if (!selectedFile) {
            setError("Choose a CSV file first.");
            return;
        }

        setUploading(true);
        setError(null);
        setReport(null);
        setProgress(0);

        try {
            const response = await uploadCallsCsv(selectedFile, {
                onProgress: (pct) => setProgress(pct),
            });
            const parsedReport = normalizeUploadReport(response);
            setReport(parsedReport);
            setSelectedFile(null);
            if (inputRef.current) inputRef.current.value = "";
            if (typeof onSuccess === "function") {
                onSuccess(response);
            }
        } catch (err) {
            setError(err?.message || "Failed to upload CSV file.");
        } finally {
            setUploading(false);
        }
    };

    return (
        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">Bulk CSV Upload</h3>
                <button
                    type="button"
                    onClick={handleDownloadSample}
                    className="cursor-pointer rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100"
                >
                    Download sample CSV
                </button>
            </div>

            <form onSubmit={handleUpload} className="flex flex-col gap-3">
                <div
                    onDragOver={(e) => {
                        e.preventDefault();
                        if (!uploading) setDragActive(true);
                    }}
                    onDragLeave={() => setDragActive(false)}
                    onDrop={handleDrop}
                    className={`flex flex-col items-center justify-center rounded-md border border-dashed px-4 py-4 text-center transition-colors ${dragActive
                            ? "border-blue-600 bg-blue-50"
                            : "border-slate-300 bg-slate-50"
                        }`}
                >
                    <input
                        ref={inputRef}
                        id="csv-file-input"
                        type="file"
                        accept=".csv,text/csv"
                        disabled={uploading}
                        onChange={handleFileChange}
                        className="sr-only"
                    />

                    <p className="text-xs text-slate-600">
                        Drop a <span className="font-mono font-semibold">.csv</span> file
                        here or{" "}
                        <label
                            htmlFor="csv-file-input"
                            className="cursor-pointer font-semibold text-blue-700 hover:underline"
                        >
                            browse
                        </label>
                    </p>
                    <p className="mt-1 text-[11px] text-slate-500">
                        Expected column:{" "}
                        <span className="font-mono font-semibold">phone_number</span> · Max{" "}
                        {maxRows.toLocaleString()} rows · Max {formatBytes(maxFileSizeBytes)}
                    </p>

                    {selectedFile ? (
                        <div className="mt-2 inline-flex items-center gap-2 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-800">
                            <span className="max-w-[240px] truncate font-medium">
                                {selectedFile.name}
                            </span>
                            <span className="font-mono text-[11px] text-slate-500">
                                {formatBytes(selectedFile.size)}
                            </span>
                            {!uploading ? (
                                <button
                                    type="button"
                                    onClick={() => {
                                        setSelectedFile(null);
                                        if (inputRef.current) inputRef.current.value = "";
                                    }}
                                    className="cursor-pointer text-slate-400 hover:text-red-700"
                                    aria-label="Remove selected file"
                                >
                                    ×
                                </button>
                            ) : null}
                        </div>
                    ) : null}
                </div>

                {uploading ? (
                    <div className="flex flex-col gap-1">
                        <div className="flex justify-between text-xs text-slate-600">
                            <span>Uploading…</span>
                            <span className="font-mono tabular-nums">{progress}%</span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                            <div
                                className="h-full rounded-full bg-blue-700 transition-[width] duration-150"
                                style={{ width: `${progress}%` }}
                            />
                        </div>
                    </div>
                ) : null}

                <div className="flex items-center justify-end">
                    <button
                        type="submit"
                        disabled={!selectedFile || uploading}
                        className="inline-flex cursor-pointer items-center justify-center rounded-md bg-blue-700 px-4 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-55"
                    >
                        {uploading ? "Uploading…" : "Upload & queue CSV"}
                    </button>
                </div>

                {error ? (
                    <div
                        role="alert"
                        className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
                    >
                        {error}
                    </div>
                ) : null}

                {report ? (
                    <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="font-semibold text-slate-900">
                                Upload complete
                                {report.batchId ? ` (Batch #${report.batchId})` : ""}:
                            </span>
                            <span className="rounded-full border border-emerald-200 bg-emerald-100 px-2 py-0.5 font-semibold text-emerald-800 tabular-nums">
                                {report.queued} queued
                            </span>
                            <span
                                className={`rounded-full border px-2 py-0.5 font-semibold tabular-nums ${report.rejected > 0
                                        ? "border-red-200 bg-red-100 text-red-800"
                                        : "border-slate-200 bg-white text-slate-600"
                                    }`}
                            >
                                {report.rejected} rejected
                            </span>
                            <span className="text-slate-500 tabular-nums">
                                ({report.total} total)
                            </span>
                            {report.duplicates !== null && report.duplicates > 0 ? (
                                <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 font-medium text-amber-800 tabular-nums">
                                    {report.duplicates} duplicates
                                </span>
                            ) : null}
                        </div>

                        {report.rejections.length > 0 ? (
                            <div className="mt-2.5 max-h-48 overflow-auto rounded-md border border-slate-200 bg-white">
                                <table className="w-full border-collapse text-xs">
                                    <thead className="sticky top-0 bg-slate-100">
                                        <tr>
                                            <th className="border-b border-slate-200 px-2.5 py-1.5 text-left text-[11px] font-bold uppercase tracking-wide text-slate-600">
                                                Row
                                            </th>
                                            <th className="border-b border-slate-200 px-2.5 py-1.5 text-left text-[11px] font-bold uppercase tracking-wide text-slate-600">
                                                Input
                                            </th>
                                            <th className="border-b border-slate-200 px-2.5 py-1.5 text-left text-[11px] font-bold uppercase tracking-wide text-slate-600">
                                                Reason
                                            </th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {report.rejections.map((item, idx) => (
                                            <tr
                                                key={`${item.rowNumber}-${idx}`}
                                                className="border-b border-slate-100 last:border-none"
                                            >
                                                <td className="px-2.5 py-1.5 font-mono text-slate-600 tabular-nums">
                                                    {item.rowNumber}
                                                </td>
                                                <td className="max-w-[160px] truncate px-2.5 py-1.5 font-mono text-slate-800">
                                                    {item.input}
                                                </td>
                                                <td className="px-2.5 py-1.5 text-red-700">
                                                    {item.reason}
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : null}
                    </div>
                ) : null}
            </form>
        </div>
    );
}