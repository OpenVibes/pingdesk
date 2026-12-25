// The desk and everything that stands on it, built from card: body, drawer, tray, app boxes, spike, phone, cup.
import { BoxGeometry, CylinderGeometry, DoubleSide, Group, Mesh, MeshStandardMaterial, Plane, Vector3 } from "../vendor/three.js";
import { CARD, CLARET, INK, PAPER, RAISED, add, board, canvas2d, paper, sheet, texture, turned } from "./kit.js";
import { drawBox, drawDesk, drawFlutes, drawPlaybook } from "./print.js";
import { DESK_H, TRAY } from "./places.js";

const REPEAT = 1000;   // three's RepeatWrapping

/** A layer of corrugated card: its four sides show the wave. */
function corrugated(w, d, h, map) {
  const g = new BoxGeometry(w, h, d), uv = g.attributes.uv, n = g.attributes.normal, p = g.attributes.position;
  for (let i = 0; i < uv.count; i++) { const along = Math.abs(n.getX(i)) > 0.5 ? p.getZ(i) : p.getX(i); uv.setXY(i, along / 0.34, p.getY(i) / h + 0.5); }
  return new Mesh(g, new MeshStandardMaterial({ map, roughness: 0.95 }));
}

/** One module of the desk: a printed top, corrugated card, and a body below. mouth: [middle, width] of the drawer's opening. */
function module(P, [x0, x1], [z0, z1], print, flutes, mouth) {
  const g = new Group(), w = x1 - x0, d = z1 - z0, x = (x0 + x1) / 2, z = (z0 + z1) / 2, liner = paper("#d6c8a8"), H = DESK_H, low = H - 0.27, body = paper("#cdbf9f");
  const top = sheet(w, d, 0.14).rotateX(-Math.PI / 2), p = top.attributes.position, uv = top.attributes.uv;
  for (let i = 0; i < p.count; i++) uv.setXY(i, (p.getX(i) + x) / P.W + 0.5, 0.5 - (p.getZ(i) + z) / P.D);
  add(g, top, print, x, 0.001, z, false);
  add(g, board(w, d, 0.05, 0.14, 0.012), paper(RAISED), x, -0.05, z);
  const wave = corrugated(w - 0.1, d - 0.1, 0.17, flutes); wave.position.set(x, -0.135, z); wave.castShadow = true; g.add(wave);
  add(g, board(w, d, 0.045, 0.14, 0.012), liner, x, -0.265, z);
  const [mx, mw] = mouth || [x, 0], y = -0.27 - low / 2;
  for (const [a, b] of mouth ? [[x0 + 0.08, mx - mw / 2], [mx + mw / 2, x1 - 0.08]] : [[x0 + 0.08, x1 - 0.08]]) if (b - a > 0.02) add(g, new BoxGeometry(b - a, low, d - 0.24), body, (a + b) / 2, y, z);
  if (mouth) add(g, new BoxGeometry(mw, low, 0.1), paper("#b9ab8b"), mx, y, z0 + 0.3);
  add(g, board(w - 0.05, d - 0.16, 0.05, 0.12, 0.012), liner, x, -H, z);
  return g;
}

