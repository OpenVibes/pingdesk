// Alert detail drawer (desktop) / full-height sheet (phone) for #/alert/<id>.
import { get, post } from "./api.js";
import { state } from "./state.js";
import {
  h, btn, pill, openDrawer, skeleton, errorState, toast, fail, copyText,
  fmtDateTime, leaseLeft, statusLabel, mailChip,
} from "./ui.js";

export function openAlertDetail(alertId, { onChanged, onOpenPlaybook, onClose }) {
  let current = null;
  let timer = null;
  let closed = false;

  const drawer = openDrawer({
    title: `Alert #${alertId}`,
    body: skeleton(4),
    onclose: () => {
      closed = true;
      clearInterval(timer);
      onClose?.();
    },
  });

  async function load() {
    drawer.setBody(skeleton(4));
    drawer.setFooter(null);
    try {
      const data = await get(`/alerts/${encodeURIComponent(alertId)}`);
      if (closed) return;
      current = data;
      render();
    } catch (e) {
      if (closed) return;
      drawer.setBody(errorState(e.detail || e.message, load));
    }
  }

  async function act(endpoint, doneMsg, extra = {}) {
    if (!current || state.offline) return;
    const a = current.alert;
    const body = { ...extra };
    if (a.revision != null) body.if_revision = a.revision;
    try {
      await post(`/alerts/${a.id}/${endpoint}`, body);
      toast(doneMsg);
      onChanged?.();
      await load();
    } catch (e) {
      if (e.status === 409) {
        toast("This alert changed since you loaded it.", { bad: true });
        await load();
      } else {
        fail(e);
      }
    }
  }

  function render() {
    clearInterval(timer);
    const { alert: a, playbook: pb, deliveries = [] } = current;
    const tz = state.settings?.tz;

    const headPills = [
      pill(statusLabel(a.status), a.status),
      a.stuck ? pill("Stuck", "bad") : null,
      pill(a.priority[0].toUpperCase() + a.priority.slice(1), a.priority === "urgent" ? "urgent" : "neutral"),
      a.count > 1 ? pill(`×${a.count}`, "mono") : null,
    ];
    drawer.setTitle(headPills, `Alert #${a.id}`);

    const actorLine = a.actor
      ? `${a.actor.type} · ${a.actor.name}${a.actor.via && a.actor.via !== a.actor.name ? ` (${a.actor.via})` : ""}`
      : "Unknown";

    const dl = h("dl.detail-dl",
      h("dt", "App"), h("dd.mono", a.app),
      h("dt", "Kind"), h("dd.mono", a.kind),
      a.object ? [h("dt", "Object"), h("dd.mono", a.object)] : null,
      h("dt", "Actor"), h("dd", actorLine),
      h("dt", "First seen"), h("dd", fmtDateTime(a.first_at || a.created_at, tz)),
      h("dt", "Last seen"), h("dd", fmtDateTime(a.last_at || a.updated_at, tz)),
      a.resolved_by ? [h("dt", a.status === "dismissed" ? "Dismissed by" : "Resolved by"), h("dd", `${a.resolved_by} · ${fmtDateTime(a.resolved_at, tz)}`)] : null,
    );

    const summaryBox = h("div.detail-box",
      h("h3", "Summary"),
      h("p", a.summary),
    );

    // Lease info when claimed
    let leaseEl = null;
    if (a.status === "claimed") {
      const leaseSpan = h("p");
      const updateLease = () => {
        const left = leaseLeft(a.lease_until);
        leaseSpan.textContent = left.expired
          ? `Claimed by ${a.claimed_by || "agent"} · lease expiring`
          : `Claimed by ${a.claimed_by || "agent"} · expires in ${left.text.replace(/ left$/, "")}`;
      };
      updateLease();
      timer = setInterval(updateLease, 15000);
      leaseEl = h("div.detail-box", h("h3", "Active lease"), leaseSpan);
    }

    // Question + details (needs_me) with inline "Your answer" form when waiting on owner
    let questionBox = null;
    if (a.question) {
      const mc = mailChip(a.mail_status);
      let replyForm = null;
      if (a.status === "needs_me") {
        const ansIn = h("input.text", {
          type: "text",
          placeholder: "Your answer",
          "aria-label": "Your answer",
          disabled: state.offline,
          maxlength: 2000,
        });
        const errEl = h("div.answer-err", { role: "alert" });
        const sendBtn = h("button.btn.primary", { type: "submit", disabled: state.offline }, "Send to the agents");
        replyForm = h("form.answer-form", {
          style: { marginTop: "10px" },
          onsubmit: async (e) => {
            e.preventDefault();
            errEl.textContent = "";
            const val = ansIn.value.trim();
            if (!val) { errEl.textContent = "Write a short answer first."; ansIn.focus(); return; }
            sendBtn.disabled = true;
            sendBtn.textContent = "Sending…";
            await act("reopen", "Answer sent to the agents.", { answer: val });
          },
        },
        h("div.answer-row", ansIn, sendBtn),
        errEl);
      }

      questionBox = h("div.detail-box",
        h("div.row-between", { style: { marginBottom: "6px" } },
          h("h3", { style: { margin: 0 } }, "Agent question"),
          a.status === "needs_me" ? pill(mc.text, mc.cls) : null),
        h("p", { style: { fontWeight: "600" } }, a.question),
        a.details ? h("p.muted", { style: { marginTop: "8px" } }, a.details) : null,
        a.mail_error ? h("p", { style: { marginTop: "8px", color: "var(--bad)", fontSize: "12.5px" } }, `Mail error: ${a.mail_error}`) : null,
        replyForm);
    }

    // Saved owner answer
    const answerBox = a.answer
      ? h("div.detail-box",
          h("div.row-between", { style: { marginBottom: "6px" } },
            h("h3", { style: { margin: 0 } }, "Your answer"),
            a.answered_at ? h("span.muted", { style: { fontSize: "12px" } }, fmtDateTime(a.answered_at, tz)) : null),
          h("p", a.answer))
      : null;

    const noteBox = a.note ? h("div.detail-box", h("h3", a.status === "dismissed" ? "Dismiss note" : "Agent note"), h("p", a.note)) : null;

    // Stuck or release history
    let stuckOrReleaseBox = null;
    if (a.stuck) {
      const tries = a.failed_count || (a.release_count || 0) + (a.expired_count || 0) || 5;
      const reason = a.last_failure_reason || a.last_release_reason || "No reason was recorded.";
      const smc = a.stuck_mail_status && a.stuck_mail_status !== "none" && a.stuck_mail_status !== "off"
        ? mailChip(a.stuck_mail_status) : null;
      stuckOrReleaseBox = h("div.detail-box",
        h("div.row-between", { style: { marginBottom: "6px" } },
          h("h3", { style: { margin: 0, color: "var(--bad)" } }, `Stuck after ${tries} ${tries === 1 ? "try" : "tries"}`),
          smc ? pill(smc.text, smc.cls) : null),
        h("p", reason));
    } else if (a.release_count > 0) {
      stuckOrReleaseBox = h("div.detail-box",
        h("h3", `Released ×${a.release_count}`),
        h("p", a.last_release_reason || "Released without a reason."));
    }

    // Fetch payload or blocked notice
    let fetchEl = null;
    if (a.fetch_blocked) {
      fetchEl = h("div.detail-box",
        h("h3", "Fetch payload"),
        h("p.muted", "Fetch omitted: tool not allowed by playbook."));
    } else if (a.fetch) {
      const pretty = JSON.stringify(a.fetch, null, 2);
      fetchEl = h("details.fetch-box",
        h("summary", h("span", "Fetch payload"), h("span.mono.muted", a.fetch.tool || "JSON")),
        h("div.fetch-body",
          h("pre.code-block", pretty),
          btn("Copy", () => copyText(pretty, "Fetch JSON copied."), "sm", "copy")));
    }

    // Webhook deliveries
    let delivBox = null;
    if (deliveries.length) {
      delivBox = h("div.detail-box",
        h("h3", "Webhook deliveries"),
        h("div", { style: { display: "grid", gap: "8px" } },
          deliveries.map((d) => {
            const tries = `${d.attempts || 0} ${d.attempts === 1 ? "try" : "tries"}`;
            const httpPart = d.http_status ? ` · HTTP ${d.http_status}` : "";
            return h("div",
              h("div.row.wrap",
                h("strong", { style: { fontSize: "13px" } }, d.webhook_name || `Webhook #${d.webhook_id}`),
                pill(d.status, d.status === "delivered" ? "ok" : d.status === "failed" ? "bad" : "neutral"),
                h("span.muted.mono", { style: { fontSize: "12px" } }, `${httpPart ? httpPart.slice(3) + " · " : ""}${tries}`)),
              d.error ? h("div", { style: { color: "var(--bad)", fontSize: "12.5px", marginTop: "3px" } }, d.error) : null);
          })));
    }

    drawer.setBody([summaryBox, questionBox, answerBox, noteBox, leaseEl, stuckOrReleaseBox, dl, fetchEl, delivBox]);

    const off = state.offline;
    const foot = [
      btn(pb ? "View playbook" : "Write playbook", () => {
        onOpenPlaybook?.(a.kind, pb || { kind: a.kind, app: a.app, sample_summary: a.summary });
      }, "left", "book", { disabled: !pb && off }),
    ];

    if (a.stuck) {
      const retryBtn = btn("Try again", async () => {
        retryBtn.disabled = true;
        retryBtn.textContent = "Sending…";
        await act("reopen", "Sent back to the agents.");
      }, "primary", null, { disabled: off });
      foot.push(retryBtn);
    } else if (["resolved", "dismissed"].includes(a.status)) {
      const reopenBtn = btn("Reopen", async () => {
        reopenBtn.disabled = true;
        reopenBtn.textContent = "Reopening…";
        await act("reopen", "Alert reopened.");
      }, "", null, { disabled: off });
      foot.push(reopenBtn);
    }

    if (["open", "claimed", "needs_me"].includes(a.status)) {
      const dismissBtn = btn("Dismiss", async () => {
        dismissBtn.disabled = true;
        dismissBtn.textContent = "Dismissing…";
        await act("dismiss", "Alert dismissed.");
      }, a.status === "needs_me" ? "ghost" : "danger", null, { disabled: off });
      foot.push(dismissBtn);
    }

    drawer.setFooter(foot);
  }

  load();
  return drawer;
}
