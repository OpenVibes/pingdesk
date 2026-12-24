// Feed screen (#/feed): answers in three seconds whether anything needs you or is stuck.
import { get, post } from "./api.js";
import { state, saveSnapshot, loadSnapshot } from "./state.js";
import {
  h, btn, pill, icon, clear, skeleton, emptyState, errorState, toast, fail,
  relTime, leaseLeft, shortKind, mailChip, statusLabel,
} from "./ui.js";

function statusSentence(ov) {
  const q = ov.needs_me_total || 0;
  const st = ov.stuck_total || 0;
  const nk = ov.new_kinds_count || 0;
  const op = ov.open_total || 0;
  const cl = ov.claimed_total || 0;

  if (q === 0 && st === 0 && nk === 0 && op === 0 && cl === 0) {
    return [h("span", "All quiet.")];
  }
  const parts = [];
  if (q > 0) {
    parts.push(h("span.st-warn", q === 1 ? "One question for you." : `${q} questions for you.`));
  }
  if (st > 0) {
    parts.push(h("span.st-bad", st === 1 ? "One alert is stuck." : `${st} alerts are stuck.`));
  }
  if (q === 0 && st === 0 && nk > 0) {
    parts.push(h("span.st-accent", nk === 1 ? "One new kind needs a playbook." : `${nk} new kinds need a playbook.`));
    parts.push(h("span.st-calm", "Nothing is stuck."));
  } else if (q > 0 && st === 0) {
    parts.push(h("span.st-calm", "Nothing is stuck."));
  } else if (q === 0 && st === 0) {
    parts.push(h("span", "Nothing needs you."));
    parts.push(h("span.st-calm", "Nothing is stuck."));
  }
  return parts.flatMap((node, i) => (i === 0 ? [node] : [" ", node]));
}