export function makeDesk(P) {
  const g = new Group(), { W, D } = P, H = DESK_H, gap = 0.6, slot = 5.2, flutes = texture(canvas2d(128, 96)); drawFlutes(flutes.image); flutes.wrapS = REPEAT;
  const c = canvas2d(2048, (2048 * D) / W); drawDesk(c, W, D, P); const print = new MeshStandardMaterial({ map: texture(c), roughness: 0.92 });
  const wide = P.side === "right", X = [-W / 2, P.seam, W / 2], Z = [-D / 2, P.seam, D / 2];
  // the apps stand on a module of their own, which leaves when the story begins
  const leaf = wide ? module(P, [X[0], X[1] - 0.04], [Z[0], Z[2]], print, flutes) : module(P, [X[0], X[2]], [Z[0], Z[1] - 0.04], print, flutes); g.add(leaf);
  g.add(wide ? module(P, [X[1], X[2]], [Z[0], Z[2]], print, flutes, [P.drawerX, slot]) : module(P, [X[0], X[2]], [Z[1], Z[2]], print, flutes, [P.drawerX, slot]));

  // drawer: a floor, four walls, a pull, and the cards standing in it
  const drawer = new Group(), dw = slot - 0.12, dd = Math.min(4.2, D * 0.62), front = D / 2 - 0.08, card = paper("#ddd0b2"), inside = paper("#cfc2a2");
  drawer.position.set(P.drawerX, -H + 0.06, 0); g.add(drawer);
  add(drawer, new BoxGeometry(dw, 0.04, dd), inside, 0, 0.02, front - dd / 2);
  for (const s of [-1, 1]) add(drawer, new BoxGeometry(0.06, gap - 0.12, dd), card, (s * (dw - 0.06)) / 2, (gap - 0.12) / 2, front - dd / 2);
  add(drawer, new BoxGeometry(dw, gap - 0.12, 0.06), card, 0, (gap - 0.12) / 2, front - dd);
  add(drawer, board(dw, gap, 0.09, 0.05, 0.02).rotateX(Math.PI / 2).translate(0, gap / 2 - 0.01, 0), card, 0, 0, front - 0.02);
  add(drawer, board(1.15, 0.26, 0.012, 0.03, 0.004).rotateX(Math.PI / 2), paper(CARD), 0, gap * 0.63, front + 0.075, false);
  add(drawer, new CylinderGeometry(0.075, 0.075, 0.07, 24).rotateX(Math.PI / 2), paper(CLARET), 0, gap * 0.24, front + 0.1);
  const cards = [PAPER.photos, CARD, PAPER.notes, CARD, PAPER.bills, CARD, PAPER.photos, CARD, PAPER.notes];
  cards.forEach((col, i) => { const m = add(drawer, board(3.9, 0.5, 0.025, 0.05, 0.006).rotateX(Math.PI / 2).translate(0, 0.27, 0), paper(col), -0.45 + (i % 3) * 0.05, 0.03, front - 0.62 - i * 0.24); m.rotation.x = -0.14; });
  const pc = canvas2d(1000, 640); drawPlaybook(pc);
  const book = new Group(); add(book, sheet(4.0, 2.56, 0.08), new MeshStandardMaterial({ map: texture(pc), roughness: 0.9 }), 0, 0, 0.017); add(book, board(4.0, 2.56, 0.03, 0.08, 0.008).rotateX(Math.PI / 2).translate(0, 0, -0.015), paper(CARD));
  // the card is taller than its drawer: what would stick out below the floor is not drawn
  const floor = [new Plane(new Vector3(0, 1, 0), H - 0.09)];
  book.children.forEach((m) => { m.material.clippingPlanes = floor; m.material.clipShadows = true; });
  g.add(book);

  // tray: ink card, a low lip in front with the notch of the icon, a paper floor
  const tray = new Group(), ink = paper(INK, { roughness: 0.78 }), t = 0.09, { w, d, h } = TRAY; tray.position.set(P.tray[0], 0, P.tray[1]); g.add(tray);
  add(tray, board(w, d, 0.06, 0.12), ink, 0, 0.005, 0);
  add(tray, sheet(w - 0.24, d - 0.24, 0.05).rotateX(-Math.PI / 2), paper("#39342d"), 0, 0.068, 0, false);
  const wall = (len, height) => board(len, height, t, 0.07, 0.02).rotateX(Math.PI / 2).translate(0, height / 2, 0);
  add(tray, wall(w, h), ink, 0, 0.02, -d / 2);
  for (const s of [-1, 1]) { const m = add(tray, wall(d, h), ink, s * (w / 2 - t * (s > 0 ? 1 : 0)), 0.02, 0); m.rotation.y = Math.PI / 2; }
  for (const s of [-1, 1]) add(tray, wall(0.86, h), ink, s * (w / 2 - 0.43), 0.02, d / 2 - t);
  add(tray, wall(w, 0.2), ink, 0, 0.02, d / 2 - t);

  // one box per app, with a slot on top
  const apps = {};
  for (const [name, [x, z]] of Object.entries(P.apps)) {
    const b = new Group(), bw = 1.72, bd = 1.05, bh = 1.12, fc = canvas2d(516, 336); drawBox(fc, name); b.position.set(x, 0, z); leaf.add(b);
    add(b, board(bw, bd, bh, 0.1, 0.03), paper(PAPER[name]));
    add(b, sheet(bw - 0.08, bh - 0.08, 0.06), new MeshStandardMaterial({ map: texture(fc), roughness: 0.9 }), 0, bh / 2, bd / 2 + 0.003, false);
    add(b, board(1.34, 0.14, 0.012, 0.05, 0.004), paper(INK), 0, bh, 0, false);
    apps[name] = b;
  }

  // the spike
  const spike = new Group(); spike.position.set(P.spike[0], 0, P.spike[1]); g.add(spike);
  add(spike, turned([[0, 0.0], [0.56, 0.0], [0.6, 0.03], [0.6, 0.1], [0.55, 0.14], [0.1, 0.16], [0.07, 0.22], [0, 0.22]], 48), paper(CLARET, { roughness: 0.7 }));
  add(spike, new CylinderGeometry(0.006, 0.026, 2.1, 12), new MeshStandardMaterial({ color: "#4a463f", roughness: 0.35, metalness: 0.6 }), 0, 1.15, 0);

  // your side: a phone that says nothing, and coffee
  const phone = new Group(); phone.position.set(P.phone[0], 0, P.phone[1]); phone.rotation.y = P.phone[2]; g.add(phone);
  add(phone, board(1.22, 2.4, 0.13, 0.2, 0.035), paper(INK, { roughness: 0.6 }));
  add(phone, sheet(1.08, 2.26, 0.14).rotateX(-Math.PI / 2), new MeshStandardMaterial({ color: "#2b2823", roughness: 0.32 }), 0, 0.133, 0, false);
  add(phone, sheet(0.3, 0.07, 0.034).rotateX(-Math.PI / 2), paper("#11100e"), 0, 0.136, -0.98, false);
  const cup = new Group(); cup.position.set(P.cup[0], 0, P.cup[1]); g.add(cup);
  add(cup, turned([[0, 0.02], [0.36, 0.0], [0.38, 0.04], [0.5, 0.92], [0.53, 0.95], [0.5, 0.98], [0.46, 0.92], [0.42, 0.6]], 48), paper(CARD, { side: DoubleSide }));
  add(cup, turned([[0.405, 0.2], [0.42, 0.2], [0.485, 0.68], [0.465, 0.68]], 48), paper(CLARET));
  add(cup, turned([[0.43, 0.8], [0, 0.8]], 40), paper("#4b2c1b", { roughness: 0.4, side: DoubleSide }), 0, 0, 0, false);

  return { g, leaf, drawer, book, tray, apps, spike, phone, cup, drawerFront: front };
}
