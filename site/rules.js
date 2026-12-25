// The card file: one card is always open. Pressing another lets it grow from its own place while the rest move aside.
const SPRING = (() => {                                    // a soft spring, sampled for CSS
  const pts = []; for (let i = 0; i <= 40; i++) { const t = i / 40; pts.push((1 - Math.exp(-7.2 * t) * Math.cos(6.6 * t)).toFixed(4)); }
  pts[40] = "1"; return `linear(${pts.join(",")})`;
})();

export function startRules(file, calm) {
  const rules = [...file.children], parts = rules.map((r) => ({ plate: r.querySelector(".plate"), button: r.querySelector("button"), about: r.querySelector(".about") }));
  const box = (el) => el.getBoundingClientRect();

  function open(i) {
    if (rules[i].classList.contains("on")) return;
    const before = parts.map((p) => ({ plate: box(p.plate), button: box(p.button) }));      // where things are now, even halfway through a move
    parts.forEach((p) => [p.plate, p.button, p.about].forEach((el) => el.getAnimations().forEach((a) => { if (!(a instanceof CSSTransition)) a.cancel(); })));
    rules.forEach((r, k) => { r.classList.toggle("on", k === i); parts[k].button.setAttribute("aria-expanded", String(k === i)); });
    if (calm.matches) return;
    parts.forEach((p, k) => {
      const a = before[k].plate, b = box(p.plate), c = before[k].button, d = box(p.button), far = Math.min(4, Math.abs(k - i)), how = { duration: 760, easing: SPRING, delay: k === i ? 0 : far * 18, fill: "backwards" };
      rules[k].style.zIndex = k === i ? 2 : 1;
      if (Math.abs(a.x - b.x) + Math.abs(a.y - b.y) + Math.abs(a.width - b.width) + Math.abs(a.height - b.height) < 1) return;
      p.plate.animate([{ transform: `translate(${a.x - b.x}px, ${a.y - b.y}px) scale(${a.width / b.width}, ${a.height / b.height})` }, { transform: "none" }], how);
      p.button.animate([{ transform: `translate(${c.x - d.x}px, ${c.y - d.y}px)` }, { transform: "none" }], how);
    });
    [...parts[i].about.children].forEach((el, n) => el.animate([{ opacity: 0, transform: "translateY(14px)" }, { opacity: 1, transform: "none" }], { duration: 380, delay: 150 + n * 60, easing: "cubic-bezier(.2,.8,.2,1)", fill: "backwards" }));
  }

  parts.forEach((p, i) => {
    p.button.addEventListener("click", () => open(i));
    p.button.addEventListener("keydown", (e) => { const d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (d) { e.preventDefault(); const to = (i + d + rules.length) % rules.length; parts[to].button.focus(); } });
  });
}
