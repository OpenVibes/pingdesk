// Pingdesk's page. This file starts everything; the 3D desk is in story.js, its rules in sim.js, the card file in rules.js.
import { Agent, Desk } from "./sim.js";
import { startRules } from "./rules.js";

const root = document.documentElement;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const calm = matchMedia("(prefers-reduced-motion: reduce)");

// ------------------------------------------------------------------ copy buttons
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* plain http has no clipboard API */ }
  const t = Object.assign(document.createElement("textarea"), { value: text }); t.style.cssText = "position:fixed;opacity:0";
  document.body.append(t); t.select(); const ok = document.execCommand("copy"); t.remove(); return ok;
}
for (const b of $$(".copy")) b.addEventListener("click", async () => {
  const pre = b.previousElementSibling, ok = await copy(pre.textContent); b.textContent = ok ? "Copied" : "Select it";
  if (!ok) getSelection().selectAllChildren(pre);
  clearTimeout(b.timer); b.timer = setTimeout(() => { b.textContent = "Copy"; }, 1800);
});

// ------------------------------------------------------------------ tabs: ways to connect, screens
for (const list of $$('[role="tablist"]')) {
  const tabs = $$('[role="tab"]', list), panels = tabs.map((t) => document.getElementById(t.getAttribute("aria-controls"))), shots = panels[0].classList.contains("shot");
  let at = 0;
  const pick = (to, focus) => {
    tabs.forEach((t, i) => { t.setAttribute("aria-selected", String(i === to)); t.tabIndex = i === to ? 0 : -1; });
    panels.forEach((p, i) => { if (shots) p.hidden = i !== to; else p.classList.toggle("off", i !== to); });
    if (focus) tabs[to].focus();
    if (list.scrollWidth > list.clientWidth) list.scrollTo({ left: tabs[to].offsetLeft - list.offsetLeft - 60, behavior: calm.matches ? "auto" : "smooth" });
    const dir = Math.sign(to - at); at = to; if (!dir || calm.matches) return;
    const ease = { duration: 440, easing: "cubic-bezier(.2,.8,.2,1)" };
    panels[to].firstElementChild.animate([{ opacity: 0.15, transform: `translateX(${dir * 36}px)` }, { opacity: 1, transform: "none" }], ease);
    $(".phone", panels[to])?.animate([{ opacity: 0, translate: `${dir * 90}px 0` }, { opacity: 1, translate: "0 0" }], { ...ease, duration: 580 });
  };
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => pick(i));
    t.addEventListener("keydown", (e) => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) { e.preventDefault(); pick((i + d + tabs.length) % tabs.length, true); } });
  });
  pick(0);
}
startRules($(".file"), calm);

// ------------------------------------------------------------------ the desk: slips go in, agents race
const docket = $(".docket"), said = $(".said");
const NUMBER = { 1: "one", 2: "two" };
let claimedAt = 0;
const SAY = {
  posted: (a) => [`${a.kind.split(".")[0]}`, "post", `#${a.id}`, `#${a.id} is in the tray.`],
  folded: (a) => [`${a.kind.split(".")[0]}`, "post", `#${a.id} ×${a.count}`, `Same note, still open: one slip, ×${a.count}.`],
  claimed: (a, by) => { claimedAt = desk.now; return [`agent ${by}`, "claim", `#${a.id}`, `Agent ${NUMBER[by]} claimed #${a.id}.`]; },
  nothing: (_, by) => [`agent ${by}`, "claim", "nothing left", `Agent ${NUMBER[by]} asked ${Math.max(0.01, desk.now - claimedAt).toFixed(2)} s later and got nothing.`],
  resolved: (a, by) => [`agent ${by}`, "resolve", `#${a.id}`, `Agent ${NUMBER[by]} resolved #${a.id}.`],
  expired: (a) => ["lease", "ran out", `#${a.id}`, `The lease ran out. #${a.id} is back in the tray.`],
  crashed: (_, by) => [`agent ${by}`, "", "no answer", `Agent ${NUMBER[by]} is off. What it held comes back when its lease ends.`],
  back: (_, by) => [`agent ${by}`, "", "is back", `Agent ${NUMBER[by]} is back.`],
};
const START = "Press a stamp to switch that agent off mid-job.";
const desk = new Desk((what, alert, by) => {
  const [who, call, result, sentence] = SAY[what](alert, by), li = document.createElement("li"), b = document.createElement("b");
  li.textContent = `${desk.now.toFixed(2).padStart(6)} s  ${who.padEnd(8)} ${call.padEnd(8)} `; b.textContent = result.padEnd(12); li.append(b); docket.append(li);
  while (docket.children.length > 3) docket.firstChild.remove();
  said.textContent = sentence;
});
const agents = [new Agent(1, desk), new Agent(2, desk)];
said.textContent = root.classList.contains("live") ? START : "";

