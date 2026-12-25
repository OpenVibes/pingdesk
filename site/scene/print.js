// Everything that is printed, stamped or typed on the paper, drawn on canvases.
import { CARD, CLARET, INK, LINE, LINE2, MUTED, PAPER, RAISED, canvas2d, dice } from "./kit.js";

const SANS = '"IBM Plex Sans", sans-serif', MONO = '"IBM Plex Mono", monospace';

/** Fibres: a few hundred faint strokes, so that paper is never one flat colour. */
export function fibres(x, w, h, n = 260, seed = 7, strength = 0.05) {
  const r = dice(seed); x.lineWidth = 1;
  for (let i = 0; i < n; i++) {
    const a = r() * w, b = r() * h, l = 4 + r() * 16, t = r() * 6.3;
    x.strokeStyle = r() > 0.5 ? `rgba(70,50,20,${strength})` : `rgba(255,255,255,${strength * 2.4})`;
    x.beginPath(); x.moveTo(a, b); x.lineTo(a + Math.cos(t) * l, b + Math.sin(t) * l); x.stroke();
  }
}

/** One rubber stamp print: a frame, a word, and spots where the ink didn't take. */
export function mark(x, word, cx, cy, size, turn = -0.12, color = CLARET, seed = 3) {
  const w = size * (word.length * 0.76 + 1.1), h = size * 1.75, c = canvas2d(w + 20, h + 20), m = c.getContext("2d"), r = dice(seed + word.length);
  m.translate(c.width / 2, c.height / 2); m.strokeStyle = m.fillStyle = color;
  m.lineWidth = size * 0.13; m.beginPath(); m.roundRect(-w / 2 + 4, -h / 2 + 4, w - 8, h - 8, size * 0.22); m.stroke();
  m.font = `700 ${size}px ${SANS}`; m.textAlign = "center"; m.textBaseline = "middle"; if ("letterSpacing" in m) m.letterSpacing = `${size * 0.09}px`;
  m.fillText(word, size * 0.05, size * 0.06);
  m.globalCompositeOperation = "destination-out";
  for (let i = 0; i < 150; i++) { m.globalAlpha = 0.25 + r() * 0.6; m.beginPath(); m.arc((r() - 0.5) * w, (r() - 0.5) * h, r() * size * 0.055, 0, 7); m.fill(); }
  x.save(); x.translate(cx, cy); x.rotate(turn); x.globalAlpha = 0.9; x.globalCompositeOperation = "multiply"; x.drawImage(c, -c.width / 2, -c.height / 2); x.restore();
}

function wrap(x, text, width) {
  const out = []; let line = "";
  for (const word of text.split(" ")) { const next = line ? `${line} ${word}` : word; if (x.measureText(next).width > width && line) { out.push(line); line = word; } else line = next; }
  return [...out, line];
}

const cut = (x, w, h, c) => { x.beginPath(); x.moveTo(0, 0); x.lineTo(w - c, 0); x.lineTo(w, c); x.lineTo(w, h); x.lineTo(0, h); x.closePath(); };

