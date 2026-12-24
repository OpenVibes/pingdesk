// Pingdesk app shell: auth, desktop & phone navigation, offline snapshots, live stream, router, shortcuts.
import { get, post, live, bindApiHooks } from "./api.js";
import {
  state, onState, getTheme, setTheme, bindIdentity, clearSnapshots,
  latestSnapshotTime, setOffline, setReconnecting,
} from "./state.js";
import { h, icon, clear, openMenu, closeOverlays, toast, fmtHHMM, debounce, $ } from "./ui.js";
import { openCommandBar } from "./cmd.js";
import { renderAuth } from "./auth.js";
import { renderFeed } from "./feed.js";
import { openAlertDetail } from "./alert-detail.js";
import { renderPlaybooks, openPlaybookEditor } from "./playbooks.js";
import { renderApps } from "./apps.js";
import { renderLog } from "./log.js";
import { renderSettings } from "./settings.js";

const appEl = document.getElementById("app");
const TABS = [
  { id: "feed", label: "Feed", ic: "feed" },
  { id: "playbooks", label: "Playbooks", ic: "book" },
  { id: "apps", label: "Apps", ic: "apps" },
  { id: "log", label: "Log", ic: "log" },
];

let activeView = null;      // { name, reload, cleanup }
let lastListHash = "#/feed";
let alertDrawer = null;
let routeTurn = 0;
let gChord = false;
let gTimer = null;

function setReady(v) {
  appEl.dataset.ready = v ? "1" : "0";
}

export function go(hash) {
  if (location.hash !== hash) {
    setReady(false);
    location.hash = hash;
  } else {
    route();
  }
}

