// Command bar (⌘K / Ctrl+K): jump to any screen, app, playbook, or search Log.
import { state } from "./state.js";
import { h, icon, clear } from "./ui.js";

export function openCommandBar({ go, onEditPlaybook }) {
  document.querySelector(".cmd-scrim")?.remove();
  const prev = document.activeElement instanceof HTMLElement ? document.activeElement : null;

  const baseItems = [
    { label: "Feed", sub: "What needs attention right now", hint: "g f", run: () => go("#/feed") },
    { label: "Playbooks", sub: "Rules for sweeping agents", hint: "g p", run: () => go("#/playbooks") },
    { label: "Apps", sub: "Connected apps & post keys", hint: "g a", run: () => go("#/apps") },
    { label: "Log", sub: "Search alerts & since digest", hint: "g l", run: () => go("#/log") },
    { label: "Settings", sub: "API keys, webhooks, Ping Mail, defaults", hint: "g s", run: () => go("#/settings") },
  ];

  const appSlugs = new Set([
    ...(state.overview?.by_app || []).map((a) => a.app),
    ...(state.apps || []).map((a) => a.app),
    ...(state.playbooks || []).map((p) => p.app),
  ]);
  for (const app of [...appSlugs].sort()) {
    baseItems.push({
      label: `App: ${app}`,
      sub: `Filter Log by ${app}`,
      hint: "Log",
      run: () => go(`#/log?app=${encodeURIComponent(app)}`),
    });
  }
  for (const nk of state.overview?.new_kinds || []) {
    baseItems.push({
      label: `Write playbook: ${nk.kind}`,
      sub: `${nk.open_count} open · ${nk.sample_summary || ""}`,
      hint: "New kind",
      run: () => onEditPlaybook?.(nk.kind, nk),
    });
  }
  for (const pb of state.playbooks || []) {
    baseItems.push({
      label: `Playbook: ${pb.kind}`,
      sub: pb.mode === "info" ? "Info only" : (pb.instructions || "").slice(0, 70),
      hint: pb.mode,
      run: () => onEditPlaybook?.(pb.kind, pb),
    });
  }

  let idx = 0;
  let visible = [];

  const close = () => {
    scrim.remove();
    document.removeEventListener("keydown", onGlobalKey, true);
    if (prev && document.contains(prev)) prev.focus();
  };

  const input = h("input", {
    type: "search",
    placeholder: "Jump to screen, app, playbook, or search Log…",
    "aria-label": "Jump or search",
    autocomplete: "off",
    oninput: () => { idx = 0; render(); },
    onkeydown: (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); idx = (idx + 1) % Math.max(1, visible.length); render(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); idx = (idx - 1 + visible.length) % Math.max(1, visible.length); render(); }
      else if (e.key === "Enter") {
        e.preventDefault();
        const chosen = visible[idx];
        if (chosen) { close(); chosen.run(); }
      } else if (e.key === "Escape") { e.preventDefault(); close(); }
    },
  });

  const list = h("div.cmd-list", { role: "listbox" });

  function render() {
    const q = input.value.trim().toLowerCase();
    visible = baseItems.filter((it) => !q || it.label.toLowerCase().includes(q) || it.sub.toLowerCase().includes(q));
    if (q) {
      visible.push({
        label: `Search Log for "${input.value.trim()}"`,
        sub: "Search summary, object, kind, and notes",
        hint: "Enter",
        run: () => go(`#/log?q=${encodeURIComponent(input.value.trim())}`),
      });
    }
    if (idx >= visible.length) idx = 0;
    clear(list);
    if (!visible.length) {
      list.append(h("div.muted", { style: { padding: "14px 12px" } }, "No matching commands."));
      return;
    }
    visible.forEach((it, i) => {
      list.append(h("button.cmd-item" + (i === idx ? ".on" : ""), {
        type: "button",
        role: "option",
        "aria-selected": String(i === idx),
        onmouseenter: () => { idx = i; updateActive(); },
        onclick: () => { close(); it.run(); },
      },
      h("div.grow", h("div", it.label), it.sub ? h("div.sub.ellipsis", it.sub) : null),
      it.hint ? h("span.kbd", it.hint) : null));
    });
  }

  function updateActive() {
    [...list.children].forEach((el, i) => {
      el.classList.toggle("on", i === idx);
      el.setAttribute("aria-selected", String(i === idx));
    });
  }

  const onGlobalKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
  };

  const modal = h("div.modal.cmd-modal", { role: "dialog", "aria-modal": "true", "aria-label": "Jump to" },
    h("div.cmd-input-row", icon("search", 16), input, h("span.kbd", "Esc")),
    list);
  const scrim = h("div.scrim.cmd-scrim", { onmousedown: (e) => { if (e.target === scrim) close(); } }, modal);

  document.body.append(scrim);
  document.addEventListener("keydown", onGlobalKey, true);
  render();
  setTimeout(() => input.focus(), 10);
}