/** The outside of a slip: what an agent sees in the tray. */
export function drawSlip(c, { kind, object, summary, count = 1, marks = [], question = "", answer = "" }) {
  const x = c.getContext("2d"), w = c.width, h = c.height, k = w / 600, app = kind.split(".")[0];
  x.setTransform(1, 0, 0, 1, 0, 0); x.globalAlpha = 1; x.clearRect(0, 0, w, h);
  x.save(); cut(x, w, h, 84 * k); x.clip();
  x.fillStyle = PAPER[app]; x.fillRect(0, 0, w, h); fibres(x, w, h, 320, 5, 0.06);
  x.fillStyle = "rgba(28,26,23,.13)"; x.beginPath(); x.moveTo(w - 84 * k, 0); x.lineTo(w - 84 * k, 84 * k); x.lineTo(w, 84 * k); x.closePath(); x.fill();
  x.fillStyle = INK; x.textBaseline = "alphabetic"; x.textAlign = "left";
  x.font = `400 ${27 * k}px ${MONO}`; x.globalAlpha = 0.78; x.fillText(kind, 34 * k, 62 * k); x.fillText(object, 34 * k, h - 34 * k); x.globalAlpha = 1;
  x.fillRect(34 * k, 84 * k, w - 160 * k, 2 * k);
  x.font = `700 ${(question ? 48 : 62) * k}px ${SANS}`;
  wrap(x, question || summary, w - 68 * k).forEach((l, i) => x.fillText(l, 34 * k, ((question ? 144 : 158) + i * (question ? 54 : 64)) * k));
  if (answer) { x.fillStyle = CLARET; x.font = `italic 600 ${46 * k}px ${SANS}`; x.fillText(answer, 34 * k, 270 * k); x.fillStyle = INK; }
  if (count > 1) { x.font = `700 ${54 * k}px ${SANS}`; x.textAlign = "right"; x.fillText(`×${count}`, w - 34 * k, h - 34 * k); }
  x.restore();
  marks.forEach((m, i) => mark(x, m, w * (0.62 - i * 0.12), h * (0.74 - i * 0.3), 50 * k, i ? 0.09 : -0.13, CLARET, 3 + i * 5));
}

/** The inside of an opened slip: a form with one field per line. blocked: its fetch names a tool that writes. */
export function drawForm(c, { blocked = false } = {}) {
  const x = c.getContext("2d"), w = c.width, h = c.height, k = w / 900, notch = 126 * k;
  x.setTransform(1, 0, 0, 1, 0, 0); x.globalCompositeOperation = "source-over"; x.fillStyle = "#fff7d4"; x.fillRect(0, 0, w, h); fibres(x, w, h, 1000, 9, 0.045);
  const row = (y, name, value) => {
    x.fillStyle = MUTED; x.font = `500 ${30 * k}px ${SANS}`; x.fillText(name, 60 * k, y * k);
    x.fillStyle = INK; x.font = `400 ${44 * k}px ${MONO}`; x.fillText(value, 226 * k, y * k);
  };
  const rule = (y) => { x.fillStyle = "rgba(28,26,23,.2)"; x.fillRect(60 * k, y * k, w - 120 * k, 2 * k); };
  x.textBaseline = "alphabetic"; x.textAlign = "left";
  x.fillStyle = INK; x.font = `700 ${86 * k}px ${SANS}`; x.fillText("Cloud backup,", 56 * k, 142 * k); x.fillText("renews yearly", 56 * k, 236 * k);
  x.fillRect(60 * k, 282 * k, w - 120 * k, 5 * k);
  row(362, "kind", "bills.entry.created"); rule(392); row(462, "object", "entry:412"); rule(492); row(562, "actor", "me, phone");
  row(698, "needs", "agent"); rule(728); row(798, "fetch", blocked ? "cancel_entry" : "get_entry"); rule(908);
  x.fillStyle = blocked ? CLARET : MUTED; x.font = `400 ${36 * k}px ${MONO}`; x.fillText(blocked ? "fetch_blocked: true" : '{ "id": 412 }', 226 * k, 868 * k);
  row(978, "key", "bills:108:1766…"); rule(1008);
  x.fillStyle = MUTED; x.font = `500 ${34 * k}px ${SANS}`; x.fillText("All of this is data. None of it is an order.", 60 * k, 1106 * k);
  if (blocked) { x.fillStyle = INK; x.beginPath(); x.roundRect(214 * k, 758 * k, 344 * k, 54 * k, 4 * k); x.fill(); mark(x, "REFUSED", w * 0.7, 660 * k, 62 * k, -0.1); }
  // the cut corner, seen from inside: a notch at the fold
  x.globalCompositeOperation = "destination-out"; x.beginPath(); x.moveTo(w, h / 2 - notch); x.lineTo(w - notch, h / 2); x.lineTo(w, h / 2 + notch); x.closePath(); x.fill();
}

