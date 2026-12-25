// Shows the simulation: where each slip lies and how each agent moves, from what `sim.js` says right now.
import { Euler, Group, Quaternion, Vector3 } from "../vendor/three.js";
import { clamp, dice, lerp, ramp } from "./kit.js";
import { FLAT, SLIP, Slip } from "./slips.js";
import { TRAY } from "./places.js";

const POOL = 12, KEEP = 7;          // slips on the table at most, slips left on the spike
const e = new Euler(), q = new Quaternion(), v = new Vector3();
const hop = (t, n) => Math.abs(Math.sin(t * Math.PI * n));

export class Race {
  constructor(desk, agents, bodies, place) {
    Object.assign(this, { desk, agents, bodies, place }); this.g = new Group(); this.cards = new Map(); this.done = [];
    this.pool = Array.from({ length: POOL }, () => { const s = new Slip(); this.g.add(s.mesh); return s; });
    this.poses = agents.map(() => ({ x: 0, z: 0, y: 0, turn: 0, lean: 0, roll: 0, squash: 0, lookX: 0, lookY: 0, lid: 1 }));
    const r = dice(77);                                            // the spike has seen some work already
    [["bills.entry.created", "entry:409", "Domain name, one year"], ["notes.page.changed", "page:12", "Packing list"], ["photos.photo.added", "photo:88", "Whiteboard"]].forEach(([kind, object, summary]) => {
      const s = this.pool.pop(); s.print({ kind, object, summary, marks: ["RESOLVED"] }); this.done.push({ slip: s, turn: (r() - 0.5) * 1.5 });
    });
  }

  /** How high the pile on the spike is at place i. */
  pierced(i, turn, pos, quat) { pos.set(this.place.spike[0], 0.24 + i * 0.075, this.place.spike[1]); quat.setFromEuler(e.set(0.012 * (i % 2 ? 1 : -1), turn, 0.015 * (i % 3 - 1))).multiply(FLAT); }

  home(card, where, i, pos, quat) {
    const { tray, spots } = this.place;
    if (where === "tray") { pos.set(tray[0] + ((card.alert.id * 7) % 5 - 2) * 0.1, 0.1 + i * 0.04, tray[1] + ((card.alert.id * 3) % 5 - 2) * 0.05); quat.setFromEuler(e.set(0, ((card.alert.id * 5) % 7 - 3) * 0.05, 0)).multiply(FLAT); }
    else if (where === "spike") this.pierced(Math.min(this.done.length, KEEP - 1), card.turn, pos, quat);
    else { const s = spots[where]; pos.set(s[0], 0.025, s[1]); quat.setFromEuler(e.set(0, where ? -0.1 : 0.12, 0)).multiply(FLAT); }
  }

  /** Moves everything one step. True while something moves. */
  update(dt) {
    const { desk, agents, place } = this; let busy = false;
    for (const a of desk.alerts) if (!this.cards.has(a.id) && a.status !== "gone") {
      const slip = this.pool.pop() || this.done.shift()?.slip; if (!slip) continue;
      const app = a.kind.split(".")[0], [x, z] = place.apps[app];
      const card = { alert: a, slip, app, where: "", t: 1, from: new Vector3(x, 0.55, z), fromQ: new Quaternion(), pos: new Vector3(x, 0.55, z), quat: new Quaternion(), turn: ((a.id * 13) % 9 - 4) * 0.16, marks: [] };
      this.cards.set(a.id, card); slip.mesh.visible = true;
    }
    let inTray = 0;
    for (const [id, c] of this.cards) {
      const a = c.alert, k = agents.findIndex((g) => g.alert === a), g = agents[k];
      const where = a.status === "resolved" ? "spike" : a.status === "claimed" && g && g.phase !== "stamp" ? k : a.status === "claimed" && !g ? c.where : "tray";
      if (where !== c.where) { c.where = where; c.t = 0; c.from.copy(c.pos); c.fromQ.copy(c.quat); c.takes = c.first === undefined ? 0.95 : where === "spike" ? 0.85 : 0.72; c.first ??= desk.now; }
      if (where === "tray") { c.i = inTray++; if (a.status === "open") c.marks = []; }
      if (g?.phase === "stamp" && g.t > 0.33) c.marks = ["CLAIMED"];
      if (g?.phase === "finish" && g.t > 0.33) c.marks = ["RESOLVED"];
      const again = a.count + c.marks.join(); if (c.said !== again) { c.said = again; c.slip.print({ kind: a.kind, object: a.object, summary: a.summary, count: a.count, marks: c.marks }); if (a.count > (c.count || 1)) { c.jump = 0; c.count = a.count; } }
      c.t = Math.min(1, c.t + dt / c.takes); const t = c.t, s = t * t * (3 - 2 * t), arc = Math.sin(t * Math.PI);
      this.home(c, where, c.i || 0, v, q);
      const first = c.takes === 0.95, lift = first ? 1.3 : where === "spike" ? 2.4 : 0.5;
      c.pos.lerpVectors(c.from, v, first ? ramp(0.2, 1, t) : s); c.pos.y += arc * lift; if (where === "spike" && t > 0.55) c.pos.y = Math.max(v.y, lerp(2.5, v.y, ramp(0.62, 1, t)));
      c.quat.slerpQuaternions(c.fromQ, q, s);
      if (first) { e.set(arc * 0.7, 0, arc * -0.5); c.quat.multiply(q.setFromEuler(e)); }
      if (c.jump !== undefined) { c.jump += dt / 0.4; if (c.jump >= 1) c.jump = undefined; else c.pos.y += Math.sin(c.jump * Math.PI) * 0.45; busy = true; }
      const m = c.slip.mesh; m.position.copy(c.pos); m.quaternion.copy(c.quat); m.scale.setScalar(first ? 0.75 + 0.25 * ramp(0, 0.4, t) : 1); c.slip.curl(0.03 + arc * 0.16, arc * 0.05);
      if (t < 1) busy = true;
      if (where === "spike" && t >= 1) { this.cards.delete(id); this.done.push({ slip: c.slip, turn: c.turn }); a.status = "gone"; if (this.done.length > KEEP) { const old = this.done.shift().slip; old.mesh.visible = false; this.pool.push(old); } }
    }
    this.done.forEach((d, i) => { this.pierced(i, d.turn, v, q); const m = d.slip.mesh; m.visible = true; m.scale.setScalar(1); if (m.position.distanceTo(v) > 0.001) m.position.lerp(v, 0.35); m.quaternion.copy(q); d.slip.curl(0.03); });
    agents.forEach((a, k) => { this.pose(a, k); if (a.phase !== "idle") busy = true; });
    return busy;
  }

