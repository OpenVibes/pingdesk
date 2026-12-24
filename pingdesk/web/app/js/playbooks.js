// Playbooks screen (#/playbooks) and reusable Playbook editor drawer/sheet.
import { get, put, del } from "./api.js";
import { state, saveSnapshot, loadSnapshot } from "./state.js";
import {
  h, btn, pill, icon, clear, openDrawer, confirmBox, skeleton, emptyState, errorState, toast, fail,
} from "./ui.js";

const KIND_RE = /^[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*){2,3}$/;

export function openPlaybookEditor({ kind = "", existing = null, sampleSummary = "", onSaved = null }) {
  const isEdit = Boolean(existing && existing.created_at);
  let mode = existing?.mode || "handle";

  const kindInput = h("input.text.mono", {
    value: existing?.kind || kind || "",
    placeholder: "e.g. renewloft.entry.created",
    disabled: isEdit,
    required: true,
    autocomplete: "off",
    spellcheck: "false",
  });

  const readToolInput = h("input.text.mono", {
    value: existing?.read_tool || "",
    placeholder: "e.g. get_entry; blank allows get_/list_/read_/search_",
    autocomplete: "off",
    spellcheck: "false",
  });

  const instInput = h("textarea.text", {
    rows: 4,
    value: existing?.instructions || "",
    placeholder: "Call get_entry, run organize, then resolve with a short note.",
  });

  const allowAgentChk = h("input", {
    type: "checkbox",
    checked: Boolean(existing?.allow_agent_actors),
  });

  const errEl = h("div.form-err", { role: "alert" });

  const modeHandleRadio = h("input", {
    type: "radio",
    name: "pb-mode",
    value: "handle",
    checked: mode === "handle",
    onchange: () => { mode = "handle"; syncMode(); },
  });
  const modeInfoRadio = h("input", {
    type: "radio",
    name: "pb-mode",
    value: "info",
    checked: mode === "info",
    onchange: () => { mode = "info"; syncMode(); },
  });

  const cardHandle = h("label.radio-card", modeHandleRadio,
    h("div", h("strong", "Handle with an agent"), h("span", "Sweeping agents claim open alerts and follow these instructions.")));
  const cardInfo = h("label.radio-card", modeInfoRadio,
    h("div", h("strong", "Just note it. No agent will act on it."), h("span", "Open alerts of this kind are filed away and kept in the log.")));

  const readToolField = h("label.field",
    h("span.lbl", "Allowed read tool (optional)"),
    readToolInput,
    h("span.hint", "Limits Alert.fetch to this tool. Leave blank to allow get_/list_/read_/search_."));

  const instLabel = h("span.lbl", "Instructions");
  const instField = h("label.field",
    instLabel,
    instInput,
    h("span.hint", "One clear sentence is enough. Press Ctrl+Enter or ⌘Enter to save."));

  function syncMode() {
    cardHandle.classList.toggle("on", mode === "handle");
    cardInfo.classList.toggle("on", mode === "info");
    instLabel.textContent = mode === "handle" ? "Instructions" : "Notes (optional)";
    readToolField.classList.toggle("hidden", mode === "info");
  }
  syncMode();

  const sampleBanner = !isEdit && sampleSummary
    ? h("div.detail-box", h("h3", "Sample alert"), h("p", sampleSummary))
    : null;

  const form = h("form", {
    onsubmit: (e) => { e.preventDefault(); save(); },
  },
  sampleBanner,
  h("label.field",
    h("span.lbl", "Kind"),
    kindInput,
    h("span.hint", isEdit ? "Kind is fixed for an existing playbook." : "Format: <app>.<object>.<event>")),
  h("div.field",
    h("span.lbl", "Mode"),
    h("div.radio-cards", cardHandle, cardInfo)),
  instField,
  readToolField,
  h("div.field",
    h("label.check", allowAgentChk,
      h("span",
        h("div", { style: { fontWeight: "500" } }, "Allow agent changes to trigger this kind"),
        h("div.hint", { style: { marginTop: "2px" } }, "Leave off unless an agent's own edit should wake another agent.")))),
  errEl);

  const saveBtn = btn("Save playbook", save, "primary", null, { disabled: state.offline });
  const delBtn = isEdit
    ? btn("Delete", remove, "danger left", null, { disabled: state.offline })
    : null;

  const drawer = openDrawer({
    title: isEdit ? existing.kind : (kind ? `New playbook · ${kind}` : "New playbook"),
    body: form,
    footer: [delBtn, btn("Cancel", () => drawer.close(), "ghost"), saveBtn],
    focusSel: (kind || isEdit) ? "textarea" : "input",
  });

  instInput.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      save();
    }
  });

  async function save() {
    if (state.offline) return;
    errEl.textContent = "";
    const k = kindInput.value.trim().toLowerCase();
    const inst = instInput.value.trim();
    const readTool = readToolInput.value.trim();
    if (!KIND_RE.test(k)) {
      errEl.textContent = "Kind must look like <app>.<object>.<event> (lowercase letters, digits, _ or -).";
      kindInput.focus();
      return;
    }
    if (mode === "handle" && !inst) {
      errEl.textContent = "Write at least one sentence of instructions, or switch to Info only.";
      instInput.focus();
      return;
    }
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    try {
      await put(`/playbooks/${encodeURIComponent(k)}`, {
        mode,
        read_tool: mode === "handle" ? readTool : "",
        instructions: inst,
        allow_agent_actors: allowAgentChk.checked,
      });
      toast(isEdit ? `Saved playbook for ${k}.` : `Playbook created for ${k}.`);
      drawer.close();
      onSaved?.();
    } catch (e) {
      errEl.textContent = e.detail || e.message;
    } finally {
      saveBtn.disabled = state.offline;
      saveBtn.textContent = "Save playbook";
    }
  }

  async function remove() {
    if (state.offline || !isEdit) return;
    const ok = await confirmBox(
      "Delete playbook",
      `Delete playbook for ${existing.kind}? Future alerts will appear under New kinds.`,
      "Delete",
      "danger",
    );
    if (!ok) return;
    delBtn.disabled = true;
    try {
      await del(`/playbooks/${encodeURIComponent(existing.kind)}`);
      toast(`Deleted playbook for ${existing.kind}.`);
      drawer.close();
      onSaved?.();
    } catch (e) {
      fail(e);
      delBtn.disabled = state.offline;
    }
  }

  return drawer;
}

