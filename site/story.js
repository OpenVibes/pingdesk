// Joins the page and the scene: the scroll position goes in; words, places of the buttons and the lease come out.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const ramp = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

// when each text comes, stays and goes, in the scene's own measure
const WHEN = [[0.72, 0.96, 1.46, 1.62], [1.8, 1.98, 2.56, 2.72], [2.84, 3.02, 3.52, 3.66], [3.82, 4.0, 4.62, 4.8], [4.96, 5.12, 99, 100]];
const LENGTH = 5.5, SCREENS = 7.4, FIRST = 1.12;      // the story in that measure, and in screens of scrolling

export async function startStory({ desk, agents, lost }) {
  const root = document.documentElement, box = $(".story"), stage = $(".stage"), hero = $(".hero"), h1 = $("h1"), lede = $(".lede"), play = $(".play"), stamps = $(".stamps"), steps = $$(".step"), lease = $("[data-lease]");
  const [{ createScene }] = await Promise.all([import("./scene/scene.js"), ...["400 30px 'IBM Plex Mono'", "700 30px 'IBM Plex Sans'", "600 30px 'IBM Plex Sans'"].map((f) => document.fonts.load(f))]);
  const canvas = $("#scene"); let scene = null, gone = false;
  // a graphics chip under pressure may take the picture away: go on with the still page, at the same place in the text
  canvas.addEventListener("webglcontextlost", () => {
    if (gone) return; gone = true; scene?.allow(false);
    const here = steps.find((el) => el.classList.contains("here"));
    root.classList.remove("live", "ready"); delete root.dataset.layout; stamps.replaceChildren();
    [hero, ...steps].forEach((el) => el.removeAttribute("style")); lost(); here?.scrollIntoView({ block: "center", behavior: "instant" });
  });
  scene = createScene({ canvas, desk, agents });

  const buttons = agents.map((a, k) => {
    const b = Object.assign(document.createElement("button"), { type: "button" }), tip = Object.assign(document.createElement("span"), { textContent: "Switch off" });
    b.setAttribute("aria-label", `Switch off agent ${k ? "two" : "one"}`); b.append(tip);
    b.addEventListener("click", () => { a.crash(); scene.wake(); }); stamps.append(b); return b;
  });

  let screenH = 1, top = 0;
  function measure() {
    if (gone) return;
    const w = stage.clientWidth, h = stage.clientHeight, s = stage.getBoundingClientRect(), layout = root.layoutFor(w, h);
    screenH = h; top = box.offsetTop; root.dataset.layout = layout;
    const keep = hero.style.transform; hero.style.transform = "none"; const y = (el, side) => (el.getBoundingClientRect()[side] - s.top) / h;
    const room = layout === "tall" ? [0.0, y(lede, "bottom") + 0.005, 1.0, y(play, "top") - 0.02] : layout === "low" ? [0.24, 0.22, 0.765, 1.02] : [w / h < 1.5 ? 0.07 : 0.03, y(h1, "bottom") - 0.01, 1.02, 1.0];
    hero.style.transform = keep; scene.resize(w, h, layout, room);
  }

  const show = (el, o, t) => { el.style.opacity = o.toFixed(3); el.style.transform = t; el.style.visibility = o < 0.005 ? "hidden" : "visible"; };
  let minutes = "";
  scene.onFrame = (u) => {
    if (gone) return;
    show(hero, 1 - ramp(0.1, 0.5, u), `translateY(${(-u * 30).toFixed(2)}vh)`);
    steps.forEach((el, k) => { const [a, b, c, d] = WHEN[k], i = ramp(a, b, u), o = ramp(c, d, u), v = i * (1 - o); show(el, v, `translateY(${((1 - i) * 70 - o * 70).toFixed(1)}px)`); el.classList.toggle("here", v > 0.6); });
    const left = Math.ceil(15 * (1 - clamp((u - 1.98) / 0.76))), text = u < 1.98 ? "agent 1 has 15 min left" : left > 0 ? `agent 1 is silent, ${left} min left` : "back in the tray, try 1 of 5";
    if (text !== minutes) { minutes = text; lease.textContent = text; }
    const here = u < 0.12; stamps.classList.toggle("here", here);
    if (here) buttons.forEach((b, k) => { const r = scene.agentBox(k); b.style.transform = `translate(${r.x.toFixed(1)}px, ${r.y.toFixed(1)}px)`; b.style.width = `${r.w.toFixed(1)}px`; b.style.height = `${r.h.toFixed(1)}px`; });
  };

  const at = (y) => ((y - top) / screenH) * (LENGTH / SCREENS);
  measure(); scene.setScroll(at(scrollY), true);
  new ResizeObserver(() => { measure(); scene.setScroll(at(scrollY)); }).observe(stage);
  const point = (e, inside) => { const s = stage.getBoundingClientRect(); scene.pointer(e.clientX - s.left, e.clientY - s.top, inside && e.clientY < s.bottom); };
  addEventListener("pointermove", (e) => { if (e.pointerType !== "touch") point(e, true); }, { passive: true });
  addEventListener("pointerdown", (e) => { if (e.pointerType === "touch") point(e, true); }, { passive: true });
  root.addEventListener("pointerleave", () => scene.pointer(0, 0, false));

  let near = true;
  const run = () => scene.allow(near && !document.hidden && !gone);
  new IntersectionObserver(([e]) => { near = e.isIntersecting; run(); }).observe(stage);
  document.addEventListener("visibilitychange", run); run();
  requestAnimationFrame(() => { if (!gone) root.classList.add("ready"); });

  return { scene, scroll: (y) => scene.setScroll(at(y)), get end() { return top + SCREENS * screenH; }, get first() { return top + (FIRST * SCREENS / LENGTH) * screenH; } };
}
