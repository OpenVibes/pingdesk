// Client state, theme preference, and identity-scoped offline snapshot cache.

const ID_KEY = "pingdesk:identity";
const SNAP_PREFIX = "pingdesk:";
const THEME_KEY = "pingdesk.theme";

export const state = {
  me: null,
  instanceId: "default",
  settings: {
    tz: "UTC",
    fold_seconds: 600,
    default_lease_seconds: 900,
    retention_days: 30,
    public_url: "",
    mail: { enabled: false, url: "", key_last4: "", source: "env", ok: false, error: "" },
  },
  overview: null,
  playbooks: [],
  newKinds: [],
  apps: [],
  offline: typeof navigator !== "undefined" ? !navigator.onLine : false,
  reconnecting: false,
  sessionExpired: false,
  collapsedApps: new Set(),
};

const listeners = new Set();
export function onState(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
export function emitState(reason = "update") {
  for (const fn of listeners) {
    try { fn(reason); } catch (e) { console.error(e); }
  }
}

export function getTheme() {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export function setTheme(mode) {
  const dark = mode === "dark";
  if (dark) document.documentElement.dataset.theme = "dark";
  else delete document.documentElement.dataset.theme;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", dark ? "#171614" : "#F4F0E7");
  try { localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch {}
  emitState("theme");
}

function identityTag() {
  if (!state.me?.id) return null;
  return `${state.instanceId}:${state.me.id}`;
}

export function bindIdentity(user, instanceId) {
  const inst = instanceId || "default";
  const nextTag = `${inst}:${user.id}`;
  try {
    const prev = localStorage.getItem(ID_KEY);
    if (prev && prev !== nextTag) clearSnapshots();
    localStorage.setItem(ID_KEY, nextTag);
  } catch {}
  state.me = user;
  state.instanceId = inst;
}

export function clearSnapshots() {
  try {
    const rm = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith(SNAP_PREFIX)) rm.push(k);
    }
    for (const k of rm) localStorage.removeItem(k);
  } catch {}
}

export function saveSnapshot(name, data) {
  const tag = identityTag();
  if (!tag) return;
  try {
    const key = `${SNAP_PREFIX}${tag}:${name}`;
    localStorage.setItem(key, JSON.stringify({ saved_at: Date.now(), data }));
  } catch {}
}

export function loadSnapshot(name) {
  const tag = identityTag();
  if (!tag) return null;
  try {
    const raw = localStorage.getItem(`${SNAP_PREFIX}${tag}:${name}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed === "object" && "data" in parsed) return parsed;
  } catch {}
  return null;
}

export function latestSnapshotTime() {
  const tag = identityTag();
  if (!tag) return null;
  let newest = 0;
  for (const name of ["overview", "feed", "playbooks", "apps"]) {
    const snap = loadSnapshot(name);
    if (snap?.saved_at && snap.saved_at > newest) newest = snap.saved_at;
  }
  return newest || null;
}

export function setOffline(isOff) {
  const next = Boolean(isOff);
  if (state.offline !== next) {
    state.offline = next;
    emitState("offline");
  }
}

export function setReconnecting(show) {
  const next = Boolean(show);
  if (state.reconnecting !== next) {
    state.reconnecting = next;
    emitState("reconnecting");
  }
}
