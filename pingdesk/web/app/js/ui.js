// Safe DOM kit (plain text only for external data), icons, drawers, modals, and menus.
export {
  relTime, fmtShortDate, fmtDateTime, fmtHHMM, leaseLeft,
  STATUS_LABELS, statusLabel, shortKind, mailChip,
} from "./time.js";

export function h(tag, attrs, ...kids) {
  const parts = tag.split(/(?=[.#])/);
  const name = parts[0] && !parts[0].startsWith(".") && !parts[0].startsWith("#") ? parts.shift() : "div";
  const el = document.createElement(name);
  const cls = [];
  for (const p of parts) {
    if (p.startsWith("#")) el.id = p.slice(1);
    else if (p.startsWith(".")) cls.push(p.slice(1));
  }
  if (cls.length) el.className = cls.join(" ");
  if (attrs !== undefined && attrs !== null && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    kids.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "class") el.className += (el.className ? " " : "") + v;
    else if (k === "style" && typeof v === "object") {
      for (const [prop, val] of Object.entries(v)) {
        if (prop.startsWith("--")) el.style.setProperty(prop, val);
        else el.style[prop] = val;
      }
    } else if (k === "dataset" && typeof v === "object") {
      for (const [dk, dv] of Object.entries(v)) if (dv !== undefined && dv !== null) el.dataset[dk] = String(dv);
    } else if (k === "value" || k === "checked" || k === "disabled" || k === "selected") {
      el[k] = v;
    } else {
      el.setAttribute(k, v === true ? "" : String(v));
    }
  }
  appendKids(el, kids);
  return el;
}

function appendKids(el, kids) {
  for (const k of kids) {
    if (k === null || k === undefined || k === false) continue;
    if (Array.isArray(k)) appendKids(el, k);
    else el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const clear = (el) => { while (el.firstChild) el.firstChild.remove(); return el; };

// Static stroke icons built with SVG DOM nodes (never innerHTML).
const SVG_NS = "http://www.w3.org/2000/svg";
const ICON_SPEC = {
  feed: [["path", { d: "M4 13l2-7h12l2 7v6H4z" }], ["path", { d: "M4 13h5l1.5 2.5h3L15 13h5" }]],
  book: [["path", { d: "M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 0-3 3z" }], ["path", { d: "M5 4v16" }], ["path", { d: "M9 9h6M9 13h4" }]],
  apps: [["rect", { x: "4", y: "4", width: "7", height: "7", rx: "1" }], ["rect", { x: "13", y: "4", width: "7", height: "7", rx: "1" }], ["rect", { x: "4", y: "13", width: "7", height: "7", rx: "1" }], ["rect", { x: "13", y: "13", width: "7", height: "7", rx: "1" }]],
  log: [["path", { d: "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" }]],
  gear: [["circle", { cx: "12", cy: "12", r: "3" }], ["path", { d: "M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1" }]],
  search: [["circle", { cx: "11", cy: "11", r: "6.5" }], ["path", { d: "M20 20l-4.2-4.2" }]],
  x: [["path", { d: "M6 6l12 12M18 6L6 18" }]],
  back: [["path", { d: "M15 5l-7 7 7 7" }]],
  chev: [["path", { d: "M6 9l6 6 6-6" }]],
  plus: [["path", { d: "M12 5v14M5 12h14" }]],
  copy: [["rect", { x: "9", y: "9", width: "11", height: "11", rx: "1.5" }], ["path", { d: "M15 9V5.5A1.5 1.5 0 0 0 13.5 4h-8A1.5 1.5 0 0 0 4 5.5v8A1.5 1.5 0 0 0 5.5 15H9" }]],
  download: [["path", { d: "M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19.5h14" }]],
  filter: [["path", { d: "M4 6h16M7 12h10M10 18h4" }]],
  key: [["circle", { cx: "8", cy: "15", r: "4" }], ["path", { d: "M11 12l9-9M16.5 6.5l3 3" }]],
  moon: [["path", { d: "M19 14.5A7.5 7.5 0 1 1 9.5 5a6 6 0 0 0 9.5 9.5z" }]],
  sun: [["circle", { cx: "12", cy: "12", r: "4" }], ["path", { d: "M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" }]],
  logout: [["path", { d: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" }]],
  check: [["path", { d: "M5 12.5l4.5 4.5L19 7.5" }]],
  clock: [["circle", { cx: "12", cy: "12", r: "8.5" }], ["path", { d: "M12 7.5V12l3 2" }]],
};

export function icon(name, size = 16, cls = "") {
  const s = document.createElementNS(SVG_NS, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("width", String(size));
  s.setAttribute("height", String(size));
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "1.8");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  s.setAttribute("aria-hidden", "true");
  if (cls) s.setAttribute("class", cls);
  for (const [tag, attrs] of ICON_SPEC[name] || []) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    s.append(node);
  }
  return s;
}

export function btn(label, onclick, cls = "", ic = null, extra = {}) {
  const classes = cls ? "." + cls.trim().split(/\s+/).join(".") : "";
  return h("button.btn" + classes, { type: "button", onclick, ...extra }, ic ? icon(ic, 15) : null, label);
}

export function ibtn(ic, label, onclick, cls = "") {
  const classes = cls ? "." + cls.trim().split(/\s+/).join(".") : "";
  return h("button.iconbtn" + classes, { type: "button", title: label, "aria-label": label, onclick }, icon(ic, 17));
}

export function pill(label, cls = "neutral") {
  const classes = cls ? "." + cls.trim().split(/\s+/).join(".") : "";
  return h("span.pill" + classes, label);
}

// Toasts
export function toast(msg, { bad = false, action = null, ms = 4500 } = {}) {
  const root = document.getElementById("toasts");
  if (!root) return;
  let timer = null;
  const el = h("div.toast" + (bad ? ".bad" : ""), { role: bad ? "alert" : "status" },
    h("span", msg),
    action ? h("button.btn.sm", {
      type: "button",
      onclick: () => { clearTimeout(timer); el.remove(); action.fn(); },
    }, action.label) : null);
  root.append(el);
  timer = setTimeout(() => el.remove(), ms);
  return el;
}

export function fail(err, retryFn = null) {
  const msg = err?.detail || err?.message || "Something went wrong.";
  toast(msg, { bad: true, action: retryFn ? { label: "Retry", fn: retryFn } : null, ms: retryFn ? 6500 : 4800 });
}

// Accessible slide-over desktop drawer / full-height phone sheet
let activeOverlay = null;
export function closeOverlays() {
  if (activeOverlay) activeOverlay.close();
}

export function openDrawer({ title = "", titleNodes = null, body = null, footer = null, onclose = null, focusSel = null }) {
  const prevFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  if (activeOverlay) activeOverlay.close(true);

  let closed = false;
  const close = (silent = false) => {
    if (closed) return;
    closed = true;
    scrim.remove();
    document.removeEventListener("keydown", onKey, true);
    if (activeOverlay?.close === close) activeOverlay = null;
    if (!silent) onclose?.();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  const onKey = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  };

  const titleEl = h("div.row.wrap.grow", titleNodes || (title ? h("h2.ellipsis", title) : null));
  const backBtn = h("button.btn.ghost.sm.drawer-back", { type: "button", onclick: () => close(), "aria-label": "Back" }, icon("back", 16), "Back");
  const closeBtn = ibtn("x", "Close", () => close(), "drawer-close");
  const head = h("header.drawer-head", backBtn, titleEl, closeBtn);
  const bodyEl = h("div.drawer-body", body);
  const footEl = h("footer.drawer-foot", footer);
  if (!footer) footEl.classList.add("hidden");

  const panel = h("aside.drawer", { role: "dialog", "aria-modal": "true", "aria-label": title || "Detail" }, head, bodyEl, footEl);
  const scrim = h("div.scrim.drawer-scrim", {
    onmousedown: (e) => { if (e.target === scrim) close(); },
  }, panel);

  document.body.append(scrim);
  document.addEventListener("keydown", onKey, true);
  activeOverlay = { close, el: scrim };

  setTimeout(() => {
    const target = (focusSel && panel.querySelector(focusSel)) || panel.querySelector("input:not([disabled]),textarea:not([disabled]),button");
    target?.focus();
  }, 20);

  return {
    close,
    el: panel,
    setTitle(nodes, label) {
      clear(titleEl);
      appendKids(titleEl, Array.isArray(nodes) ? nodes : [nodes]);
      if (label) panel.setAttribute("aria-label", label);
    },
    setBody(node) { clear(bodyEl); appendKids(bodyEl, Array.isArray(node) ? node : [node]); },
    setFooter(nodes) {
      clear(footEl);
      if (!nodes || (Array.isArray(nodes) && !nodes.filter(Boolean).length)) {
        footEl.classList.add("hidden");
      } else {
        footEl.classList.remove("hidden");
        appendKids(footEl, Array.isArray(nodes) ? nodes : [nodes]);
      }
    },
  };
}

export function openModal({ title, body, actions = [], wide = false, onclose = null, focusSel = null }) {
  const prevFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    scrim.remove();
    document.removeEventListener("keydown", onKey, true);
    onclose?.();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  const onKey = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  };

  const footBtns = actions.map((a) => {
    const b = btn(a.label, async () => {
      if (!a.fn) return close();
      const orig = b.textContent;
      b.disabled = true;
      if (a.busyLabel) b.textContent = a.busyLabel;
      try {
        if ((await a.fn(close)) !== false) close();
      } catch (e) {
        fail(e);
      } finally {
        b.disabled = false;
        b.textContent = orig;
      }
    }, a.cls || "");
    return b;
  });

  const box = h("div.modal" + (wide ? ".wide" : ""), { role: "dialog", "aria-modal": "true", "aria-label": title },
    h("header.modal-head", h("h2", title), ibtn("x", "Close", close)),
    h("div.modal-body", body),
    actions.length ? h("footer.modal-foot", footBtns) : null);

  const scrim = h("div.scrim", { onmousedown: (e) => { if (e.target === scrim) close(); } }, box);
  document.body.append(scrim);
  document.addEventListener("keydown", onKey, true);

  setTimeout(() => {
    const target = (focusSel && box.querySelector(focusSel)) || box.querySelector("input:not([disabled]),textarea:not([disabled]),select:not([disabled]),button.primary,button");
    target?.focus();
  }, 20);

  return { close, box };
}

export function confirmBox(title, message, okLabel = "Confirm", cls = "primary") {
  return new Promise((resolve) => {
    let settled = false;
    openModal({
      title,
      body: h("p.muted", { style: { margin: 0 } }, message),
      onclose: () => { if (!settled) resolve(false); },
      actions: [
        { label: "Cancel", cls: "ghost", fn: () => { settled = true; resolve(false); } },
        { label: okLabel, cls, fn: () => { settled = true; resolve(true); } },
      ],
    });
  });
}

export function openMenu(anchor, items) {
  document.querySelector(".menu")?.remove();
  const prev = anchor;
  const m = h("div.menu", { role: "menu" });
  const close = () => {
    m.remove();
    document.removeEventListener("mousedown", onDown, true);
    document.removeEventListener("keydown", onKey, true);
  };
  const onDown = (e) => { if (!m.contains(e.target) && e.target !== anchor) close(); };
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); close(); prev.focus(); }
  };

  for (const it of items) {
    if (it === "-") m.append(h("hr"));
    else if (it.heading) m.append(h("div.menu-who", it.heading));
    else {
      m.append(h("button", {
        type: "button",
        role: "menuitem",
        disabled: Boolean(it.disabled),
        onclick: () => { close(); it.fn(); },
      }, it.icon ? icon(it.icon, 15) : null, h("span.grow", it.label), it.hint ? h("span.faint.mono", it.hint) : null));
    }
  }
  document.body.append(m);
  const r = anchor.getBoundingClientRect();
  const mw = m.offsetWidth, mh = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(r.right - mw, window.innerWidth - mw - 8)) + "px";
  m.style.top = (r.bottom + mh + 8 > window.innerHeight ? Math.max(8, r.top - mh - 4) : r.bottom + 6) + "px";
  setTimeout(() => {
    document.addEventListener("mousedown", onDown, true);
    document.addEventListener("keydown", onKey, true);
    m.querySelector("button")?.focus();
  });
  return { close };
}

export function skeleton(rows = 4) {
  const widths = ["62%", "78%", "54%", "70%", "48%"];
  return h("div.skel-list", { "aria-busy": "true", "aria-label": "Loading" },
    Array.from({ length: rows }, (_, i) => h("div.skel-row",
      h("div.skel-bar", { style: { width: "76px" } }),
      h("div.skel-bar", { style: { width: widths[i % widths.length] } }))));
}

export function emptyState(title, sub, action = null) {
  return h("div.empty-card", h("h3", title), h("p", sub), action);
}

export function errorState(msg, onRetry) {
  return h("div.empty-card",
    h("h3", "Couldn't load this view"),
    h("p", msg || "Something went wrong talking to Pingdesk."),
    onRetry ? btn("Retry", onRetry, "primary") : null);
}

export async function copyText(text, label = "Copied to clipboard.") {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      toast(label);
      return;
    }
  } catch {}
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast(label);
  } catch {
    toast("Couldn't copy automatically.", { bad: true });
  }
}

export function debounce(fn, ms) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}
