// The scroll story: one slip that opens, is claimed, comes back when its agent dies, meets its card, asks you, and is done.
// Every position follows from the scroll `u` and from how far your answer has travelled.
import { Euler, Group, Mesh, MeshStandardMaterial, PlaneGeometry, Quaternion, Shape, ShapeGeometry, Vector3 } from "../vendor/three.js";
import { add, board, canvas2d, clamp, dice, lerp, paper, ramp, texture } from "./kit.js";
import { drawLease } from "./print.js";
import { FLAT, Letter } from "./slips.js";

const LEASE_W = 4.6, LEASE_H = 0.5;
const e = new Euler(), v = new Vector3(), v1 = new Vector3(), q1 = new Quaternion();
const lying = (turn = 0) => new Quaternion().setFromEuler(new Euler(0, turn, 0)).multiply(FLAT);
const upright = (x, y) => new Quaternion().setFromEuler(new Euler(x, y, 0));
const hop = (t, n) => Math.abs(Math.sin(t * Math.PI * n));

export class Tale {
  constructor(P, tall) {
    this.P = P; this.g = new Group(); this.letter = new Letter(); this.g.add(this.letter.g);
    this.leaseCanvas = canvas2d(1410, 150); this.lease = texture(this.leaseCanvas); this.left = -1;
    this.strip = new Mesh(new PlaneGeometry(LEASE_W, LEASE_H, 60, 2), new MeshStandardMaterial({ map: this.lease, roughness: 0.92, alphaTest: 0.5, side: 2 })); this.strip.castShadow = this.strip.receiveShadow = true; this.strip.rotation.x = -Math.PI / 2; this.g.add(this.strip);
    this.flame = new Group(); this.g.add(this.flame);
    const lick = (w, h, col, z) => { const s = new Shape(); s.moveTo(0, 0); s.quadraticCurveTo(-w, h * 0.12, -w * 0.72, h * 0.45); s.quadraticCurveTo(-w * 0.45, h * 0.72, w * 0.1, h); s.quadraticCurveTo(w * 0.12, h * 0.74, w * 0.62, h * 0.52); s.quadraticCurveTo(w * 1.05, h * 0.2, 0, 0); const m = add(this.flame, new ShapeGeometry(s, 14), paper(col, { side: 2 }), 0, 0, z); return m; };
    this.licks = [lick(0.2, 0.62, "#c2571f", 0), lick(0.13, 0.4, "#e9a13b", 0.03), lick(0.07, 0.22, "#f6e3a6", 0.05)];
    const r = dice(5); this.ash = Array.from({ length: 9 }, (_, i) => { const m = add(this.g, board(0.05 + r() * 0.09, 0.04 + r() * 0.05, 0.012, 0.015, 0.003), paper("#2b2622"), 0, 0.01, 0); m.rotation.y = r() * 6; m.at = 0.97 - i * 0.1 - r() * 0.04; m.off = (r() - 0.5) * 0.5; return m; });

    // the places of the slip, one after the other: [from, to, position, turn, scale, height of the arc]
    const [bx, bz] = P.apps.bills, lie = tall ? [-2.4, 2.12] : [-2.6, 2.4], [tx, tz] = P.tray, [ax, az] = P.ask, [sx, sz] = P.spots[1];
    this.hover = new Vector3(tall ? 0 : -2.35, 1.35, tall ? 2.2 : 3.1); this.lie = lie;
    this.way = [
      [0, 0, new Vector3(bx, 0.6, bz), lying(), 0.7, 0],
      [0.22, 0.8, this.hover, upright(-0.12, -0.08), 1, 1.0],
      [1.5, 1.76, new Vector3(lie[0], 0.03, lie[1]), lying(0.04), 1, 0.2],
      [2.76, 2.96, new Vector3(tx, 0.1, tz), lying(-0.06), 1, 0.9],
      [3.62, 3.95, new Vector3(ax, 0.05, az), lying(tall ? 0.05 : -0.1), 1.3, 1.5],
    ];
    this.back = new Vector3(sx, 0.03, sz); this.backQ = lying(-0.1); this.spikeQ = lying(0.5);
  }

