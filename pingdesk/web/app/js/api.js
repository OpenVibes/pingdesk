// REST client and SSE live stream for Pingdesk (/api/v1).
// Cookie writes always send X-Pingdesk: 1.

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || "Something went wrong.");
    this.status = status;
    this.detail = detail || "Something went wrong.";
  }
}

let onAuthExpired = null;
let onNetworkChange = null;
export function bindApiHooks({ authExpired, networkChange }) {
  onAuthExpired = authExpired;
  onNetworkChange = networkChange;
}

export async function api(path, { method = "GET", body, raw = false, signal } = {}) {
  const headers = { "X-Pingdesk": "1" };
  let payload;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch("/api/v1" + path, {
      method,
      headers,
      body: payload,
      credentials: "same-origin",
      signal,
    });
  } catch (err) {
    if (err?.name === "AbortError") throw err;
    onNetworkChange?.(true);
    throw new ApiError(0, "Couldn't reach Pingdesk. Check your connection.");
  }

  onNetworkChange?.(false);

  if (r.status === 401 && !path.startsWith("/auth/login") && !path.startsWith("/auth/register") && !path.startsWith("/auth/state")) {
    onAuthExpired?.();
    throw new ApiError(401, "Your session expired. Sign in again.");
  }

  if (!r.ok) {
    let detail = "";
    try {
      const j = await r.json();
      if (typeof j?.detail === "string") detail = j.detail;
      else if (Array.isArray(j?.detail) && j.detail[0]?.msg) detail = j.detail[0].msg;
    } catch {}
    if (!detail) {
      if (r.status === 429) detail = "Too many tries. Wait a few minutes and try again.";
      else if (r.status === 409) detail = "This item changed since you loaded it.";
      else if (r.status === 404) detail = "Not found.";
      else detail = "The server couldn't complete that request.";
    }
    throw new ApiError(r.status, detail);
  }

  if (raw) return r;
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}

export const get = (p, opts) => api(p, opts);
export const post = (p, body = {}, opts) => api(p, { ...opts, method: "POST", body });
export const put = (p, body = {}, opts) => api(p, { ...opts, method: "PUT", body });
export const patch = (p, body = {}, opts) => api(p, { ...opts, method: "PATCH", body });
export const del = (p, opts) => api(p, { ...opts, method: "DELETE" });

// Live EventSource stream with >5 s disconnect indicator.
const handlers = new Map();
let es = null;
let alive = false;
let discTimer = null;
let showingReconnect = false;

function fire(ev) {
  for (const key of [ev.type, "*"]) {
    for (const fn of handlers.get(key) || []) {
      try { fn(ev); } catch (e) { console.error(e); }
    }
  }
}

export const live = {
  on(type, fn) {
    if (!handlers.has(type)) handlers.set(type, new Set());
    handlers.get(type).add(fn);
    return () => handlers.get(type)?.delete(fn);
  },
  start() {
    if (es) return;
    es = new EventSource("/api/v1/stream");
    es.onopen = () => {
      clearTimeout(discTimer);
      discTimer = null;
      const wasDown = !alive || showingReconnect;
      alive = true;
      if (showingReconnect) {
        showingReconnect = false;
        fire({ type: "reconnecting", show: false });
      }
      if (wasDown) fire({ type: "connected" });
    };
    es.onerror = () => {
      if (alive) {
        alive = false;
        fire({ type: "disconnected" });
      }
      if (!discTimer && !showingReconnect) {
        discTimer = setTimeout(() => {
          discTimer = null;
          if (!alive && es) {
            showingReconnect = true;
            fire({ type: "reconnecting", show: true });
          }
        }, 5000);
      }
    };
    es.onmessage = (m) => {
      try {
        const data = JSON.parse(m.data);
        if (data.type === "hello") {
          clearTimeout(discTimer);
          discTimer = null;
          if (showingReconnect) {
            showingReconnect = false;
            fire({ type: "reconnecting", show: false });
          }
          alive = true;
        }
        fire(data);
      } catch {}
    };
  },
  stop() {
    clearTimeout(discTimer);
    discTimer = null;
    if (es) {
      es.close();
      es = null;
    }
    alive = false;
    if (showingReconnect) {
      showingReconnect = false;
      fire({ type: "reconnecting", show: false });
    }
  },
  get connected() { return alive; },
};