  /** Where agent k stands, from its phase and how far it is in it. */
  pose(a, k) {
    const { place, desk } = this, p = this.poses[k], [hx, hz] = place.homes[k], s = k ? 1 : -1, tray = place.tray, spot = place.spots[k];
    const t = a.lasts ? clamp(a.t / a.lasts) : 1, edgeX = tray[0] + s * 0.78, edgeZ = tray[1] + TRAY.d / 2 + 0.45, workX = spot[0] - s * 0.2, workZ = spot[1] - 0.78;
    if (a.last !== a.phase) { a.last = a.phase; p.fx = p.x; p.fz = p.z; p.fy = p.y; p.froll = p.roll; if (a.phase === "going" || !p.at) { p.fx = p.at ? p.x : hx; p.fz = p.at ? p.z : hz; p.at = true; } }
    Object.assign(p, { y: 0, lean: 0, roll: 0, squash: 0, turn: 0, lid: 1, lookX: 0, lookY: 0 });
    const to = (x, z, n, high = 0.3) => { const m = ramp(0, 1, t); p.x = lerp(p.fx, x, m); p.z = lerp(p.fz, z, m); p.y = lerp(p.fy, 0, ramp(0, 0.25, t)) + hop(t, n) * high; p.roll = Math.sin(t * Math.PI * n) * 0.09 * clamp(Math.abs(x - p.fx)); p.squash = (1 - hop(t, n)) * 0.07 * (t < 1 ? 1 : 0); };
    // up, over the slip, and down on it: contact is at 0.33 s of 0.62
    const stamp = (x, z, y) => { const go = ramp(0, 0.5, t), back = ramp(0.68, 1, t); p.x = lerp(p.fx, x, go); p.z = lerp(p.fz, z, go); p.y = t < 0.5 ? lerp(p.fy, y, go) + Math.sin(clamp(t / 0.5) * Math.PI) * 0.95 : y + back * 0.25; p.lean = Math.sin(clamp(t / 0.5) * Math.PI) * -0.22; p.squash = t > 0.5 ? (1 - back) * 0.16 : 0; p.lookY = 0.8; };
    if (a.phase === "idle") { p.x = hx; p.z = hz; }
    else if (a.phase === "going") { to(edgeX, edgeZ, 3); p.lookY = -0.2; p.turn = Math.PI * 0.9 * ramp(0, 0.3, t) * -s; }
    else if (a.phase === "stamp") { stamp(tray[0] + 0.15 * s, tray[1] + 0.05, 0.13); p.turn = Math.PI * 0.9 * (1 - ramp(0, 0.45, t)) * -s; }
    else if (a.phase === "carry") { to(workX, workZ, 2, 0.75); p.lookY = 0.4; }
    else if (a.phase === "work") { const w = a.t * 1.6; p.x = workX + Math.sin(w * 2.1) * 0.24; p.z = workZ; p.y = hop(w, 2) * 0.07; p.roll = Math.sin(w * 4) * 0.05; p.lookX = Math.sin(w * 2.6) * 0.5; p.lookY = 0.95; p.lean = 0.12; }
    else if (a.phase === "finish") stamp(spot[0] + 0.1, spot[1] + 0.05, 0.05);
    else if (a.phase === "empty") {         // a good look into the empty tray, then a shake of the head
      p.x = edgeX; p.z = edgeZ; const turnBack = ramp(0.38, 0.62, t); p.turn = Math.PI * 0.9 * (1 - turnBack) * -s + (t > 0.62 ? Math.sin((t - 0.62) * 34) * 0.3 * (1 - t) * 2.6 : 0);
      p.lean = 0.16 * (t < 0.4 ? 1 : 0) + ramp(0.55, 0.75, t) * 0.1; p.lid = t > 0.55 ? 0.5 : 1; p.lookY = 0.7;
    }
    else if (a.phase === "home") { to(hx, hz, 2, 0.16); p.lookY = 0.3; }
    else if (a.phase === "down") { p.x = p.fx; p.z = p.fz; const f = ramp(0, 0.5, a.t) , r = Math.min(1, f * f); p.roll = s * -1.5 * r + (r >= 1 ? Math.sin(clamp((a.t - 0.5) / 0.5) * Math.PI * 2) * 0.05 * s : 0); p.y = 0.5 * r + p.fy * (1 - r); p.lid = 0; }
    p.held = a.alert?.lease ? clamp((a.alert.lease.until - desk.now) / 9) : 0;
    return p;
  }
}