  /** u: scroll. a: how far the answer is, 0 to 1. busy hands of the page: which fetch is on the slip, what you said. */
  update(u, a, { blocked, answer }) {
    const { P, way, letter } = this, L = letter.g, i = way.findLastIndex((w) => u >= w[0]), w = way[i], from = way[Math.max(0, i - 1)], t = w[1] > w[0] ? ramp(w[0], w[1], u) : 1;
    L.position.lerpVectors(from[2], w[2], t); L.position.y += Math.sin(t * Math.PI) * w[5]; L.quaternion.slerpQuaternions(from[3], w[3], t); L.scale.setScalar(lerp(from[4], w[4], t));
    if (a > 0) {                                    // back over the line, under the stamp, onto the spike
      const over = ramp(0.08, 0.42, a), up = ramp(0.72, 1, a);
      L.position.lerpVectors(way[4][2], this.back, over); L.position.y += Math.sin(over * Math.PI) * 1.2; L.quaternion.slerpQuaternions(way[4][3], this.backQ, over); L.scale.setScalar(lerp(1.3, 1, over));
      if (up > 0) { v.set(P.spike[0], 0.5, P.spike[1]); L.position.lerp(v, up); L.position.y = lerp(0.03, 0.5, up) + Math.sin(up * Math.PI) * 2.3; L.quaternion.slerp(this.spikeQ, up); }
    }
    L.visible = u > 0.2;
    letter.open(ramp(0.72, 1.0, u) * (1 - ramp(1.46, 1.66, u))); letter.write(blocked);
    const claimed = (u > 1.8 && u < 2.8) || u > 3.5, asks = u > 3.78;
    letter.print({ kind: "bills.entry.created", object: "entry:412", summary: "Cloud backup, renews yearly", question: asks ? "This bill is here twice. Keep both?" : "", answer: asks && a > 0.04 ? answer || "Keep both." : "", marks: a > 0.58 ? ["RESOLVED"] : claimed && !asks ? ["CLAIMED"] : [] });

    // the lease burns from its far end
    const left = 1 - clamp((u - 1.98) / 0.76), out = ramp(1.8, 1.94, u), shown = u > 1.8 && u < 2.78 && left > 0.03, x0 = this.lie[0] + (this.strip.width = 0.72), z0 = this.lie[1] + 0.27;
    this.strip.visible = shown;
    if (shown) {
      const step = Math.round(left * 260) / 260; if (step !== this.left) { this.left = step; drawLease(this.leaseCanvas, step); this.lease.needsUpdate = true; }
      this.strip.scale.x = out; this.strip.position.set(x0 + (LEASE_W / 2) * out, 0.035, z0);
      const p = this.strip.geometry.attributes.position, edge = (step - 0.5) * LEASE_W;
      for (let k = 0; k < p.count; k++) { const d = clamp(1 - (edge - p.getX(k)) / 0.55); p.setZ(k, left < 1 ? d * d * 0.16 : 0); }
      p.needsUpdate = true; this.strip.geometry.computeVertexNormals();
    }
    const burning = shown && left < 0.995 ? ramp(0, 0.03, 1 - left) * ramp(0.03, 0.09, left) : 0;
    this.flame.visible = burning > 0.01; this.flame.scale.setScalar(burning); this.flame.position.set(x0 + LEASE_W * left - 0.03, 0.1, z0 + 0.02);
    this.licks.forEach((m, k) => { m.rotation.z = Math.sin(left * 70 + k * 1.9) * 0.16; m.scale.y = 1 + Math.sin(left * 93 + k * 2.4) * 0.14; });
    for (const m of this.ash) { const f = u < 2.95 ? ramp(m.at, m.at - 0.03, left) : 0; m.visible = u > 1.9 && left < m.at && u < 3.1; m.scale.setScalar(u > 2.95 ? 1 - ramp(2.95, 3.08, u) : 1); m.position.set(x0 + m.at * LEASE_W, 0.004 + (1 - f) * 0.1, z0 + m.off); }
  }

