// Paper that bends: the short slips of the race, and the one slip of the story that folds open.
import { DoubleSide, Euler, Group, Mesh, MeshStandardMaterial, PlaneGeometry, Quaternion } from "../vendor/three.js";
import { canvas2d, clamp, lerp, texture } from "./kit.js";
import { drawForm, drawSlip } from "./print.js";

export const SLIP = { w: 1.62, h: 1.08 };
export const FLAT = new Quaternion().setFromEuler(new Euler(-Math.PI / 2, 0, 0));

/** Bends a sheet over its long side. curl: how far its ends rise. */
function bend(mesh, w, curl, wave = 0) {
  if (Math.abs(mesh.curl - curl) + Math.abs(mesh.wave - wave) < 0.002) return;
  mesh.curl = curl; mesh.wave = wave; const p = mesh.geometry.attributes.position;
  for (let i = 0; i < p.count; i++) { const x = (p.getX(i) / w) * 2, y = p.getY(i); p.setZ(i, curl * x * x + wave * Math.sin(x * 2.6 + y * 1.4)); }
  p.needsUpdate = true; mesh.geometry.computeVertexNormals();
}

export class Slip {
  constructor() {
    this.canvas = canvas2d(600, 400); this.map = texture(this.canvas);
    this.mesh = new Mesh(new PlaneGeometry(SLIP.w, SLIP.h, 16, 6), new MeshStandardMaterial({ map: this.map, roughness: 0.9, side: DoubleSide, alphaTest: 0.5 }));
    this.mesh.castShadow = this.mesh.receiveShadow = true; this.mesh.curl = this.mesh.wave = 0; this.mesh.visible = false; this.face = "";
  }
  print(what) { const key = JSON.stringify(what); if (key === this.face) return; this.face = key; drawSlip(this.canvas, what); this.map.needsUpdate = true; }
  curl(c, wave = 0) { bend(this.mesh, SLIP.w, c, wave); }
}

/** One sheet, folded once. Closed it is a slip like the others; open it shows its fields. */
export class Letter {
  constructor() {
    const { w, h } = SLIP; this.g = new Group();
    this.coverCanvas = canvas2d(900, 600); this.cover = texture(this.coverCanvas); this.formCanvas = canvas2d(900, 1200); this.form = texture(this.formCanvas);
    const make = (map) => new MeshStandardMaterial({ map, roughness: 0.92, alphaTest: 0.5 }), inside = make(this.form), outside = make(this.cover);
    const part = (y0) => { const a = new PlaneGeometry(w, h), uv = a.attributes.uv; for (let i = 0; i < uv.count; i++) uv.setY(i, y0 + uv.getY(i) / 2); return new Mesh(a, inside); };
    const low = part(0), high = part(0.5), cover = new Mesh(new PlaneGeometry(w, h), outside), under = new Mesh(new PlaneGeometry(w, h), outside);
    under.rotation.y = Math.PI; under.position.z = -0.005; this.g.add(low, under);
    this.flap = new Group(); this.flap.position.y = h / 2; high.position.y = cover.position.y = h / 2; cover.rotation.x = Math.PI; cover.position.z = -0.005;
    this.flap.add(high, cover); this.g.add(this.flap);
    for (const m of [low, high, cover, under]) m.castShadow = m.receiveShadow = true;
    this.face = ""; this.blocked = null; this.write(false);
  }
  print(what) { const key = JSON.stringify(what); if (key === this.face) return; this.face = key; drawSlip(this.coverCanvas, what); this.cover.needsUpdate = true; }
  write(blocked) { if (blocked === this.blocked) return; this.blocked = blocked; drawForm(this.formCanvas, { blocked }); this.form.needsUpdate = true; }
  /** 0 folded, 1 open. */
  open(o) { this.flap.rotation.x = lerp(Math.PI * 0.99, 0.12, clamp(o)); this.flap.position.z = lerp(0.012, 0, clamp(o)); }
}