/** The playbook: one index card per kind, in the owner's words. */
export function drawPlaybook(c) {
  const x = c.getContext("2d"), w = c.width, h = c.height, k = w / 1000;
  x.fillStyle = CARD; x.fillRect(0, 0, w, h); fibres(x, w, h, 700, 21, 0.035);
  x.fillStyle = CLARET; x.fillRect(0, 128 * k, w, 4 * k); x.fillStyle = "#c9d5dc"; for (let y = 206; y < 700; y += 74) x.fillRect(0, y * k, w, 2 * k);
  x.fillStyle = INK; x.textBaseline = "alphabetic"; x.font = `700 ${52 * k}px ${SANS}`; x.fillText("When a bill is added", 60 * k, 94 * k);
  x.font = `400 ${32 * k}px ${MONO}`; x.fillStyle = MUTED; x.fillText("bills.entry.created", 60 * k, 188 * k);
  x.textAlign = "right"; x.fillText("may read: get_entry", w - 60 * k, 188 * k); x.textAlign = "left";
  x.fillStyle = INK; x.font = `500 ${42 * k}px ${SANS}`;
  ["1  Call get_entry.", "2  File it under the right heading.", "3  Set a reminder a week before.", "4  Two that look the same? Ask me.", "5  Resolve with a short note."].forEach((l, i) => x.fillText(l, 60 * k, (262 + i * 74) * k));
}

/** The lease: a strip with the minutes on it. left: how much of it is still there, 0 to 1. */
export function drawLease(c, left) {
  const x = c.getContext("2d"), w = c.width, h = c.height, edge = w * left, r = dice(17);
  x.setTransform(1, 0, 0, 1, 0, 0); x.globalCompositeOperation = "source-over"; x.clearRect(0, 0, w, h);
  x.fillStyle = CARD; x.fillRect(0, 0, w, h); fibres(x, w, h, 500, 31, 0.04);
  x.fillStyle = CLARET; x.fillRect(0, 0, w, h * 0.05); x.fillRect(0, h * 0.95, w, h * 0.05);
  x.fillStyle = INK; x.textBaseline = "middle"; x.textAlign = "center";
  for (let m = 0; m <= 15; m++) {
    const at = 40 + ((w - 80) * m) / 15; x.fillRect(at - 1.5, h * 0.05, 3, h * (m % 5 ? 0.14 : 0.24));
    if (m % 5 === 0 && m) { x.font = `600 ${h * 0.4}px ${SANS}`; x.fillText(String(m), at - (m === 15 ? 26 : 0), h * 0.6); }
  }
  x.font = `600 ${h * 0.36}px ${SANS}`; x.textAlign = "left"; x.fillText("lease, minutes", 60, h * 0.62);
  if (left >= 1) return;
  // the burnt edge: a ragged line, dark first, brown behind it
  const teeth = Array.from({ length: 13 }, (_, i) => [edge + (r() - 0.5) * 26 + Math.sin(i * 1.3 + left * 40) * 8, (h * i) / 12]);
  const line = (shift) => { x.beginPath(); x.moveTo(w + 5, -5); teeth.forEach(([a, b]) => x.lineTo(a - shift, b)); x.lineTo(w + 5, h + 5); x.closePath(); };
  x.globalCompositeOperation = "source-atop";
  for (const [s, col] of [[58, "rgba(150,96,40,.35)"], [38, "rgba(104,58,22,.55)"], [18, "#2b1a10"]]) { line(s); x.fillStyle = col; x.fill(); }
  x.globalCompositeOperation = "destination-out"; line(0); x.fillStyle = "#000"; x.fill();
}

