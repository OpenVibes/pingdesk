// Settings screen (#/settings): 5 flat panels for API keys, Webhooks, Ping Mail, Defaults, and Account.
import { get, post, patch } from "./api.js";
import { state, onState, getTheme, setTheme, clearSnapshots } from "./state.js";
import { h, btn, clear, confirmBox, skeleton, errorState, toast, fail } from "./ui.js";
import { renderKeysPanel, renderWebhooksPanel } from "./settings-access.js";

export async function renderSettings(main, { onSignedOut }) {
  const wrap = h("div");
  const head = h("div.page-head", h("h1", "Settings"));
  const stack = h("div.settings-stack", skeleton(5));
  wrap.append(head, stack);
  clear(main).append(wrap);

  let keys = [];
  let webhooks = [];
  let cfg = state.settings;
  let syncThemeControl = null;
  const offTheme = onState((reason) => {
    if (reason === "theme") syncThemeControl?.();
  });

  async function reload() {
    if (state.offline) {
      draw();
      return;
    }
    try {
      const [kRes, wRes, sRes] = await Promise.all([
        get("/keys"),
        get("/webhooks"),
        get("/settings"),
      ]);
      keys = kRes.keys || [];
      webhooks = wRes.webhooks || [];
      cfg = sRes;
      state.settings = sRes;
      draw();
    } catch (e) {
      clear(stack).append(errorState(e.detail || e.message, reload));
      if (!state.offline) fail(e, reload);
    }
  }

  // ---------------- Panel 3: Ping Mail (for "Needs you")
  function renderMailPanel() {
    const m = cfg?.mail || {};
    const enChk = h("input", { type: "checkbox", checked: Boolean(m.enabled), disabled: state.offline });
    const urlIn = h("input.text.mono", {
      type: "url",
      value: m.url || "",
      placeholder: "http://100.64.0.1:8770",
      disabled: state.offline,
    });
    const keyIn = h("input.text.mono", {
      type: "password",
      autocomplete: "off",
      placeholder: m.key_last4 ? `Saved (••••${m.key_last4}). Leave blank to keep.` : "Ping Mail send key",
      disabled: state.offline,
    });
    const statusText = m.enabled
      ? (m.ok ? "Connected" : (m.error || "Enabled. Test connection."))
      : (m.url ? "Paused" : "Not configured");
    const statusEl = h("div.inline-result" + (m.ok ? ".ok" : m.error ? ".bad" : ""), statusText);

    const saveBtn = btn("Save & test", async () => {
      saveBtn.disabled = true;
      saveBtn.textContent = "Saving…";
      try {
        const mailPatch = { enabled: enChk.checked, url: urlIn.value.trim() };
        if (keyIn.value.trim()) mailPatch.key = keyIn.value.trim();
        cfg = await patch("/settings", { mail: mailPatch });
        state.settings = cfg;
        keyIn.value = "";
        toast("Ping Mail settings saved.");
        draw();
      } catch (e) {
        statusEl.textContent = e.detail || e.message;
        statusEl.className = "inline-result bad";
      } finally {
        saveBtn.disabled = state.offline;
        saveBtn.textContent = "Save & test";
      }
    }, "primary", null, { disabled: state.offline });

    const testBtn = btn("Test now", async () => {
      testBtn.disabled = true;
      testBtn.textContent = "Testing…";
      try {
        const r = await post("/settings/mail/test", {});
        statusEl.textContent = r.ok ? "Connected" : (r.error || "Connection failed.");
        statusEl.className = "inline-result " + (r.ok ? "ok" : "bad");
      } catch (e) {
        statusEl.textContent = e.detail || e.message;
        statusEl.className = "inline-result bad";
      } finally {
        testBtn.disabled = state.offline;
        testBtn.textContent = "Test now";
      }
    }, "", null, { disabled: state.offline });

    return h("section.set-panel",
      h("div.set-panel-head",
        h("h2", 'Ping Mail (for "Needs you")'),
        h("label.switch", enChk, h("span.track"), h("span", { style: { fontSize: "13px", fontWeight: "500" } }, "Enable Ping Mail"))),
      h("div.set-grid-2",
        h("label.field",
          h("span.lbl", "Server URL"),
          urlIn,
          h("span.hint", "Changing origin clears the retained key.")),
        h("label.field", h("span.lbl", "Send key"), keyIn)),
      h("div.row.wrap", saveBtn, testBtn),
      statusEl);
  }

  // ---------------- Panel 4: Defaults
  function renderDefaultsPanel() {
    const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [cfg.tz || "UTC"];
    const curTz = cfg.tz || "UTC";
    if (!zones.includes(curTz)) zones.unshift(curTz);

    const tzSel = h("select.text", { disabled: state.offline },
      zones.map((z) => h("option", { value: z, selected: z === curTz }, z)));
    const foldIn = h("input.text", { type: "number", min: 0, max: 86400, value: cfg.fold_seconds ?? 600, disabled: state.offline });
    const leaseIn = h("input.text", { type: "number", min: 60, max: 3600, value: cfg.default_lease_seconds ?? 900, disabled: state.offline });
    const retIn = h("input.text", { type: "number", min: 1, max: 3650, value: cfg.retention_days ?? 30, disabled: state.offline });
    const pubIn = h("input.text.mono", { type: "url", value: cfg.public_url || "", placeholder: "http://100.64.0.1:8650", disabled: state.offline });
    const errEl = h("div.form-err", { role: "alert" });

    const saveBtn = btn("Save defaults", async () => {
      errEl.textContent = "";
      saveBtn.disabled = true;
      saveBtn.textContent = "Saving…";
      try {
        cfg = await patch("/settings", {
          tz: tzSel.value,
          fold_seconds: Number(foldIn.value),
          default_lease_seconds: Number(leaseIn.value),
          retention_days: Number(retIn.value),
          public_url: pubIn.value.trim(),
        });
        state.settings = cfg;
        toast("Defaults saved.");
      } catch (e) {
        errEl.textContent = e.detail || e.message;
      } finally {
        saveBtn.disabled = state.offline;
        saveBtn.textContent = "Save defaults";
      }
    }, "primary", null, { disabled: state.offline });

    return h("section.set-panel",
      h("div.set-panel-head", h("h2", "Defaults")),
      h("div.set-grid-2",
        h("label.field", h("span.lbl", "Time zone"), tzSel),
        h("label.field", h("span.lbl", "Public URL"), pubIn),
        h("label.field", h("span.lbl", "Fold window (seconds)"), foldIn),
        h("label.field", h("span.lbl", "Default lease (seconds)"), leaseIn),
        h("label.field", h("span.lbl", "Retention (days)"), retIn)),
      errEl,
      saveBtn);
  }

  // ---------------- Panel 5: Account (plus theme & sign out for phone reachability)
  function renderAccountPanel() {
    const nameIn = h("input.text", { value: state.me?.name || "", disabled: state.offline });
    const curPass = h("input.text", { type: "password", autocomplete: "current-password", disabled: state.offline });
    const newPass = h("input.text", { type: "password", autocomplete: "new-password", minlength: 10, disabled: state.offline });
    const passErr = h("div.form-err", { role: "alert" });

    const saveNameBtn = btn("Save", async () => {
      saveNameBtn.disabled = true;
      saveNameBtn.textContent = "Saving…";
      try {
        const r = await patch("/auth/me", { name: nameIn.value.trim() });
        state.me = r.user;
        toast("Display name updated.");
      } catch (e) {
        fail(e);
      } finally {
        saveNameBtn.disabled = state.offline;
        saveNameBtn.textContent = "Save";
      }
    }, "", null, { disabled: state.offline });

    const passBtn = btn("Change password", async () => {
      passErr.textContent = "";
      if (newPass.value.length < 10) {
        passErr.textContent = "Password must be at least 10 characters.";
        newPass.focus();
        return;
      }
      passBtn.disabled = true;
      passBtn.textContent = "Saving…";
      try {
        await post("/auth/password", { current: curPass.value, new: newPass.value });
        curPass.value = "";
        newPass.value = "";
        toast("Password changed. Other sessions were signed out.");
      } catch (e) {
        passErr.textContent = e.detail || e.message;
      } finally {
        passBtn.disabled = state.offline;
        passBtn.textContent = "Change password";
      }
    }, "", null, { disabled: state.offline });

    const darkChk = h("input", {
      type: "checkbox",
      checked: getTheme() === "dark",
      onchange: () => {
        setTheme(darkChk.checked ? "dark" : "light");
        themeLabel.textContent = darkChk.checked ? "Dark" : "Light";
      },
    });
    const themeLabel = h("span", { style: { fontSize: "13px" } }, getTheme() === "dark" ? "Dark" : "Light");
    syncThemeControl = () => {
      const dark = getTheme() === "dark";
      darkChk.checked = dark;
      themeLabel.textContent = dark ? "Dark" : "Light";
    };

    const outAllBtn = btn("Sign out everywhere", async () => {
      const ok = await confirmBox("Sign out everywhere", "Sign out every browser and revoke all API keys?", "Sign out everywhere", "danger");
      if (!ok) return;
      try {
        await post("/auth/logout-all", {});
        clearSnapshots();
        onSignedOut?.();
      } catch (e) {
        fail(e);
      }
    }, "danger", null, { disabled: state.offline });

    const signOutBtn = btn("Sign out", async () => {
      try { await post("/auth/logout", {}); } catch {}
      clearSnapshots();
      onSignedOut?.();
    }, "");

    return h("section.set-panel",
      h("div.set-panel-head",
        h("h2", "Account"),
        h("span.mono.muted", state.me?.email || "")),
      h("div.row.wrap", { style: { alignItems: "flex-end", marginBottom: "16px" } },
        h("label.field.grow", { style: { marginBottom: 0 } }, h("span.lbl", "Display name"), nameIn),
        saveNameBtn),
      h("div.set-grid-2",
        h("label.field", h("span.lbl", "Current password"), curPass),
        h("label.field", h("span.lbl", "New password"), newPass, h("span.hint", "At least 10 characters"))),
      passErr,
      h("div.row.wrap", { style: { marginBottom: "18px" } }, passBtn),
      h("div.set-row",
        h("div", h("strong", "Theme"), h("div.muted", { style: { fontSize: "12.5px" } }, "Light paper is default; dark is optional.")),
        h("label.switch", darkChk, h("span.track"), themeLabel)),
      h("div.set-row",
        h("div", h("strong", "Sessions & keys"), h("div.muted", { style: { fontSize: "12.5px" } }, "Sign out of this browser or revoke every browser and API key.")),
        h("div.row.wrap", signOutBtn, outAllBtn)));
  }

  function draw() {
    clear(stack);
    stack.append(
      renderKeysPanel(keys, cfg, reload),
      renderWebhooksPanel(webhooks, reload),
      renderMailPanel(),
      renderDefaultsPanel(),
      renderAccountPanel(),
    );
  }

  await reload();
  return { reload, cleanup: () => offTheme() };
}