const THINGS = {
  bills: { event: "entry.created", object: "entry", list: ["Cloud backup, renews yearly", "Broadband, monthly", "Domain name, one year", "Router, two-year warranty"] },
  photos: { event: "photo.added", object: "photo", list: ["Receipt from the hardware shop", "Whiteboard, slightly blurry", "Lunch, photographed twice", "The meter in the hallway"] },
  notes: { event: "page.changed", object: "page", list: ["Packing list for the weekend"] },
};
let posts = 0, story = null, stillLoop = 0;
/** No 3D: the same race, told in words. */
function tell() {
  if (story || stillLoop) return;
  stillLoop = setInterval(() => {
    desk.tick(0.05); agents.forEach((a) => a.tick(0.05));
    if (!desk.alerts.some((a) => a.status !== "resolved") && agents.every((a) => a.phase === "idle")) { clearInterval(stillLoop); stillLoop = 0; }
  }, 50);
}
function drop(app) {
  const t = THINGS[app], n = posts++;
  // a note is always the same note: change it again while it is open, and it folds
  desk.post({ key: `${app}:${n}`, kind: `${app}.${t.event}`, object: app === "notes" ? "page:12" : `${t.object}:${412 + n}`, summary: t.list[n % t.list.length] });
  story?.scene.dropped(app);
  tell();
}
for (const b of $$(".drop")) b.addEventListener("click", () => drop(b.dataset.app));

// ------------------------------------------------------------------ the two choices inside the story
const verdict = $(".verdict"), VERDICT = { reads: "Fine. Reading is all a slip may ask for.", writes: "Crossed out before any agent sees it. The slip itself stays in the tray." };
verdict.textContent = VERDICT.reads;
for (const b of $$("[data-fetch]")) b.addEventListener("click", () => {
  $$("[data-fetch]").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
  verdict.textContent = VERDICT[b.dataset.fetch]; story?.scene.refuse(b.dataset.fetch === "writes");
});
const question = $(".question"), sent = $(".sent");
question.addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.answer) {
    const again = Object.assign(document.createElement("button"), { type: "button", textContent: "Ask me again" });
    sent.replaceChildren(`You wrote “${b.dataset.answer}” The slip is on its way back, and the next agent to claim it reads your answer. `, again);
    question.dataset.state = "sent"; again.focus({ preventScroll: true }); story?.scene.answer(b.dataset.answer);
  } else { question.dataset.state = "asking"; story?.scene.answer(""); $("[data-answer]").focus({ preventScroll: true }); }
});

// ------------------------------------------------------------------ top bar and jumps
const nav = $(".nav"); let lastY = scrollY;
function onScroll() {
  const y = Math.max(0, scrollY), pinned = story && y < story.end;
  nav.classList.toggle("away", !pinned && y > lastY && y > 300); if (Math.abs(y - lastY) > 4) lastY = y;
  nav.classList.toggle("over", !pinned && y > 300);
  story?.scroll(y);
}
addEventListener("scroll", onScroll, { passive: true });
document.addEventListener("click", (e) => {
  const a = e.target.closest('a[href="#story"], a[href="#top"]'); if (!a || !story) return;
  e.preventDefault(); history.replaceState(null, "", a.hash); scrollTo({ top: a.hash === "#top" ? 0 : story.first, behavior: "smooth" });
});

if (root.classList.contains("live")) {
  import("./story.js").then((m) => m.startStory({ desk, agents, lost: () => { story = null; if (posts) tell(); } })).then((s) => {
    if (!root.classList.contains("live")) return;
    story = s; onScroll();
    if ($("[data-fetch='writes']").getAttribute("aria-pressed") === "true") s.scene.refuse(true);
    if (location.hash === "#story") scrollTo(0, s.first);
    // the first slip comes by itself
    setTimeout(() => { if (!posts && scrollY < 40 && !document.hidden) drop("bills"); }, 1300);
  }).catch((e) => { root.classList.remove("live"); said.textContent = ""; console.warn("The desk stays a picture:", e.message); });
}
