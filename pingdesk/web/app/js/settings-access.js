// Settings panels 1 & 2: API keys & AI access, and Webhooks (urgent kinds).
import { post, patch, del } from "./api.js";
import { state } from "./state.js";
import { h, btn, pill, openModal, openDrawer, confirmBox, toast, fail, copyText } from "./ui.js";
import { relTime } from "./time.js";

const SCOPES = [
  ["sweep", "sweep: claim, resolve, release, needs-me, post info"],
  ["read", "read: view alerts, playbooks, since digests"],
  ["full", "full: sweep, edit playbooks, and dismiss alerts"],
  ["post", "post: send alerts from an app"],
];

function safeOrigin(w) {
  if (w.origin) return w.origin;
  if (w.url) {
    try { return new URL(w.url).origin; } catch {}
  }
  return "Saved URL";
}

export function renderKeysPanel(keys, cfg, reload) {
  const rows = keys.length
    ? keys.map((k) => h("div.set-row",
        h("div.grow",
          h("div.row.wrap",
            h("strong", k.name),
            pill(k.scope, k.scope === "full" ? "warn" : k.scope === "sweep" ? "claimed" : "neutral"),
            k.app ? pill(k.app, "mono") : null,
            h("span.mono.muted", `${k.prefix}…`)),
          h("div.muted", { style: { fontSize: "12.5px", marginTop: "3px" } }, `Last used ${relTime(k.last_used_at)}`)),
        btn("Revoke", async () => {
          const ok = await confirmBox("Revoke key", `Revoke key "${k.name}"? Any client using it will lose access immediately.`, "Revoke", "danger");
          if (!ok) return;
          try { await del(`/keys/${k.id}`); toast(`Revoked "${k.name}".`); await reload(); } catch (e) { fail(e); }
        }, "sm danger", null, { disabled: state.offline })))
    : [h("p.muted", { style: { margin: 0 } }, "No API keys yet. Create a sweep key for your agent or a post key for an app.")];

  return h("section.set-panel",
    h("div.set-panel-head",
      h("h2", "API keys & AI access"),
      btn("+ New key", () => openNewKeyModal(cfg, reload), "primary sm", null, { disabled: state.offline })),
    rows);
}

function openNewKeyModal(cfg, reload) {
  const nameIn = h("input.text", { placeholder: "e.g. pingbuddy-sweep" });
  const scopeSel = h("select.text", { onchange: () => syncApp() },
    SCOPES.map(([v, l]) => h("option", { value: v }, l)));
  const appIn = h("input.text.mono", { placeholder: "e.g. renewloft (optional)" });
  const appField = h("label.field.hidden",
    h("span.lbl", "App slug (optional)"),
    appIn,
    h("span.hint", "Pin to an app to allow owner alerts."));
  const errEl = h("div.form-err", { role: "alert" });

  function syncApp() {
    appField.classList.toggle("hidden", scopeSel.value !== "post");
  }
  syncApp();

  let modalRef;
  async function create() {
    errEl.textContent = "";
    const payload = { name: nameIn.value.trim() || `${scopeSel.value}-key`, scope: scopeSel.value };
    if (scopeSel.value === "post" && appIn.value.trim()) payload.app = appIn.value.trim().toLowerCase();
    try {
      const res = await post("/keys", payload);
      modalRef.close();
      showKeySnippets(res.token, res.key, cfg);
      await reload();
      return false;
    } catch (e) {
      errEl.textContent = e.detail || e.message;
      return false;
    }
  }

  modalRef = openModal({
    title: "New API key",
    body: h("form", { onsubmit: (e) => { e.preventDefault(); create(); } },
      h("label.field", h("span.lbl", "Name"), nameIn),
      h("label.field", h("span.lbl", "Scope"), scopeSel),
      appField,
      errEl),
    actions: [
      { label: "Cancel", cls: "ghost" },
      { label: "Create key", cls: "primary", busyLabel: "Creating…", fn: create },
    ],
  });
}