export async function renderFeed(main, { go, onOpenAlert, onOpenPlaybook, onRefreshShell }) {
  const wrap = h("div");
  clear(main).append(wrap);
  wrap.append(skeleton(5));

  let feedData = null;
  let leaseTimer = null;

  async function reload() {
    try {
      const [overview, needsRes, openRes, claimedRes, resolvedRes] = await Promise.all([
        get("/overview"),
        get("/alerts?status=needs_me&limit=50"),
        get("/alerts?status=open&limit=100"),
        get("/alerts?status=claimed&limit=50"),
        get("/alerts?status=resolved,dismissed&from=yesterday&limit=25"),
      ]);
      const dayAgo = Date.now() - 86400 * 1000;
      const recentResolved = (resolvedRes.alerts || [])
        .filter((a) => Date.parse(a.resolved_at || a.updated_at || 0) >= dayAgo)
        .slice(0, 10);

      feedData = {
        overview,
        needsMe: needsRes.alerts || [],
        open: openRes.alerts || [],
        claimed: claimedRes.alerts || [],
        resolved: recentResolved,
      };
      state.overview = overview;
      saveSnapshot("overview", overview);
      saveSnapshot("feed", feedData);
      onRefreshShell?.();
      draw();
    } catch (e) {
      const snap = loadSnapshot("feed");
      if (state.offline && snap?.data) {
        feedData = snap.data;
        if (feedData.overview) state.overview = feedData.overview;
        onRefreshShell?.();
        draw();
      } else {
        clear(wrap).append(errorState(e.detail || e.message, reload));
        if (!state.offline) fail(e, reload);
      }
    }
  }

  async function dismissAlert(alert, triggerBtn = null) {
    if (state.offline) return;
    if (triggerBtn) triggerBtn.disabled = true;
    const body = alert.revision != null ? { if_revision: alert.revision } : {};
    try {
      const res = await post(`/alerts/${alert.id}/dismiss`, body);
      const nextRev = res?.alert?.revision;
      toast("Alert dismissed.", {
        action: {
          label: "Undo",
          fn: async () => {
            try {
              const undoBody = nextRev != null ? { if_revision: nextRev } : {};
              await post(`/alerts/${alert.id}/reopen`, undoBody);
              toast("Alert reopened.");
              await reload();
            } catch (err) {
              fail(err);
              await reload();
            }
          },
        },
      });
      await reload();
    } catch (e) {
      if (e.status === 409) toast("This alert changed since you loaded it.", { bad: true });
      else fail(e);
      await reload();
    }
  }

  async function tryAgain(alert, triggerBtn = null) {
    if (state.offline) return;
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "Sending…";
    }
    const body = alert.revision != null ? { if_revision: alert.revision } : {};
    try {
      await post(`/alerts/${alert.id}/reopen`, body);
      toast("Sent back to the agents.");
      await reload();
    } catch (e) {
      if (e.status === 409) toast("This alert changed since you loaded it.", { bad: true });
      else fail(e);
      await reload();
    }
  }

  async function sendAnswer(alert, answer, sendBtn, errEl) {
    if (state.offline) return;
    errEl.textContent = "";
    const text = answer.trim();
    if (!text) {
      errEl.textContent = "Write a short answer first.";
      return false;
    }
    sendBtn.disabled = true;
    sendBtn.textContent = "Sending…";
    const body = { answer: text };
    if (alert.revision != null) body.if_revision = alert.revision;
    try {
      await post(`/alerts/${alert.id}/reopen`, body);
      toast("Answer sent to the agents.");
      await reload();
      return true;
    } catch (e) {
      if (e.status === 409) {
        toast("This alert changed since you loaded it.", { bad: true });
        await reload();
      } else {
        errEl.textContent = e.detail || e.message;
        sendBtn.disabled = state.offline;
        sendBtn.textContent = "Send to the agents";
      }
      return false;
    }
  }

  function scrollToSection(id) {
    const el = document.getElementById(id);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function draw() {
    clearInterval(leaseTimer);
    clear(wrap);
    if (!feedData) return;

    const { overview: ov, needsMe, open, claimed, resolved } = feedData;
    const newKindsSet = new Set((ov.new_kinds || []).map((k) => k.kind));
    const stuckReasonMap = new Map((ov.stuck || []).map((s) => [s.id, s.reason || ""]));
    const stuckAlerts = open.filter((a) => a.stuck);
    const activeOpen = open.filter((a) => !a.stuck);
    const stuckTotal = ov.stuck_total ?? stuckAlerts.length;

    // 1. Three-second status desk: one plain sentence + small ink counts
    const countItems = [
      { val: ov.needs_me_total || 0, lab: "Questions", fn: () => scrollToSection("sec-needs") },
      { val: stuckTotal, lab: "Stuck", fn: () => scrollToSection("sec-stuck") },
      { val: activeOpen.length, lab: "Open", fn: () => scrollToSection("sec-open") },
      { val: ov.claimed_total || 0, lab: "Claimed", fn: () => scrollToSection("sec-claimed") },
      { val: ov.new_kinds_count || 0, lab: "New kinds", fn: () => go("#/playbooks") },
    ];

    const desk = h("section.status-desk", { "aria-label": "Inbox status" },
      h("div.status-lead", h("p.status-line", statusSentence(ov))),
      h("div.status-counts", countItems.map((c) => h("button.cnt-btn" + (c.val === 0 ? ".zero" : ""), {
        type: "button",
        onclick: c.fn,
      }, h("span.val", c.val), h("span.lab", c.lab)))));
    wrap.append(desk);

    const noActive = !needsMe.length && !stuckAlerts.length && !activeOpen.length && !claimed.length;

    // 2. Needs you (questions from agents, with inline "Your answer" + "Send to the agents")
    if (needsMe.length) {
      const sec = h("section.section#sec-needs",
        h("div.sec-head", h("h2", `Needs you (${needsMe.length})`)),
        h("div.needs-grid", needsMe.map((a) => {
          const mc = mailChip(a.mail_status);
          const ansInput = h("input.text", {
            type: "text",
            placeholder: "Your answer",
            "aria-label": "Your answer",
            disabled: state.offline,
            maxlength: 2000,
          });
          const errEl = h("div.answer-err", { role: "alert" });
          const sendBtn = h("button.btn.primary", { type: "submit", disabled: state.offline }, "Send to the agents");
          const dismissBtn = btn("Dismiss", () => dismissAlert(a, dismissBtn), "sm ghost", null, { disabled: state.offline });

          const form = h("form.answer-form", {
            onsubmit: async (e) => {
              e.preventDefault();
              const ok = await sendAnswer(a, ansInput.value, sendBtn, errEl);
              if (ok === false && !ansInput.value.trim()) ansInput.focus();
            },
          },
          h("div.answer-row", ansInput, sendBtn),
          errEl,
          h("div.needs-actions",
            dismissBtn,
            btn("Details", () => onOpenAlert(a.id), "sm ghost")));

          return h("article.needs-card",
            h("div.needs-top",
              pill("Needs you", "needs_me"),
              h("span.mono.muted", `${a.app} · ${shortKind(a.kind, a.app)}`),
              h("span.grow"),
              pill(mc.text, mc.cls),
              h("span.muted", { style: { fontSize: "12px" } }, relTime(a.updated_at || a.last_at))),
            h("p.needs-question", a.question || a.summary),
            a.question && a.summary ? h("p.needs-summary", a.summary) : null,
            a.details ? h("p.needs-details", a.details) : null,
            form);
        })));
      wrap.append(sec);
    }

    // 3. Stuck alerts (right after questions: last reason, how many tries, one "Try again" button)
    if (stuckAlerts.length) {
      const sec = h("section.section#sec-stuck",
        h("div.sec-head", h("h2", `Stuck (${stuckAlerts.length})`)),
        h("div.needs-grid", stuckAlerts.map((a) => {
          const tries = a.failed_count || (a.release_count || 0) + (a.expired_count || 0) || 5;
          const reason = a.last_failure_reason || stuckReasonMap.get(a.id) || a.last_release_reason || "No reason was recorded.";
          const smc = a.stuck_mail_status && a.stuck_mail_status !== "none" && a.stuck_mail_status !== "off"
            ? mailChip(a.stuck_mail_status) : null;
          const retryBtn = btn("Try again", () => tryAgain(a, retryBtn), "sm primary", null, { disabled: state.offline });

          return h("article.stuck-card",
            h("div.needs-top",
              pill("Stuck", "bad"),
              h("span.mono.muted", `${a.app} · ${shortKind(a.kind, a.app)}`),
              a.object ? pill(a.object, "mono") : null,
              h("span.grow"),
              smc ? pill(smc.text, smc.cls) : null,
              h("span.muted", { style: { fontSize: "12px" } }, relTime(a.updated_at || a.last_at))),
            h("button.stuck-title-btn", { type: "button", onclick: () => onOpenAlert(a.id) }, a.summary),
            h("p.stuck-reason", reason),
            h("div.stuck-foot",
              h("span.muted", { style: { fontSize: "13px", fontWeight: "500" } }, `${tries} ${tries === 1 ? "try" : "tries"}`),
              retryBtn));
        })));
      wrap.append(sec);
    }

    // 4. Open (non-stuck, grouped by app, urgent apps first)
    if (activeOpen.length) {
      const byApp = new Map();
      for (const a of activeOpen) {
        if (!byApp.has(a.app)) byApp.set(a.app, []);
        byApp.get(a.app).push(a);
      }
      const groups = [...byApp.entries()].sort(([appA, listA], [appB, listB]) => {
        const urgA = listA.filter((x) => x.priority === "urgent").length;
        const urgB = listB.filter((x) => x.priority === "urgent").length;
        if (urgB !== urgA) return urgB - urgA;
        return appA.localeCompare(appB);
      });

      const groupNodes = groups.map(([appName, list]) => {
        const urgentCnt = list.filter((x) => x.priority === "urgent").length;
        const collapsed = state.collapsedApps.has(appName);
        const listEl = h("div.alert-list" + (collapsed ? ".hidden" : ""), list.map((a) => {
          const unmapped = newKindsSet.has(a.kind);
          const subItems = [];
          if (a.answer) {
            subItems.push(pill("Answered", "ok"));
            subItems.push(h("span.muted", `Your answer: ${a.answer}`));
          }
          if (a.release_count > 0) {
            subItems.push(h("span.release-note", `Released ×${a.release_count}: ${a.last_release_reason || "retry later"}`));
          }
          if (unmapped) {
            subItems.push(h("button.chip-btn", {
              type: "button",
              disabled: state.offline,
              onclick: (e) => {
                e.stopPropagation();
                onOpenPlaybook(a.kind, { kind: a.kind, app: a.app, sample_summary: a.summary });
              },
            }, "No playbook"));
          }

          const quickDismiss = btn("Dismiss", (e) => {
            e.stopPropagation();
            dismissAlert(a, quickDismiss);
          }, "sm ghost hover-dismiss", null, { disabled: state.offline });

          return h("div.alert-row",
            h("button.alert-row-main", {
              type: "button",
              onclick: () => onOpenAlert(a.id),
            },
            h("div.alert-line",
              a.priority === "urgent" ? h("span.urgent-dot", { title: "Urgent", "aria-label": "Urgent" }) : null,
              h("span.alert-kind", shortKind(a.kind, a.app)),
              h("span.alert-summary", a.summary),
              h("span.alert-meta",
                a.object ? pill(a.object, "mono") : null,
                a.count > 1 ? pill(`×${a.count}`, "mono") : null,
                h("time", { dateTime: a.last_at || a.created_at }, relTime(a.last_at || a.created_at)))),
            subItems.length ? h("div.alert-sub", subItems) : null),
            quickDismiss);
        }));

        const box = h("div.app-group" + (collapsed ? ".collapsed" : ""));
        const headBtn = h("button.app-head", {
          type: "button",
          "aria-expanded": String(!collapsed),
          onclick: () => {
            const nowCollapsed = !box.classList.contains("collapsed");
            box.classList.toggle("collapsed", nowCollapsed);
            listEl.classList.toggle("hidden", nowCollapsed);
            headBtn.setAttribute("aria-expanded", String(!nowCollapsed));
            if (nowCollapsed) state.collapsedApps.add(appName);
            else state.collapsedApps.delete(appName);
          },
        },
        icon("chev", 15, "chev"),
        h("span.app-name", appName),
        h("span.app-cnt", `${list.length} open`),
        urgentCnt ? pill(`${urgentCnt} urgent`, "urgent") : null);

        box.append(headBtn, listEl);
        return box;
      });

      wrap.append(h("section.section#sec-open",
        h("div.sec-head", h("h2", `Open (${activeOpen.length})`)),
        h("div.app-groups", groupNodes)));
    }

    // 5. Claimed (with live ticking lease countdown)
    const countdownEls = [];
    if (claimed.length) {
      wrap.append(h("section.section#sec-claimed",
        h("div.sec-head", h("h2", `Claimed (${claimed.length})`)),
        h("div.claimed-list", claimed.map((a) => {
          const left = leaseLeft(a.lease_until);
          const cd = pill(left.text, left.soon ? "warn" : "claimed");
          countdownEls.push([cd, a.lease_until]);
          return h("div.alert-row",
            h("button.alert-row-main", {
              type: "button",
              onclick: () => onOpenAlert(a.id),
            },
            h("div.alert-line",
              pill(a.claimed_by || "agent", "claimed"),
              cd,
              h("span.alert-kind", `${a.app} · ${shortKind(a.kind, a.app)}`),
              h("span.alert-summary", a.summary))));
        }))));

      leaseTimer = setInterval(() => {
        for (const [el, until] of countdownEls) {
          const l = leaseLeft(until);
          el.textContent = l.text;
          el.className = "pill " + (l.soon ? "warn" : "claimed");
        }
      }, 15000);
    }

    // Empty state when nothing is active
    if (noActive && !resolved.length) {
      wrap.append(h("section.section", emptyState(
        "All quiet.",
        "No open alerts right now. When your apps post changes, they'll show up here.",
      )));
    }

    // 6. Recently resolved (last 10 in past 24h)
    if (resolved.length) {
      wrap.append(h("section.section#sec-resolved",
        h("div.sec-head",
          h("h2", "Recently resolved"),
          h("span.muted", { style: { fontSize: "12.5px" } }, "Past 24 hours")),
        h("div.resolved-list", resolved.map((a) => h("div.alert-row",
          h("button.alert-row-main", {
            type: "button",
            onclick: () => onOpenAlert(a.id),
          },
          h("div.alert-line",
            pill(statusLabel(a.status), a.status),
            h("span.alert-kind", `${a.app} · ${shortKind(a.kind, a.app)}`),
            h("span.alert-summary", a.summary),
            h("span.alert-meta", h("time", { dateTime: a.resolved_at || a.updated_at }, relTime(a.resolved_at || a.updated_at)))),
          a.note ? h("div.alert-sub", h("span", a.note)) : null))))));
    }
  }

  await reload();
  return {
    reload,
    cleanup() { clearInterval(leaseTimer); },
  };
}
