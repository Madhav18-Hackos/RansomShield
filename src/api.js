/**
 * Single access point to the RansomShield FastAPI backend.
 *
 * By default the dashboard calls same-origin `/api/...`, which the Vite dev
 * server proxies to the backend (see vite.config.js). Set VITE_API_BASE_URL to
 * talk to a backend on a different origin instead, for example
 * `VITE_API_BASE_URL=http://127.0.0.1:8000 npm run dev`.
 */
const BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

const url = (path) => `${BASE}${path}`;

const TIMEOUT_MS = 8000;

async function request(path, { method = "GET", timeout = TIMEOUT_MS } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch(url(path), {
      method,
      signal: controller.signal,
      headers: method === "POST" ? { "Content-Type": "application/json" } : undefined,
    });
    const text = await response.text();
    let body = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch {
        body = { detail: text };
      }
    }
    if (!response.ok) {
      const error = new Error((body && body.detail) || `Request failed (${response.status})`);
      error.status = response.status;
      throw error;
    }
    return body;
  } finally {
    clearTimeout(timer);
  }
}

export const api = {
  base: BASE || "same-origin (proxied)",
  health: () => request("/api/health"),
  state: () => request("/api/state"),
  model: () => request("/api/model"),
  runWorkflow: (scenario = "full_workflow") =>
    request(`/api/simulate/full-workflow?scenario=${encodeURIComponent(scenario)}`, {
      method: "POST",
      timeout: 15000,
    }),
  contain: () => request("/api/response", { method: "POST" }),
  reset: () => request("/api/reset", { method: "POST" }),
};

export default api;