function showKeySnippets(token, keyMeta, cfg) {
  const origin = cfg?.public_url || location.origin;
  const claudeCmd = `claude mcp add --transport http pingdesk ${origin}/mcp --header "Authorization: Bearer ${token}"`;
  const codexToml = `[mcp_servers.pingdesk]\nurl = "${origin}/mcp"\nhttp_headers = { Authorization = "Bearer ${token}" }`;
  const curlCmd = keyMeta.scope === "post"
    ? `NOTIFY_URL=${origin}\nNOTIFY_KEY=${token}`
    : `curl -H "Authorization: Bearer ${token}" ${origin}/api/v1/overview`;

  openModal({
    title: `Key created: ${keyMeta.name}`,
    wide: true,
    body: h("div",
      h("p", { style: { marginTop: 0 } }, "Copy this key now. It won't be shown again."),
      h("div.field",
        h("span.lbl", "Token"),
        h("pre.code-block", token),
        btn("Copy key", () => copyText(token, "Key copied."), "sm", "copy")),
      keyMeta.scope !== "post" ? [
        h("div.field",
          h("span.lbl", "Claude Code"),
          h("pre.code-block", claudeCmd),
          btn("Copy Claude command", () => copyText(claudeCmd, "Command copied."), "sm", "copy")),
        h("div.field",
          h("span.lbl", "Codex config.toml"),
          h("pre.code-block", codexToml),
          btn("Copy Codex config", () => copyText(codexToml, "Codex config copied."), "sm", "copy")),
      ] : null,
      h("div.field",
        h("span.lbl", keyMeta.scope === "post" ? ".env lines" : "curl"),
        h("pre.code-block", curlCmd),
        btn("Copy", () => copyText(curlCmd, "Snippet copied."), "sm", "copy"))),
    actions: [{ label: "Done", cls: "primary" }],
  });
}

export function renderWebhooksPanel(webhooks, reload) {
  const rows = webhooks.length
    ? webhooks.map((w) => {
        const resultEl = h("div.inline-result");
        const enabledChk = h("input", {
          type: "checkbox",
          checked: Boolean(w.enabled),
          disabled: state.offline,
          "aria-label": `Enable ${w.name}`,
          onchange: async () => {
            try {
              await patch(`/webhooks/${w.id}`, { enabled: enabledChk.checked });
              toast(enabledChk.checked ? `Enabled "${w.name}".` : `Paused "${w.name}".`);
              await reload();
            } catch (e) {
              enabledChk.checked = !enabledChk.checked;
              fail(e);
            }
          },
        });
        const testBtn = btn("Test", async () => {
          testBtn.disabled = true;
          testBtn.textContent = "Testing…";
          resultEl.textContent = "";
          resultEl.className = "inline-result";
          try {
            const r = await post(`/webhooks/${w.id}/test`, {});
            if (r.ok) {
              resultEl.textContent = `Delivered · HTTP ${r.status_code ?? 200}`;
              resultEl.className = "inline-result ok";
            } else {
              resultEl.textContent = r.error || (r.status_code ? `Failed · HTTP ${r.status_code}` : "Delivery failed.");
              resultEl.className = "inline-result bad";
            }
          } catch (e) {
            resultEl.textContent = e.detail || e.message;
            resultEl.className = "inline-result bad";
          } finally {
            testBtn.disabled = state.offline;
            testBtn.textContent = "Test";
          }
        }, "sm", null, { disabled: state.offline });

        const lastStatus = w.last_status
          ? pill(w.last_http ? `${w.last_status} · HTTP ${w.last_http}` : w.last_status,
              w.last_status === "delivered" ? "ok" : w.last_status === "failed" ? "bad" : "neutral")
          : pill("Not fired yet", "neutral");

        return h("div.set-row",
          h("div.grow",
            h("div.row.wrap",
              h("strong", w.name),
              pill(w.kind, "mono"),
              pill(`min: ${w.min_priority}`, "neutral"),
              lastStatus),
            h("div.mono.muted", { style: { marginTop: "4px", fontSize: "12px" } }, safeOrigin(w)),
            w.last_error ? h("div", { style: { color: "var(--bad)", fontSize: "12.5px", marginTop: "3px" } }, w.last_error) : null,
            resultEl),
          h("div.row.wrap",
            h("label.switch", enabledChk, h("span.track")),
            testBtn,
            btn("Edit", () => openWebhookForm(w, reload), "sm", null, { disabled: state.offline }),
            btn("Delete", async () => {
              const ok = await confirmBox("Delete webhook", `Delete webhook "${w.name}"?`, "Delete", "danger");
              if (!ok) return;
              try { await del(`/webhooks/${w.id}`); toast(`Deleted "${w.name}".`); await reload(); } catch (e) { fail(e); }
            }, "sm danger", null, { disabled: state.offline })));
      })
    : [h("p.muted", { style: { margin: 0 } }, "No webhooks configured. Add one to wake an agent immediately for urgent alert kinds.")];

  return h("section.set-panel",
    h("div.set-panel-head",
      h("h2", "Webhooks (urgent kinds)"),
      btn("+ Add webhook", () => openWebhookForm(null, reload), "primary sm", null, { disabled: state.offline })),
    rows);
}

