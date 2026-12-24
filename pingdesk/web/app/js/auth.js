// Sign in and First-run owner setup screen (#/login).
import { get, post } from "./api.js";
import { state } from "./state.js";
import { h, clear } from "./ui.js";

export async function renderAuth(appEl, { onAuthed }) {
  const st = await get("/auth/state").catch(() => ({ needs_owner: false }));
  const isSetup = Boolean(st.needs_owner);

  const nameIn = h("input.text", { autocomplete: "name", placeholder: "Your name" });
  const emailIn = h("input.text", { type: "email", autocomplete: "username", required: true, placeholder: "you@example.com" });
  const passIn = h("input.text", {
    type: "password",
    autocomplete: isSetup ? "new-password" : "current-password",
    required: true,
    minlength: isSetup ? 10 : undefined,
  });
  const errEl = h("div.form-err", { role: "alert" });
  const submitBtn = h("button.btn.primary.wide", { type: "submit" }, isSetup ? "Create account" : "Sign in");

  const notice = state.sessionExpired
    ? h("div.auth-notice", { role: "status" }, "Your session expired. Sign in again.")
    : null;

  const form = h("form", {
    novalidate: true,
    onsubmit: async (e) => {
      e.preventDefault();
      errEl.textContent = "";
      const email = emailIn.value.trim();
      const password = passIn.value;
      if (!email) { errEl.textContent = "Enter your email address."; emailIn.focus(); return; }
      if (isSetup && password.length < 10) {
        errEl.textContent = "Password must be at least 10 characters.";
        passIn.focus();
        return;
      }
      if (!password) { errEl.textContent = "Enter your password."; passIn.focus(); return; }

      submitBtn.disabled = true;
      submitBtn.textContent = isSetup ? "Creating…" : "Signing in…";
      try {
        const body = isSetup
          ? { name: nameIn.value.trim(), email, password }
          : { email, password, device: "web" };
        await post(isSetup ? "/auth/register" : "/auth/login", body);
        state.sessionExpired = false;
        state.me = null;
        await onAuthed();
      } catch (err) {
        if (err.status === 429) errEl.textContent = "Too many tries. Wait a few minutes and try again.";
        else if (err.status === 401) errEl.textContent = "Wrong email or password.";
        else if (/10\s*char/i.test(err.detail || "")) errEl.textContent = "Password must be at least 10 characters.";
        else errEl.textContent = err.detail || err.message;
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = isSetup ? "Create account" : "Sign in";
      }
    },
  },
  isSetup ? h("label.field", h("span.lbl", "Name"), nameIn) : null,
  h("label.field", h("span.lbl", "Email"), emailIn),
  h("label.field",
    h("span.lbl", "Password"),
    passIn,
    isSetup ? h("span.hint", "At least 10 characters") : null),
  errEl,
  submitBtn);

  const card = h("div.auth-card",
    h("div.auth-brand",
      h("img", { src: "/app/icon.svg", alt: "", width: 42, height: 42 }),
      h("div", h("strong", { style: { fontSize: "16px" } }, "Pingdesk"), h("div.muted", { style: { fontSize: "12.5px" } }, "One inbox for your agents."))),
    h("h1", isSetup ? "Create the owner account" : "Sign in to Pingdesk"),
    h("p.auth-slogan", isSetup ? "This first account owns your Pingdesk inbox." : "Enter your owner credentials to open your inbox."),
    notice,
    form);

  clear(appEl).append(h("div.auth-wrap", card));
  document.title = isSetup ? "Create the owner account · Pingdesk" : "Sign in · Pingdesk";
  setTimeout(() => (isSetup ? nameIn : emailIn).focus(), 20);
}
