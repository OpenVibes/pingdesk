// Apps screen (#/apps): connected apps, ingest health, pinned post keys, and notify.py download.
import { get, post, del } from "./api.js";
import { state, saveSnapshot, loadSnapshot } from "./state.js";
import {
  h, btn, icon, clear, openModal, confirmBox, skeleton, emptyState, errorState,
  toast, fail, copyText, relTime,
} from "./ui.js";

const APP_RE = /^[a-z0-9][a-z0-9_-]{0,39}$/;

export function openNewAppKeyModal({ defaultApp = "", onCreated }) {
  let nameTouched = false;
  const appInput = h("input.text.mono", {
    value: defaultApp,
    placeholder: "e.g. renewloft",
    autocomplete: "off",
    spellcheck: "false",
    oninput: () => {
      if (!nameTouched) {
        const slug = appInput.value.trim().toLowerCase();
        nameInput.value = slug ? `${slug}-app` : "";
      }
    },
  });
  const nameInput = h("input.text", {
    value: defaultApp ? `${defaultApp}-app` : "",
    placeholder: "e.g. renewloft-app",
    oninput: () => { nameTouched = true; },
  });
  const errEl = h("div.form-err", { role: "alert" });

  const body = h("form", {
    onsubmit: (e) => { e.preventDefault(); submit(); },
  },
  h("label.field",
    h("span.lbl", "App slug"),
    appInput,
    h("span.hint", "Pinned to one app so it can post owner alerts that wake agents.")),
  h("label.field",
    h("span.lbl", "Key name"),
    nameInput),
  errEl);

  let modalRef;
  async function submit() {
    errEl.textContent = "";
    const slug = appInput.value.trim().toLowerCase();
    const keyName = nameInput.value.trim() || `${slug}-app`;
    if (!APP_RE.test(slug)) {
      errEl.textContent = "App slug must use lowercase letters, digits, hyphens, or underscores.";
      appInput.focus();
      return false;
    }
    try {
      const res = await post("/keys", { name: keyName, scope: "post", app: slug });
      modalRef.close();
      showCreatedAppKey(res.token, slug);
      onCreated?.();
      return false;
    } catch (e) {
      errEl.textContent = e.detail || e.message;
      return false;
    }
  }

  modalRef = openModal({
    title: "New app key",
    body,
    actions: [
      { label: "Cancel", cls: "ghost" },
      { label: "Create key", cls: "primary", busyLabel: "Creating…", fn: submit },
    ],
  });
}

function showCreatedAppKey(token, appSlug) {
  const baseUrl = state.settings?.public_url || location.origin;
  const envBlock = `NOTIFY_URL=${baseUrl}\nNOTIFY_KEY=${token}`;
  openModal({
    title: `Post key for ${appSlug}`,
    wide: true,
    body: h("div",
      h("p", { style: { marginTop: 0 } }, "Copy this key now. It is stored as a hash and won't be shown again."),
      h("div.field",
        h("span.lbl", "API key"),
        h("pre.code-block", token),
        btn("Copy key", () => copyText(token, "Key copied."), "sm", "copy")),
      h("div.field",
        h("span.lbl", ".env snippet"),
        h("pre.code-block", envBlock),
        h("div.row.wrap",
          btn("Copy .env lines", () => copyText(envBlock, ".env lines copied."), "sm", "copy"),
          h("a.btn.sm", { href: "/notify.py", download: "notify.py" }, icon("download", 14), "Download notify.py")))),
    actions: [{ label: "Done", cls: "primary" }],
  });
}

export async function renderApps(main, { onRefreshShell }) {
  const wrap = h("div");
  const newKeyBtn = btn("+ New app key", () => openNewAppKeyModal({ onCreated: reload }), "primary", null, { disabled: state.offline });
  const head = h("div.page-head",
    h("h1", "Apps"),
    h("div.row.wrap",
      h("a.btn", { href: "/notify.py", download: "notify.py" }, icon("download", 15), "Download notify.py"),
      newKeyBtn));
  const content = h("div", skeleton(4));
  wrap.append(head, content);
  clear(main).append(wrap);

  let apps = [];

  async function reload() {
    try {
      const res = await get("/apps");
      apps = res.apps || [];
      state.apps = apps;
      saveSnapshot("apps", { apps });
      onRefreshShell?.();
      draw();
    } catch (e) {
      const snap = loadSnapshot("apps");
      if (state.offline && snap?.data) {
        apps = snap.data.apps || [];
        state.apps = apps;
        draw();
      } else {
        clear(content).append(errorState(e.detail || e.message, reload));
        if (!state.offline) fail(e, reload);
      }
    }
  }

  async function revokeKey(k) {
    if (state.offline) return;
    const ok = await confirmBox(
      "Revoke key",
      `Revoke key "${k.name}"? This app won't be able to post until updated.`,
      "Revoke",
      "danger",
    );
    if (!ok) return;
    try {
      await del(`/keys/${k.id}`);
      toast(`Revoked key "${k.name}".`);
      await reload();
    } catch (e) {
      fail(e);
    }
  }

  function draw() {
    newKeyBtn.disabled = state.offline;
    clear(content);

    if (!apps.length) {
      content.append(emptyState(
        "No apps connected yet.",
        "Create a post key and copy notify.py into an app to start receiving alerts.",
        btn("+ New app key", () => openNewAppKeyModal({ onCreated: reload }), "primary", null, { disabled: state.offline }),
      ));
      return;
    }

    content.append(h("div.apps-grid", apps.map((a) => {
      const lastLine = a.last_alert_at ? `Last alert ${relTime(a.last_alert_at)}` : "Never posted";
      const keys = a.keys || [];
      return h("article.app-card",
        h("div.app-card-head",
          h("span.app-card-title", a.app),
          h("span.muted", { style: { fontSize: "13px" } }, lastLine)),
        h("div.app-stats",
          h("span.app-stat", h("strong", a.open ?? 0), h("span.muted", "Open")),
          h("span.app-stat", h("strong", a.resolved_24h ?? 0), h("span.muted", "24h resolved")),
          h("span.app-stat", h("strong", a.info_24h ?? 0), h("span.muted", "24h info"))),
        a.rejected_24h > 0
          ? h("p.app-alert-line.bad", `${a.rejected_24h} rejected in 24h: ${a.last_rejected_error || "invalid payload"}`)
          : null,
        !a.last_alert_at
          ? h("p.app-alert-line.wait", "Waiting for first alert. Check NOTIFY_URL and NOTIFY_KEY in the app.")
          : null,
        h("div.app-keys",
          h("div.app-keys-head",
            h("span", "Post keys"),
            btn("+ Key", () => openNewAppKeyModal({ defaultApp: a.app, onCreated: reload }), "sm", null, { disabled: state.offline })),
          keys.length
            ? keys.map((k) => h("div.key-row",
                h("div.grow",
                  h("div.row.wrap",
                    h("strong", k.name),
                    h("span.mono.muted", `${k.prefix}…`)),
                  h("div.muted", { style: { fontSize: "12.5px" } }, `Last used ${relTime(k.last_used_at)}`)),
                btn("Revoke", () => revokeKey(k), "sm danger", null, { disabled: state.offline })))
            : h("p.muted", { style: { margin: "4px 0 0", fontSize: "13px" } }, "No pinned post keys yet.")));
    })));
  }

  await reload();
  return { reload };
}
