// Log screen (#/log): filter/search every alert and preview the "since" digest.
import { get } from "./api.js";
import { state } from "./state.js";
import {
  h, btn, pill, icon, clear, openDrawer, skeleton, emptyState, errorState,
  toast, fail, copyText, debounce, fmtDateTime, relTime, statusLabel,
} from "./ui.js";

const STATUSES = ["", "open", "claimed", "needs_me", "resolved", "dismissed", "info"];
const ACTORS = [["", "All actors"], ["me", "Me"], ["agent", "Agent"], ["app", "App"]];
const TIME_PRESETS = [
  ["", "Any time"],
  ["today", "Today"],
  ["yesterday", "Yesterday"],
  ["last 7 days", "Last 7 days"],
  ["this month", "This month"],
  ["custom", "Custom"],
];

export async function renderLog(main, { params, onOpenAlert }) {
  const filters = {
    q: params.get("q") || "",
    app: params.get("app") || "",
    kind: params.get("kind") || "",
    status: params.get("status") || "",
    actor_type: params.get("actor_type") || "",
    time: params.get("time") || "",
    from: params.get("from") || "",
    to: params.get("to") || "",
  };
  let mode = params.get("view") === "since" ? "since" : "all";
  let alerts = [];
  let nextCursor = null;
  let sinceData = null;

  const knownApps = new Set([
    ...(state.apps || []).map((a) => a.app),
    ...(state.overview?.by_app || []).map((a) => a.app),
    ...(state.playbooks || []).map((p) => p.app),
  ]);
  if (filters.app) knownApps.add(filters.app);

  const wrap = h("div");
  const modeAllBtn = h("button", { type: "button", onclick: () => setMode("all") }, "All alerts");
  const modeSinceBtn = h("button", { type: "button", onclick: () => setMode("since") }, "Since digest");
  const seg = h("div.seg", { role: "tablist", "aria-label": "Log view" }, modeAllBtn, modeSinceBtn);

  const head = h("div.page-head", h("h1", "Log"), seg);

  const filterBar = h("div.filter-bar");
  const resultsEl = h("div");

  wrap.append(head, filterBar, resultsEl);
  clear(main).append(wrap);

  function setMode(next) {
    mode = next;
    modeAllBtn.classList.toggle("on", mode === "all");
    modeSinceBtn.classList.toggle("on", mode === "since");
    modeAllBtn.setAttribute("aria-selected", String(mode === "all"));
    modeSinceBtn.setAttribute("aria-selected", String(mode === "since"));
    drawFilterBar();
    reload();
  }

  function hasActiveFilters() {
    return Boolean(filters.q || filters.app || filters.kind || filters.status || filters.actor_type || filters.time || filters.from || filters.to);
  }

  function clearFilters() {
    filters.q = "";
    filters.app = "";
    filters.kind = "";
    filters.status = "";
    filters.actor_type = "";
    filters.time = "";
    filters.from = "";
    filters.to = "";
    drawFilterBar();
    reload();
  }

  function timeBounds() {
    if (filters.time === "custom") {
      return { from: filters.from || "", to: filters.to || "" };
    }
    if (filters.time === "today") return { from: "today", to: "now" };
    if (filters.time === "yesterday") return { from: "yesterday", to: "yesterday" };
    if (filters.time === "last 7 days") return { from: "last 7 days", to: "now" };
    if (filters.time === "this month") return { from: "this month", to: "now" };
    return { from: "", to: "" };
  }

  const debouncedReload = debounce(() => reload(), 220);

  function buildFilterControls(inSheet = false) {
    const appSel = h("select.text" + (inSheet ? "" : ".desk-only"), {
      "aria-label": "App",
      onchange: (e) => { filters.app = e.target.value; if (!inSheet) reload(); },
    },
    h("option", { value: "", selected: !filters.app }, "All apps"),
    [...knownApps].sort().map((a) => h("option", { value: a, selected: filters.app === a }, a)));

    const kindIn = h("input.text.mono" + (inSheet ? "" : ".desk-only"), {
      style: inSheet ? {} : { width: "165px" },
      value: filters.kind,
      placeholder: "Kind",
      "aria-label": "Kind",
      oninput: (e) => { filters.kind = e.target.value.trim(); if (!inSheet) debouncedReload(); },
    });

    const statusSel = h("select.text" + (inSheet ? "" : ".desk-only"), {
      "aria-label": "Status",
      onchange: (e) => { filters.status = e.target.value; if (!inSheet) reload(); },
    },
    STATUSES.map((s) => h("option", { value: s, selected: filters.status === s }, s ? statusLabel(s) : "All statuses")));

    const actorSel = h("select.text" + (inSheet ? "" : ".desk-only"), {
      "aria-label": "Actor",
      onchange: (e) => { filters.actor_type = e.target.value; if (!inSheet) reload(); },
    },
    ACTORS.map(([v, l]) => h("option", { value: v, selected: filters.actor_type === v }, l)));

    const fromIn = h("input.text.date-in" + (inSheet ? "" : ".desk-only"), {
      type: "date",
      value: filters.from,
      "aria-label": "From date",
      onchange: (e) => { filters.from = e.target.value; if (!inSheet) reload(); },
    });
    const toIn = h("input.text.date-in" + (inSheet ? "" : ".desk-only"), {
      type: "date",
      value: filters.to,
      "aria-label": "To date",
      onchange: (e) => { filters.to = e.target.value; if (!inSheet) reload(); },
    });

    const customWrap = h("div.row.wrap" + (inSheet ? "" : ".desk-only") + (filters.time === "custom" ? "" : ".hidden"),
      fromIn, h("span.muted", "to"), toIn);

    const timeSel = h("select.text" + (inSheet ? "" : ".desk-only"), {
      "aria-label": "Time range",
      onchange: (e) => {
        filters.time = e.target.value;
        customWrap.classList.toggle("hidden", filters.time !== "custom");
        if (!inSheet && filters.time !== "custom") reload();
      },
    },
    TIME_PRESETS.map(([v, l]) => h("option", { value: v, selected: filters.time === v }, l)));

    return { appSel, kindIn, statusSel, actorSel, timeSel, customWrap };
  }

  function openMobileFilters() {
    const c = buildFilterControls(true);
    const body = h("div",
      h("label.field", h("span.lbl", "App"), c.appSel),
      mode === "all" ? h("label.field", h("span.lbl", "Kind"), c.kindIn) : null,
      mode === "all" ? h("label.field", h("span.lbl", "Status"), c.statusSel) : null,
      mode === "all" ? h("label.field", h("span.lbl", "Actor"), c.actorSel) : null,
      h("label.field", h("span.lbl", "Time"), c.timeSel),
      c.customWrap);

    let dr;
    dr = openDrawer({
      title: "Filters",
      body,
      footer: [
        btn("Clear", () => { clearFilters(); dr.close(); }, "ghost left"),
        btn("Apply", () => { dr.close(); drawFilterBar(); reload(); }, "primary"),
      ],
    });
  }

  function drawFilterBar() {
    clear(filterBar);
    const searchInput = h("input.text", {
      type: "search",
      value: filters.q,
      placeholder: "Search summary, object, note…",
      "aria-label": "Search alerts",
      dataset: { filterFocus: "1" },
      disabled: mode === "since",
      oninput: (e) => { filters.q = e.target.value; debouncedReload(); },
    });

    const activeCount = [filters.app, filters.kind, filters.status, filters.actor_type, filters.time].filter(Boolean).length;
    const mobBtn = btn(activeCount ? `Filters (${activeCount})` : "Filters", openMobileFilters, "filter-mob-btn", "filter");
    const c = buildFilterControls(false);

    const kids = [
      mode === "all" ? h("div.search-wrap", icon("search", 15), searchInput) : null,
      mobBtn,
      c.appSel,
      mode === "all" ? c.kindIn : null,
      mode === "all" ? c.statusSel : null,
      mode === "all" ? c.actorSel : null,
      c.timeSel,
      c.customWrap,
      hasActiveFilters() ? btn("Clear", clearFilters, "ghost sm desk-only") : null,
    ].filter(Boolean);
    filterBar.append(...kids);
  }

  async function reload(appendCursor = null) {
    if (state.offline) {
      clear(resultsEl).append(emptyState("Log search needs a connection.", "Reconnect to search across alerts or load a since digest."));
      return;
    }
    if (!appendCursor) clear(resultsEl).append(skeleton(5));

    try {
      const tb = timeBounds();
      if (mode === "since") {
        const qs = new URLSearchParams();
        qs.set("from", tb.from || "yesterday");
        qs.set("to", tb.to || "now");
        if (filters.app) qs.set("app", filters.app);
        qs.set("include_info", "1");
        sinceData = await get("/since?" + qs.toString());
        drawSince();
      } else {
        const qs = new URLSearchParams();
        if (filters.q.trim()) qs.set("q", filters.q.trim());
        if (filters.app) qs.set("app", filters.app);
        if (filters.kind) qs.set("kind", filters.kind);
        if (filters.status) qs.set("status", filters.status);
        if (filters.actor_type) qs.set("actor_type", filters.actor_type);
        if (tb.from) qs.set("from", tb.from);
        if (tb.to) qs.set("to", tb.to);
        qs.set("limit", "40");
        if (appendCursor) qs.set("cursor", appendCursor);
        const res = await get("/alerts?" + qs.toString());
        alerts = appendCursor ? alerts.concat(res.alerts || []) : (res.alerts || []);
        nextCursor = res.next_cursor || null;
        for (const a of alerts) knownApps.add(a.app);
        drawAlerts();
      }
    } catch (e) {
      if (state.offline) {
        clear(resultsEl).append(emptyState("Log search needs a connection.", "Reconnect to search across alerts or load a since digest."));
      } else {
        clear(resultsEl).append(errorState(e.detail || e.message, () => reload()));
        fail(e, () => reload());
      }
    }
  }

  function drawAlerts() {
    clear(resultsEl);
    if (!alerts.length) {
      resultsEl.append(emptyState(
        "No alerts match these filters.",
        "Try broadening the time range or clearing one of the filters.",
        hasActiveFilters() ? btn("Clear filters", clearFilters, "primary") : null,
      ));
      return;
    }

    const tz = state.settings?.tz;
    const list = h("div.panel", alerts.map((a) => h("div.alert-row",
      h("button.alert-row-main", {
        type: "button",
        onclick: () => onOpenAlert(a.id),
      },
      h("div.alert-line",
        a.priority === "urgent" && a.status === "open" ? h("span.urgent-dot", { title: "Urgent" }) : null,
        pill(statusLabel(a.status), a.status),
        a.stuck ? pill("Stuck", "bad") : null,
        h("span.alert-kind", a.kind),
        h("span.alert-summary", a.summary),
        h("span.alert-meta",
          a.count > 1 ? pill(`×${a.count}`, "mono") : null,
          h("time", { dateTime: a.last_at || a.updated_at, title: fmtDateTime(a.last_at || a.updated_at, tz) }, relTime(a.last_at || a.updated_at)))),
      h("div.alert-sub",
        h("span.mono", a.app),
        a.object ? pill(a.object, "mono") : null,
        a.actor ? pill(`${a.actor.type}/${a.actor.name}`, "neutral") : null,
        h("span.muted", fmtDateTime(a.last_at || a.updated_at, tz)))))));

    resultsEl.append(list);

    if (nextCursor) {
      const moreBtn = btn("Load more", async () => {
        moreBtn.disabled = true;
        moreBtn.textContent = "Loading…";
        await reload(nextCursor);
      }, "mt-12");
      resultsEl.append(h("div", { style: { textAlign: "center", marginTop: "14px" } }, moreBtn));
    }
  }

  function formatSinceText(d) {
    const lines = [`Pingdesk digest (${d.total} alerts, ${fmtDateTime(d.from, state.settings?.tz)} -> ${fmtDateTime(d.to, state.settings?.tz)})`];
    for (const app of d.apps || []) {
      lines.push(`\n${app.app} (${app.total}):`);
      for (const it of app.items || []) {
        const cnt = it.count > 1 ? ` ×${it.count}` : "";
        lines.push(`- [${it.status}] ${it.kind}${it.object ? " " + it.object : ""}${cnt}: ${it.summary}`);
      }
      if (app.more > 0) lines.push(`  (+${app.more} more)`);
    }
    return lines.join("\n");
  }

  function drawSince() {
    clear(resultsEl);
    if (!sinceData || !(sinceData.apps || []).length) {
      resultsEl.append(emptyState(
        "No alerts in this window.",
        "Nothing was recorded for the selected time range.",
        hasActiveFilters() ? btn("Clear filters", clearFilters, "primary") : null,
      ));
      return;
    }
    const tz = state.settings?.tz;
    const rangeLabel = `${fmtDateTime(sinceData.from, tz)} to ${fmtDateTime(sinceData.to, tz)}`;
    const box = h("div.since-box",
      h("div.since-head",
        h("div",
          h("strong", `${sinceData.total} alerts across ${sinceData.apps.length} ${sinceData.apps.length === 1 ? "app" : "apps"}`),
          h("div.muted", { style: { fontSize: "12.5px" } }, rangeLabel)),
        btn("Copy summary", () => copyText(formatSinceText(sinceData), "Digest summary copied."), "sm", "copy")),
      sinceData.apps.map((g) => h("section.since-app",
        h("div.since-app-head",
          h("strong.mono", { style: { fontSize: "14px" } }, g.app),
          h("span.muted", { style: { fontSize: "12.5px" } },
            `${g.total} total${g.more > 0 ? ` · showing ${g.shown}, +${g.more} more` : ""}`)),
        h("div.row.wrap", { style: { marginBottom: "8px" } },
          Object.entries(g.by_kind || {}).map(([k, n]) => pill(`${k} ×${n}`, "mono"))),
        h("ul.since-items", (g.items || []).map((it) => h("li",
          h("button.since-item", { type: "button", onclick: () => onOpenAlert(it.id) },
            h("span.since-item-top",
              pill(statusLabel(it.status), it.status),
              h("span.mono.muted", it.kind),
              it.count > 1 ? pill(`×${it.count}`, "mono") : null,
              h("span.muted", { style: { fontSize: "12px", marginLeft: "auto" } }, relTime(it.at))),
            h("span.since-item-sum", it.summary))))))));

    resultsEl.append(box);
  }

  setMode(mode);
  return { reload: () => reload() };
}