function parseHash() {
  const raw = location.hash.replace(/^#/, "") || "/feed";
  const [path, query = ""] = raw.split("?");
  const parts = path.replace(/^\/+/, "").split("/");
  return {
    name: parts[0] || "feed",
    arg: parts[1] || "",
    params: new URLSearchParams(query),
    raw: "#" + raw,
  };
}

// ---------------- Auth screen (First-run setup & Sign in)
async function showAuth() {
  setReady(false);
  closeOverlays();
  activeView?.cleanup?.();
  activeView = null;
  live.stop();
  await renderAuth(appEl, {
    onAuthed: async () => {
      location.hash = "#/feed";
      await boot();
    },
  });
  setReady(true);
}

// ---------------- Shell & Navigation
function renderShell() {
  const mobTitle = h("span.mob-title#mobTitle", "Feed");
  const streamChip = h("span.stream-chip.hidden#streamChip", { role: "status" }, "Reconnecting…");

  const deskNav = h("nav.topnav", { "aria-label": "Main navigation" },
    TABS.map((t) => h("a", { href: `#/${t.id}`, dataset: { nav: t.id } },
      t.label,
      h("span.badge.hidden", { dataset: { badge: t.id } }))));

  const initial = ((state.me?.name || state.me?.email || "O").trim()[0] || "O").toUpperCase();
  const avatarBtn = h("button.avatar", {
    type: "button",
    "aria-label": "Account menu",
    title: state.me?.email || "Account",
    onclick: () => openMenu(avatarBtn, [
      { heading: state.me?.name ? `${state.me.name} · ${state.me.email}` : (state.me?.email || "Owner") },
      "-",
      { label: "Settings", icon: "gear", hint: "g s", fn: () => go("#/settings") },
      {
        label: `Theme: ${getTheme() === "dark" ? "Dark" : "Light"}`,
        icon: getTheme() === "dark" ? "sun" : "moon",
        fn: () => setTheme(getTheme() === "dark" ? "light" : "dark"),
      },
      "-",
      { label: "Sign out", icon: "logout", fn: signOut },
    ]),
  }, initial);

  const jumpBtn = h("button.jump-btn", {
    type: "button",
    onclick: () => openCommandBar({ go, onEditPlaybook: openPlaybookFromAnywhere }),
  }, icon("search", 14), "Jump", h("span.kbd", "⌘K"));

  const mobSettings = h("a.mob-settings-btn", {
    href: "#/settings",
    "aria-label": "Settings",
  }, icon("gear", 18), "Settings");

  const topbar = h("header#topbar",
    h("a.brand", { href: "#/feed", "aria-label": "Pingdesk Feed" },
      h("img", { src: "/app/icon.svg", alt: "", width: 26, height: 26 }),
      h("span", "Pingdesk")),
    mobTitle,
    deskNav,
    h("div.top-right", streamChip, jumpBtn, avatarBtn, mobSettings));

  const offlineBanner = h("div#offline-banner.hidden", { role: "status" });

  const botNav = h("nav#botnav", { "aria-label": "Mobile navigation" },
    TABS.map((t) => h("a", { href: `#/${t.id}`, dataset: { nav: t.id } },
      icon(t.ic, 20),
      h("span", t.label),
      h("span.bot-badge.hidden", { dataset: { badge: t.id } }))));

  clear(appEl).append(topbar, offlineBanner, h("main#main"), botNav);
  syncChrome();
}

function syncChrome() {
  const ov = state.overview;
  const needsOwner = (ov?.needs_me_total || 0) + (ov?.stuck_total || 0);
  const feedCount = ov ? (ov.open_total || 0) + (ov.needs_me_total || 0) : 0;
  const nkCount = ov ? (ov.new_kinds_count || 0) : 0;
  const hasStuck = Boolean(ov?.stuck_total > 0);
  const hasNeeds = Boolean(ov?.needs_me_total > 0);

  document.querySelectorAll('[data-badge="feed"]').forEach((el) => {
    el.textContent = String(feedCount);
    el.classList.toggle("hidden", feedCount <= 0);
    el.classList.toggle("bad", hasStuck);
    el.classList.toggle("warn", !hasStuck && hasNeeds);
    el.classList.toggle("quiet-cnt", needsOwner === 0);
  });
  document.querySelectorAll('[data-badge="playbooks"]').forEach((el) => {
    el.textContent = String(nkCount);
    el.classList.toggle("hidden", nkCount <= 0);
  });

  const chip = $("#streamChip");
  if (chip) chip.classList.toggle("hidden", !state.reconnecting || state.offline);

  const banner = $("#offline-banner");
  if (banner) {
    if (state.offline) {
      const ts = latestSnapshotTime();
      const hhmm = ts ? fmtHHMM(ts) : "--:--";
      banner.textContent = `Offline · showing saved snapshot from ${hhmm}. Actions are paused.`;
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }
  }
}

async function signOut() {
  try { await post("/auth/logout", {}); } catch {}
  clearSnapshots();
  state.me = null;
  state.overview = null;
  state.sessionExpired = false;
  live.stop();
  location.hash = "#/login";
  await showAuth();
}

function openPlaybookFromAnywhere(kind, meta) {
  const existing = (state.playbooks || []).find((p) => p.kind === kind) || (meta?.created_at ? meta : null);
  openPlaybookEditor({
    kind,
    existing,
    sampleSummary: meta?.sample_summary || "",
    onSaved: async () => {
      await refreshOverview();
      await activeView?.reload?.();
    },
  });
}

async function refreshOverview() {
  if (state.offline) return;
  try {
    state.overview = await get("/overview");
    syncChrome();
  } catch {}
}

// ---------------- Router
async function route() {
  const r = parseHash();
  if (r.name === "login") return showAuth();
  if (!state.me || !$("#main")) return boot();

  // Deep link to alert detail drawer while keeping underlying screen mounted
  if (r.name === "alert" && /^\d+$/.test(r.arg)) {
    if (!activeView) {
      await mountView({ name: "feed", arg: "", params: new URLSearchParams(), raw: "#/feed" });
    }
    const id = Number(r.arg);
    alertDrawer = openAlertDetail(id, {
      onChanged: async () => {
        await refreshOverview();
        await activeView?.reload?.();
      },
      onOpenPlaybook: (kind, meta) => openPlaybookFromAnywhere(kind, meta),
      onClose: () => {
        alertDrawer = null;
        if (parseHash().name === "alert") {
          history.replaceState(null, "", lastListHash);
        }
      },
    });
    setReady(true);
    return;
  }

  closeOverlays();
  alertDrawer = null;
  lastListHash = r.raw;
  await mountView(r);
}

async function mountView(r) {
  const mine = ++routeTurn;
  setReady(false);
  activeView?.cleanup?.();
  activeView = null;

  const valid = ["feed", "playbooks", "apps", "log", "settings"];
  const name = valid.includes(r.name) ? r.name : "feed";

  document.querySelectorAll("[data-nav]").forEach((el) => {
    const on = el.dataset.nav === name;
    el.classList.toggle("on", on);
    if (on) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
  const titles = { feed: "Feed", playbooks: "Playbooks", apps: "Apps", log: "Log", settings: "Settings" };
  const mobTitle = $("#mobTitle");
  if (mobTitle) mobTitle.textContent = titles[name] || "Pingdesk";
  document.title = `${titles[name]} · Pingdesk`;

  const main = $("#main");
  const openAlert = (id) => {
    lastListHash = parseHash().raw;
    go(`#/alert/${id}`);
  };

  let handle = null;
  if (name === "feed") {
    handle = await renderFeed(main, {
      go,
      onOpenAlert: openAlert,
      onOpenPlaybook: openPlaybookFromAnywhere,
      onRefreshShell: syncChrome,
    });
  } else if (name === "playbooks") {
    handle = await renderPlaybooks(main, { onRefreshShell: syncChrome });
  } else if (name === "apps") {
    handle = await renderApps(main, { onRefreshShell: syncChrome });
  } else if (name === "log") {
    handle = await renderLog(main, { params: r.params, onOpenAlert: openAlert });
  } else if (name === "settings") {
    handle = await renderSettings(main, { onSignedOut: signOut });
  }

  if (mine === routeTurn) {
    activeView = { name, reload: handle?.reload, cleanup: handle?.cleanup };
    syncChrome();
    setReady(true);
  } else {
    handle?.cleanup?.();
  }
}

// ---------------- Boot
let booting = null;
function boot() {
  booting = booting || doBoot().finally(() => { booting = null; });
  return booting;
}

async function doBoot() {
  setReady(false);
  if (parseHash().name === "login") {
    return showAuth();
  }
  try {
    const authSt = await get("/auth/state").catch(() => null);
    if (authSt?.needs_owner) {
      state.me = null;
      return showAuth();
    }
    const meRes = await get("/auth/me");
    bindIdentity(meRes.user, meRes.instance_id);
    const [cfgRes, ovRes, pbRes] = await Promise.all([
      get("/settings").catch(() => state.settings),
      get("/overview").catch(() => null),
      get("/playbooks").catch(() => null),
    ]);
    state.settings = cfgRes;
    if (ovRes) state.overview = ovRes;
    if (pbRes) {
      state.playbooks = pbRes.playbooks || [];
      state.newKinds = pbRes.new_kinds || [];
    }
  } catch (err) {
    if (err.status === 401) {
      state.me = null;
      return showAuth();
    }
    // Offline start fallback: if we have a cached session identity? Without /auth/me we show calm retry.
    clear(appEl).append(h("div.auth-wrap",
      h("div.auth-card",
        h("h1", "Can't reach Pingdesk"),
        h("p.muted", err.detail || "Check that the server is running and try again."),
        h("button.btn.primary.wide", { type: "button", onclick: () => boot() }, "Retry"))));
    setReady(true);
    return;
  }

  renderShell();
  live.start();
  await route();
}

// ---------------- Live events, online/offline, and shortcuts
bindApiHooks({
  authExpired() {
    const wasSignedIn = Boolean(state.me);
    if (wasSignedIn) state.sessionExpired = true;
    state.me = null;
    clearSnapshots();
    live.stop();
    if (wasSignedIn && parseHash().name !== "login") {
      location.hash = "#/login";
      showAuth();
    }
  },
  networkChange(isOffline) {
    if (isOffline) setOffline(true);
    else if (state.offline && navigator.onLine) {
      setOffline(false);
    }
  },
});

const debouncedLiveRefresh = debounce(async () => {
  if (state.offline || !state.me) return;
  await refreshOverview();
  if (activeView && activeView.name !== "settings") {
    await activeView.reload?.();
  }
}, 250);

live.on("*", (ev) => {
  if (ev.type === "reconnecting") {
    setReconnecting(ev.show);
    return;
  }
  if (ev.type === "hello") {
    if (state.overview) {
      state.overview.open_total = ev.open_total ?? state.overview.open_total;
      state.overview.claimed_total = ev.claimed_total ?? state.overview.claimed_total;
      state.overview.needs_me_total = ev.needs_me_total ?? state.overview.needs_me_total;
      state.overview.stuck_total = ev.stuck_total ?? state.overview.stuck_total;
      state.overview.new_kinds_count = ev.new_kinds_count ?? state.overview.new_kinds_count;
      syncChrome();
    }
    return;
  }
  if (ev.type === "connected") {
    debouncedLiveRefresh();
    return;
  }
  if (ev.type && ev.type !== "disconnected") {
    debouncedLiveRefresh();
  }
});

onState((reason) => {
  syncChrome();
  if (reason === "offline" && state.me && activeView) {
    activeView.reload?.();
  }
});

window.addEventListener("offline", () => setOffline(true));
window.addEventListener("online", () => {
  const wasOffline = state.offline;
  setOffline(false);
  if (wasOffline && state.me) {
    toast("Back online.");
    debouncedLiveRefresh();
  }
});

window.addEventListener("keydown", (e) => {
  if (!state.me) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    openCommandBar({ go, onEditPlaybook: openPlaybookFromAnywhere });
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.target.closest?.("input,textarea,select,[contenteditable]")) return;
  if (document.querySelector(".scrim")) return;

  const k = e.key.toLowerCase();
  if (gChord) {
    gChord = false;
    clearTimeout(gTimer);
    const map = { f: "#/feed", p: "#/playbooks", a: "#/apps", l: "#/log", s: "#/settings" };
    if (map[k]) { e.preventDefault(); go(map[k]); }
    return;
  }
  if (k === "g") {
    gChord = true;
    gTimer = setTimeout(() => { gChord = false; }, 800);
    return;
  }
  if (e.key === "/") {
    e.preventDefault();
    const inp = $('[data-filter-focus="1"]');
    if (inp && !inp.disabled) {
      inp.focus();
    } else {
      go("#/log");
      setTimeout(() => $('[data-filter-focus="1"]')?.focus(), 80);
    }
  }
});

window.addEventListener("hashchange", route);

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/app/sw.js", { scope: "/app/" }).catch(() => {});
}

boot();
