// Small sums and shapes that every part of the desk uses.
import { BufferAttribute, BufferGeometry, CanvasTexture, ExtrudeGeometry, Mesh, MeshStandardMaterial, Shape, ShapeGeometry, SRGBColorSpace } from "../vendor/three.js";

export const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
export const lerp = (a, b, t) => a + (b - a) * t;
export const ramp = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };
export const damp = (a, b, rate, dt) => lerp(a, b, 1 - Math.exp(-rate * dt));

export const INK = "#1c1a17", CLARET = "#7a2e4d", GROUND = "#f4f0e7", CARD = "#fcfbf8", RAISED = "#eae3d5", LINE = "#d5ccb9", LINE2 = "#a89e8a", MUTED = "#57524a";
// copy paper: every app writes on its own colour
export const PAPER = { bills: "#f3dd94", photos: "#f0bfb4", notes: "#b9d3da" };

export function rounded(w, h, r) {
  const s = new Shape(), x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0);
  s.lineTo(x + w, y + h - r); s.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2);
  s.lineTo(x + r, y + h); s.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI);
  s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5);
  return s;
}

/** A sheet of card lying down: w wide, d deep, h thick, its underside at y = 0. */
export function board(w, d, h, r = 0.08, bevel = 0.02) {
  const g = new ExtrudeGeometry(rounded(w - bevel * 2, d - bevel * 2, Math.max(0.01, r - bevel)), { depth: Math.max(0.001, h - bevel * 2), bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelSegments: 3, curveSegments: 8 });
  return g.translate(0, 0, bevel).rotateX(-Math.PI / 2);
}

/** A flat rounded picture in the x-y plane, filled from edge to edge. */
export function sheet(w, h, r = 0.05) {
  const g = new ShapeGeometry(rounded(w, h, r), 8), p = g.attributes.position, uv = g.attributes.uv;
  for (let i = 0; i < p.count; i++) uv.setXY(i, p.getX(i) / w + 0.5, p.getY(i) / h + 0.5);
  return g;
}

/** More points on a soft curve through the given ones. */
export function smooth(points, n = 5) {
  const out = [], at = (i) => points[clamp(i, 0, points.length - 1)], mix = (a, b, c, d, t) => 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3);
  for (let i = 0; i < points.length - 1; i++) for (let k = 0; k < n; k++) out.push([0, 1].map((j) => mix(at(i - 1)[j], at(i)[j], at(i + 1)[j], at(i + 2)[j], k / n)));
  return [...out, points.at(-1)].map(([r, y]) => [Math.max(0, r), y]);
}

/** A turned shape: points are [radius, height] from the bottom up. */
export function turned(points, seg = 56) {
  const pos = [], idx = [], n = points.length;
  for (let s = 0; s <= seg; s++) { const a = (s / seg) * Math.PI * 2 - Math.PI / 2; for (const [r, y] of points) pos.push(Math.cos(a) * r, y, -Math.sin(a) * r); }
  for (let s = 0; s < seg; s++) for (let i = 0; i < n - 1; i++) { const a = s * n + i, b = a + n; idx.push(a, b, a + 1, b, b + 1, a + 1); }
  const g = new BufferGeometry();
  g.setAttribute("position", new BufferAttribute(new Float32Array(pos), 3)); g.setIndex(idx); g.computeVertexNormals();
  const nrm = g.attributes.normal, last = seg * n;                 // the seam: both edges get the same normals
  for (let i = 0; i < n; i++) { const x = nrm.getX(i) + nrm.getX(last + i), y = nrm.getY(i) + nrm.getY(last + i), z = nrm.getZ(i) + nrm.getZ(last + i), m = Math.hypot(x, y, z) || 1; nrm.setXYZ(i, x / m, y / m, z / m); nrm.setXYZ(last + i, x / m, y / m, z / m); }
  return g;
}

export const canvas2d = (w, h) => { const c = document.createElement("canvas"); c.width = Math.round(w); c.height = Math.round(h); return c; };
export function texture(c, aniso = 8) { const t = new CanvasTexture(c); t.colorSpace = SRGBColorSpace; t.anisotropy = aniso; return t; }
export const paper = (color, more = {}) => new MeshStandardMaterial({ color, roughness: 0.92, metalness: 0, ...more });

export function add(parent, geometry, material, x = 0, y = 0, z = 0, shadow = true) {
  const m = new Mesh(geometry, material);
  m.position.set(x, y, z); m.castShadow = shadow; m.receiveShadow = true;
  parent.add(m);
  return m;
}

export function dice(seed) { let s = seed; return () => (s = (s * 16807) % 2147483647) / 2147483647; }