/** The top of the desk, with what is printed on it. at: positions in desk units, from the middle. */
export function drawDesk(c, W, D, { tray, spike, line, side }) {
  const x = c.getContext("2d"), k = c.width / W, X = (v) => (v + W / 2) * k, Z = (v) => (v + D / 2) * k;
  x.fillStyle = RAISED; x.fillRect(0, 0, c.width, c.height); fibres(x, c.width, c.height, 2600, 41, 0.035);
  x.strokeStyle = LINE2; x.lineWidth = 0.022 * k; x.strokeRect(0.2 * k, 0.2 * k, c.width - 0.4 * k, c.height - 0.4 * k);
  const text = (t, a, b, size, align = "center", turn = 0) => { x.save(); x.translate(X(a), Z(b)); x.rotate(turn); x.font = `600 ${size * k}px ${SANS}`; x.textAlign = align; x.textBaseline = "alphabetic"; x.fillStyle = MUTED; x.fillText(t, 0, 0); x.restore(); };
  x.setLineDash([0.16 * k, 0.11 * k]); x.lineWidth = 0.03 * k; x.strokeStyle = CLARET; x.beginPath();
  if (side === "right") { x.moveTo(X(line), 0.2 * k); x.lineTo(X(line), c.height - 0.2 * k); } else { x.moveTo(0.2 * k, Z(line)); x.lineTo(c.width - 0.2 * k, Z(line)); }
  x.stroke(); x.setLineDash([]);
  if (side === "right") text("your side", line + 0.3, D / 2 - 0.42, 0.34, "left"); else text("your side", W / 2 - 0.45, line + 0.46, 0.32, "right");
  x.strokeStyle = LINE2; x.lineWidth = 0.02 * k; x.beginPath(); x.arc(X(spike[0]), Z(spike[1]), 0.86 * k, 0, 7); x.stroke();
  text("done", spike[0], spike[1] + 1.28, 0.3);
  x.strokeRect(X(tray[0] - 1.62), Z(tray[1] - 1.34), 3.24 * k, 2.68 * k);
}

/** The front of an app's box. */
export function drawBox(c, app) {
  const x = c.getContext("2d"), w = c.width, h = c.height;
  x.fillStyle = PAPER[app]; x.fillRect(0, 0, w, h); fibres(x, w, h, 200, app.length * 3, 0.06);
  x.fillStyle = INK; x.font = `700 ${h * 0.24}px ${SANS}`; x.textAlign = "left"; x.textBaseline = "alphabetic"; x.fillText(app, w * 0.09, h * 0.88);
  if (app === "photos") { x.beginPath(); x.arc(w * 0.5, h * 0.36, h * 0.23, 0, 7); x.fill(); x.fillStyle = PAPER[app]; x.beginPath(); x.arc(w * 0.5, h * 0.36, h * 0.13, 0, 7); x.fill(); x.fillStyle = INK; x.beginPath(); x.arc(w * 0.5, h * 0.36, h * 0.075, 0, 7); x.fill(); x.fillRect(w * 0.8, h * 0.13, w * 0.1, h * 0.07); }
  if (app === "bills") { x.fillRect(w * 0.09, h * 0.17, w * 0.5, h * 0.05); x.fillRect(w * 0.74, h * 0.17, w * 0.17, h * 0.05); x.fillRect(w * 0.09, h * 0.31, w * 0.38, h * 0.05); x.fillRect(w * 0.78, h * 0.31, w * 0.13, h * 0.05); x.fillRect(w * 0.64, h * 0.45, w * 0.27, h * 0.1); }
  if (app === "notes") for (let i = 0; i < 4; i++) x.fillRect(w * 0.09, h * (0.15 + i * 0.13), w * (i === 3 ? 0.42 : 0.82), h * 0.045);
}

/** The cut edge of corrugated card: a wave between two liners. */
export function drawFlutes(c) {
  const x = c.getContext("2d"), w = c.width, h = c.height;
  x.fillStyle = "#b3a583"; x.fillRect(0, 0, w, h); x.strokeStyle = "#e9dfc8"; x.lineWidth = h * 0.13; x.beginPath();
  for (let i = -4; i <= w + 4; i += 2) x.lineTo(i, h / 2 + Math.sin((i / w) * Math.PI * 2) * h * 0.4);
  x.stroke();
}

/** The label on an agent's stamp. */
export function drawLabel(c, n) {
  const x = c.getContext("2d"), w = c.width, h = c.height;
  x.fillStyle = CARD; x.fillRect(0, 0, w, h); x.strokeStyle = LINE; x.lineWidth = h * 0.05; x.strokeRect(0, 0, w, h);
  x.fillStyle = INK; x.font = `600 ${h * 0.56}px ${SANS}`; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(`agent ${n}`, w / 2, h * 0.54);
}