  /** Where agent k is in the story. Written into p, in the same terms as in the race. */
  pose(k, u, a, p) {
    const { P, lie } = this, [hx, hz] = P.homes[k], tall = P.side === "front";
    Object.assign(p, { x: hx, z: hz, y: 0, lean: 0, roll: 0, squash: 0, turn: 0, lid: 1, lookX: 0, lookY: 0 });
    const go = (x, z, t, n = 3, high = 0.24) => { p.x = lerp(p.x, x, ramp(0, 1, t)); p.z = lerp(p.z, z, ramp(0, 1, t)); if (t > 0 && t < 1) p.y += hop(t, n) * high; };
    const press = (x, z, t) => { const g = ramp(0, 0.5, t), b = ramp(0.7, 1, t), px = p.x, pz = p.z; p.x = lerp(px, x, g * (1 - b)); p.z = lerp(pz, z, g * (1 - b)); p.y += t < 0.5 ? lerp(0, 0.05, g) + Math.sin(clamp(t / 0.5) * Math.PI) * 0.9 : 0.05 * (1 - b) + Math.sin(b * Math.PI) * 0.3; p.squash = t > 0.5 ? (1 - b) * 0.15 : 0; };
    if (u < 1.6) { const up = ramp(0.35, 0.8, u); p.lookY = -up; p.lookX = (k ? -0.7 : 0.55) * up; p.lean = -0.12 * up; if (!tall) p.x += (k ? 0.85 : 0.8) * up * (1 - ramp(1.46, 1.58, u)); }
    if (k === 0 && u >= 1.55 && u < 3.3) {
      const t = clamp((u - 1.7) / 0.18), f = ramp(1.94, 2.06, u), up = ramp(2.98, 3.16, u);
      go(lie[0] + (tall ? 1.5 : 1.55), lie[1] - 1.15, clamp((u - 1.55) / 0.14));
      if (t > 0 && t < 1) press(lie[0] + 0.1, lie[1], t);
      const fall = f * f * (1 - up); p.roll = 1.5 * fall; p.y += 0.5 * fall; p.lid = fall > 0.4 ? 0 : 1; p.lookY = 0.5 * (1 - fall);
      if (u > 3.0) go(hx, hz, up);
    }
    if (k === 1 && u >= 1.6 && u < 2.9) { const s = ramp(2.0, 2.15, u) * (1 - ramp(2.7, 2.9, u)); p.lookX = -0.9 * s; p.lookY = 0.55 * s; p.turn = -0.5 * s; }
    if (k === 1 && u >= 2.85) {                      // reads the card, walks the question to the line, waits, finishes
      const [wx, wz] = P.wait, front = P.D / 2 - 0.62, read = clamp((u - 2.86) / 0.2), line = clamp((u - 3.6) / 0.3);
      go(tall ? 2.55 : P.drawerX + 2.75, front, read); const r = ramp(0.6, 1, read) * (1 - ramp(0, 0.4, line)); p.lookX = -0.85 * r; p.lookY = 0.15 * r; p.turn = -0.45 * r;
      go(wx, wz, line); const l = ramp(0.6, 1, line) * (1 - ramp(0.05, 0.2, a)); p.turn += (tall ? 0 : 0.75) * l; p.lookX += (tall ? -0.4 : 0.5) * l; p.lookY += (tall ? 0.8 : 0.3) * l;
      if (a > 0) { const [sx, sz] = P.spots[1]; go(sx - 0.3, sz - 1.0, clamp((a - 0.18) / 0.24), 2); const t = clamp((a - 0.46) / 0.24); if (t > 0 && t < 1) press(sx + 0.05, sz, t); if (a > 0.76) go(hx, hz, clamp((a - 0.76) / 0.2), 2, 0.14); }
    }
    const night = k ? ramp(5.02, 5.16, u) : ramp(4.96, 5.1, u); p.lid = Math.min(p.lid, 1 - night); p.lean += night * 0.05; p.roll += night * (k ? 0.05 : -0.05); p.lookY = lerp(p.lookY, 0.7, night);
    return p;
  }

  /** The drawer and its card: how far it is pulled out, and where the card floats. */
  drawer(u, desk) {
    const pull = ramp(2.62, 2.98, u) * (1 - ramp(3.52, 3.84, u)), rise = ramp(2.83, 3.04, u) * (1 - ramp(3.5, 3.72, u)), tall = this.P.side === "front";
    desk.drawer.position.z = pull * 2.7;
    const b = desk.book; b.visible = pull > 0.02; const z = desk.drawerFront - 0.45 + pull * 2.7;
    v.set(this.P.drawerX - 0.1, -1.44, z); v1.set(this.P.drawerX - 0.1, tall ? 1.55 : 1.42, z + 0.25); b.position.lerpVectors(v, v1, rise); b.scale.setScalar(lerp(0.96, 1, rise));
    b.quaternion.setFromEuler(e.set(-0.14, 0, 0)).slerp(q1.setFromEuler(e.set(-0.2, tall ? 0.06 : 0.16, 0.015)), rise);
  }
}