export async function renderPlaybooks(main, { onRefreshShell }) {
  const wrap = h("div");
  const head = h("div.page-head",
    h("h1", "Playbooks"),
    btn("+ New playbook", () => openPlaybookEditor({ onSaved: reload }), "primary", null, { disabled: state.offline }));
  const content = h("div", skeleton(4));
  wrap.append(head, content);
  clear(main).append(wrap);

  let data = { playbooks: [], new_kinds: [] };
  let searchQ = "";
  let appFilter = "";

  async function reload() {
    try {
      data = await get("/playbooks");
      state.playbooks = data.playbooks || [];
      state.newKinds = data.new_kinds || [];
      saveSnapshot("playbooks", data);
      onRefreshShell?.();
      draw();
    } catch (e) {
      const snap = loadSnapshot("playbooks");
      if (state.offline && snap?.data) {
        data = snap.data;
        state.playbooks = data.playbooks || [];
        state.newKinds = data.new_kinds || [];
        draw();
      } else {
        clear(content).append(errorState(e.detail || e.message, reload));
        if (!state.offline) fail(e, reload);
      }
    }
  }

  async function markInfoOnly(nk, btnEl) {
    if (state.offline) return;
    btnEl.disabled = true;
    btnEl.textContent = "Saving…";
    try {
      await put(`/playbooks/${encodeURIComponent(nk.kind)}`, {
        mode: "info",
        read_tool: "",
        instructions: "",
        allow_agent_actors: false,
      });
      toast(`Marked ${nk.kind} as info only.`);
      await reload();
    } catch (e) {
      fail(e);
      btnEl.disabled = state.offline;
      btnEl.textContent = "Info only";
    }
  }

  function draw() {
    const newBtn = head.querySelector("button.primary");
    if (newBtn) newBtn.disabled = state.offline;

    clear(content);
    const pbs = data.playbooks || [];
    const nks = data.new_kinds || [];

    // 1. New kinds waiting for a playbook
    if (nks.length) {
      const nkBox = h("section.new-kinds-box",
        h("div.new-kinds-head", `New kinds waiting for a playbook (${nks.length})`),
        nks.map((nk) => {
          const writeBtn = btn("Write playbook", () => openPlaybookEditor({
            kind: nk.kind,
            sampleSummary: nk.sample_summary,
            onSaved: reload,
          }), "primary sm", null, { disabled: state.offline });
          const infoBtn = btn("Info only", () => markInfoOnly(nk, infoBtn), "sm", null, { disabled: state.offline });
          return h("div.nk-row",
            h("div.grow",
              h("div.row.wrap",
                h("span.pb-kind", nk.kind),
                pill(nk.app, "mono"),
                pill(`${nk.open_count} open`, "open")),
              nk.sample_summary ? h("div.muted.break-any", { style: { fontSize: "13px", marginTop: "4px" } }, nk.sample_summary) : null),
            h("div.nk-actions", writeBtn, infoBtn));
        }));
      content.append(nkBox);
    }

    if (!pbs.length && !nks.length) {
      content.append(emptyState(
        "No playbooks yet.",
        "Write one for each alert kind so your sweeping agent knows what to do.",
        btn("+ New playbook", () => openPlaybookEditor({ onSaved: reload }), "primary", null, { disabled: state.offline }),
      ));
      return;
    }

    // 2. Filter bar + list
    const apps = [...new Set(pbs.map((p) => p.app))].sort();
    const searchInput = h("input.text", {
      type: "search",
      value: searchQ,
      placeholder: "Filter playbooks…",
      "aria-label": "Filter playbooks",
      dataset: { filterFocus: "1" },
      oninput: (e) => { searchQ = e.target.value; drawList(); },
    });
    const appSelect = h("select.text", {
      "aria-label": "Filter by app",
      onchange: (e) => { appFilter = e.target.value; drawList(); },
    },
    h("option", { value: "", selected: appFilter === "" }, "All apps"),
    apps.map((a) => h("option", { value: a, selected: appFilter === a }, a)));

    const listBox = h("div");
    content.append(
      h("div.toolbar",
        h("div.search-wrap", icon("search", 15), searchInput),
        appSelect),
      listBox,
    );

    function drawList() {
      clear(listBox);
      const q = searchQ.trim().toLowerCase();
      const shown = pbs.filter((p) => {
        if (appFilter && p.app !== appFilter) return false;
        if (q && !p.kind.toLowerCase().includes(q) && !(p.instructions || "").toLowerCase().includes(q) && !(p.read_tool || "").toLowerCase().includes(q)) return false;
        return true;
      });
      if (!pbs.length) {
        listBox.append(emptyState("No playbooks yet.", "Write one for each alert kind so your sweeping agent knows what to do."));
        return;
      }
      if (!shown.length) {
        listBox.append(emptyState("No playbooks match.", "Try clearing the search or app filter."));
        return;
      }
      listBox.append(h("div.pb-list", shown.map((p) => {
        const firstLine = (p.instructions || "").split(/\r?\n/).find((l) => l.trim()) || (p.mode === "info" ? "Logged for since digests only." : "");
        return h("button.pb-row", {
          type: "button",
          onclick: () => openPlaybookEditor({ existing: p, onSaved: reload }),
        },
        h("div.pb-row-top",
          h("span.pb-kind", p.kind),
          pill(p.mode === "info" ? "Info only" : "Handle", p.mode === "info" ? "info" : "open"),
          p.read_tool ? pill(p.read_tool, "mono") : null,
          p.allow_agent_actors ? pill("Agent actors", "warn") : null),
        firstLine ? h("div.pb-inst", firstLine) : null);
      })));
    }
    drawList();
  }

  await reload();
  return { reload };
}
