/**
 * TrackPhish Enhanced API Client.
 * Pre-configured for Vercel Frontend (https://url-detection-omega.vercel.app)
 * and Render Backend (https://url-detection-4faf.onrender.com).
 */
const isBrowser = typeof window !== "undefined";
const host = isBrowser ? window.location.hostname : "";
const isLocalHost = host === "localhost" || host === "127.0.0.1";
const isProductionRemote = !isLocalHost && (import.meta.env?.PROD || Boolean(host));

const DEFAULT_REMOTE_API = "https://url-detection-4faf.onrender.com/api/v1";
const DEFAULT_LOCAL_API =
  isBrowser && !["5173", "4173", "3000"].includes(window.location.port) ? "/api/v1" : "http://127.0.0.1:8000/api/v1";

const API_BASE_URL = isLocalHost
  ? DEFAULT_LOCAL_API
  : (import.meta.env?.VITE_API_BASE_URL || DEFAULT_REMOTE_API);
const BACKEND_ROOT_URL = API_BASE_URL.replace(/\/api\/v1\/?$/, "");

export async function getBackendHealth() {
  const response = await fetch(`${BACKEND_ROOT_URL}/health`);
  if (!response.ok) {
    throw new Error(`Health check failed (${response.status})`);
  }
  return await response.json();
}

export async function getModelBenchmarks() {
  const response = await fetch(`${API_BASE_URL}/analytics/benchmarks`);
  if (!response.ok) {
    throw new Error("Failed to load model benchmarks");
  }
  return await response.json();
}

export async function scanUrl(url, inferenceMode = "teacher_attention") {
  const response = await fetch(`${API_BASE_URL}/scan`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, inference_mode: inferenceMode })
  });
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new Error(errorData.detail || `Scan request failed with HTTP ${response.status}`);
  }
  return await response.json();
}

export async function getScanById(scanId) {
  const response = await fetch(`${API_BASE_URL}/scan/${scanId}`);
  if (!response.ok) {
    throw new Error(`Failed to fetch scan ${scanId}`);
  }
  return await response.json();
}

export async function batchScan(urls, inferenceMode = "onnx_student") {
  const response = await fetch(`${API_BASE_URL}/batch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ urls, inference_mode: inferenceMode })
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "Batch scan failed");
  }
  return await response.json();
}

export async function uploadBatchCsv(file, inferenceMode = "onnx_student") {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("inference_mode", inferenceMode);

  const response = await fetch(`${API_BASE_URL}/batch/upload-csv`, {
    method: "POST",
    body: formData
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || "CSV upload failed");
  }
  return await response.json();
}

export async function getAnalyticsOverview() {
  const response = await fetch(`${API_BASE_URL}/analytics`);
  if (!response.ok) {
    throw new Error("Failed to load analytics");
  }
  return await response.json();
}

export async function getAuditLogs(limit = 50, skip = 0, search = "", verdict = "") {
  let url = `${API_BASE_URL}/logs?limit=${limit}&skip=${skip}`;
  if (search) url += `&search=${encodeURIComponent(search)}`;
  if (verdict && verdict !== "all") url += `&verdict=${encodeURIComponent(verdict)}`;

  const response = await fetch(url);
  if (!response.ok) {
    throw new Error("Failed to load audit logs");
  }
  return await response.json();
}

export async function submitFeedback(payload) {
  const response = await fetch(`${API_BASE_URL}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  if (!response.ok) {
    throw new Error("Feedback submission failed");
  }
  return await response.json();
}