function openWebhookForm(existing, reload) {
  const isEdit = Boolean(existing);
  const nameIn = h("input.text", { value: existing?.name || "", placeholder: "e.g. Katori instant analysis", required: true });
  const kindIn = h("input.text.mono", { value: existing?.kind || "", placeholder: "katori.meal.created", required: true });
  const prioSel = h("select.text",
    ["low", "normal", "urgent"].map((p) => h("option", { value: p, selected: (existing?.min_priority || "normal") === p }, p)));
  const urlIn = h("input.text.mono", {
    type: "url",
    value: "",
    placeholder: isEdit
      ? `Saved (${safeOrigin(existing)}). Paste a new full URL to replace; changing origin clears saved token.`
      : "http://100.64.0.1:8750/api/v1/events/12/{token}",
  });
  const tokIn = h("input.text.mono", {
    type: "password",
    autocomplete: "off",
    placeholder: existing?.has_token
      ? `Saved (••••${existing.token_last4 || ""}). Leave blank to keep.`
      : "Optional bearer token",
  });
  const enChk = h("input", { type: "checkbox", checked: existing ? Boolean(existing.enabled) : true });
  const errEl = h("div.form-err", { role: "alert" });

  let dr;
  async function save() {
    errEl.textContent = "";
    const payload = {
      name: nameIn.value.trim(),
      kind: kindIn.value.trim().toLowerCase(),
      min_priority: prioSel.value,
      enabled: enChk.checked,
    };
    if (urlIn.value.trim()) payload.url = urlIn.value.trim();
    else if (!isEdit) { errEl.textContent = "Target URL is required."; urlIn.focus(); return; }
    if (tokIn.value.trim()) payload.bearer_token = tokIn.value.trim();

    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    try {
      if (isEdit) await patch(`/webhooks/${existing.id}`, payload);
      else await post("/webhooks", payload);
      toast(isEdit ? "Webhook updated." : "Webhook added.");
      dr.close();
      await reload();
    } catch (e) {
      errEl.textContent = e.detail || e.message;
    } finally {
      saveBtn.disabled = state.offline;
      saveBtn.textContent = "Save";
    }
  }

  const saveBtn = btn("Save", save, "primary", null, { disabled: state.offline });
  dr = openDrawer({
    title: isEdit ? `Edit webhook · ${existing.name}` : "Add webhook",
    body: h("form", { onsubmit: (e) => { e.preventDefault(); save(); } },
      h("label.field", h("span.lbl", "Name"), nameIn),
      h("label.field",
        h("span.lbl", "Kind"),
        kindIn,
        h("span.hint", "Exact kind like katori.meal.created, katori.*, or *")),
      h("label.field", h("span.lbl", "Minimum priority"), prioSel),
      h("label.field", h("span.lbl", "Target URL"), urlIn),
      h("label.field", h("span.lbl", "Bearer token (optional)"), tokIn),
      h("label.check", enChk, "Enabled"),
      errEl),
    footer: [btn("Cancel", () => dr.close(), "ghost"), saveBtn],
  });
}
