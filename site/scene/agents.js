// An agent is a rubber stamp with two eyes. Its face looks at +z, its rubber stands on y = 0.
import { ExtrudeGeometry, Group, Mesh, MeshStandardMaterial } from "../vendor/three.js";
import { CARD, CLARET, INK, add, board, canvas2d, clamp, damp, paper, rounded, sheet, smooth, texture, turned } from "./kit.js";
import { drawLabel } from "./print.js";

const KNOB = 1.12;
let eyeShape = null;

export class StampAgent {
  constructor(n) {
    this.g = new Group(); this.body = new Group(); this.g.add(this.body);
    const wood = paper(n === 1 ? CLARET : INK, { roughness: 0.55 }), c = canvas2d(360, 100); drawLabel(c, n);
    add(this.body, board(1.18, 0.74, 0.07, 0.05, 0.015), paper("#4d1f32"));
    add(this.body, board(1.24, 0.8, 0.3, 0.1, 0.04), paper("#e2d3b0"), 0, 0.06, 0);
    add(this.body, sheet(0.92, 0.2, 0.03), new MeshStandardMaterial({ map: texture(c), roughness: 0.9 }), 0, 0.21, 0.403, false);
    add(this.body, turned(smooth([[0, 0.35], [0.3, 0.35], [0.31, 0.4], [0.2, 0.48], [0.15, 0.6], [0.17, 0.7], [0.3, 0.82], [0.42, 0.97], [0.46, 1.13], [0.43, 1.3], [0.33, 1.44], [0.18, 1.52], [0, 1.545]])), wood);
    eyeShape ??= new ExtrudeGeometry(rounded(0.115, 0.19, 0.057), { depth: 0.03, bevelEnabled: true, bevelSize: 0.01, bevelThickness: 0.012, bevelSegments: 2, curveSegments: 8 });
    const white = new MeshStandardMaterial({ color: CARD, roughness: 0.5 });
    this.eyes = [-1, 1].map((s) => { const e = new Mesh(eyeShape, white); this.body.add(e); e.side = s; return e; });
    this.look = { x: 0, y: 0 }; this.lid = 1; this.blinkAt = 0; this.wantLid = 1;
  }

  blink(now) { this.blinkAt = now; }

  /** x, y: where it looks, -1 to 1. lid: 1 awake, 0 asleep. True while something is still moving. */
  face(x, y, lid, now, dt) {
    const l = this.look, before = l.x + l.y + this.lid;
    l.x = damp(l.x, clamp(x, -1, 1), 11, dt); l.y = damp(l.y, clamp(y, -1, 1), 11, dt); this.lid = damp(this.lid, lid, 13, dt);
    const b = clamp((now - this.blinkAt) / 0.2), shut = b < 1 ? 1 - Math.sin(b * Math.PI) : 1, open = Math.max(0.12, this.lid * shut);
    for (const e of this.eyes) {
      const a = e.side * 0.36 + l.x * 0.42, t = 0.1 + l.y * -0.34, r = 0.445 * Math.cos(t);
      e.position.set(Math.sin(a) * r, KNOB + Math.sin(t) * 0.42, Math.cos(a) * r); e.rotation.set(-t, a, 0, "YXZ"); e.scale.y = open;
    }
    return Math.abs(before - l.x - l.y - this.lid) > 0.0004 || b < 1;
  }
}
