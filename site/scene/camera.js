// Where the camera stands at each rest, worked out from the window and the room the words leave.
import { Vector3 } from "../vendor/three.js";
import { lerp } from "./kit.js";

// from, to: the scroll positions it rests between. at: the point it looks at. az, el: from where, in degrees.
// fit: the width and height that must be in the picture. box: the part of the window it may use (left, top, right, bottom).
const plan = {
  wide: (hero) => [
    { from: 0, to: 0.12, at: [-0.1, 0.05, 0.0], az: 28, el: 35, fit: [14.6, 8.3], box: hero },
    { from: 0.95, to: 1.45, at: [-1.45, 1.75, 3.1], az: -9, el: 17, fit: [3.9, 2.75], box: [0.43, 0.1, 1.0, 0.96] },
    { from: 1.95, to: 2.5, at: [-0.1, 0.1, 1.2], az: -10, el: 38, fit: [7.5, 5.0], box: [0.38, 0.1, 1.02, 0.96] },
    { from: 2.98, to: 3.5, at: [-0.7, 0.65, 4.1], az: 10, el: 23, fit: [5.9, 4.9], box: [0.425, 0.08, 1.02, 0.98] },
    { from: 3.98, to: 4.55, at: [4.1, 0.0, 0.2], az: -20, el: 46, fit: [5.6, 5.8], box: [0.0, 0.08, 0.6, 0.98] },
    { from: 5.1, to: 99, at: [1.35, 0, 0.2], az: 14, el: 34, fit: [10.6, 6.4], box: [0.37, 0.12, 1.02, 0.98] },
  ],
  tall: (hero) => [
    { from: 0, to: 0.12, at: [0, 0, -0.05], az: -10, el: 47, fit: [7.7, 9.6], box: hero },
    { from: 0.95, to: 1.45, at: [0, 1.88, 2.2], az: -6, el: 17, fit: [2.05, 2.55], box: [0.02, 0.43, 0.98, 0.985] },
    { from: 1.95, to: 2.5, at: [-0.1, 0.2, 1.5], az: -8, el: 44, fit: [7.3, 4.6], box: [0.0, 0.44, 1.0, 0.98] },
    { from: 2.98, to: 3.5, at: [-0.1, 0.95, 6.6], az: 9, el: 25, fit: [5.1, 4.2], box: [0.0, 0.42, 1.0, 1.0] },
    { from: 3.98, to: 4.55, at: [0, 0.1, 3.3], az: -7, el: 38, fit: [7.0, 3.6], box: [0.0, 0.58, 1.0, 0.98] },
    { from: 5.1, to: 99, at: [0, 0, 1.4], az: 10, el: 44, fit: [7.2, 7.6], box: [0.0, 0.36, 1.0, 1.0] },
  ],
};
plan.low = (hero) => plan.wide(hero).map((s, i) => (i === 0 ? s : { ...s, box: i === 4 ? [0, 0.06, 0.6, 0.98] : [Math.max(s.box[0], 0.42), 0.06, 1.0, 0.98] }));

export function shots(layout, hero, fov, aspect) {
  const tan = Math.tan((fov * Math.PI) / 360);
  const list = plan[layout](hero).map((s) => {
    const w = s.box[2] - s.box[0], h = s.box[3] - s.box[1];
    return { ...s, at: new Vector3(...s.at), d: Math.max(s.fit[0] / (w * 2 * tan * aspect), s.fit[1] / (h * 2 * tan)), x: (s.box[0] + s.box[2]) / 2 - 0.5, y: (s.box[1] + s.box[3]) / 2 - 0.5 };
  });
  const target = new Vector3();
  return {
    target,
    aim(camera, u, view, px, py) {
      let i = list.findIndex((s) => u <= s.to); if (i < 0) i = list.length - 1;
      const b = list[i], a = list[Math.max(0, i - 1)];
      let t = i === 0 || u >= b.from ? 1 : (u - a.to) / (b.from - a.to); t = t * t * t * (t * (t * 6 - 15) + 10);
      const az = ((lerp(a.az, b.az, t) + px * 3.2) * Math.PI) / 180, el = ((lerp(a.el, b.el, t) + py * 2.2) * Math.PI) / 180, d = Math.exp(lerp(Math.log(a.d), Math.log(b.d), t));
      target.lerpVectors(a.at, b.at, t);
      camera.position.set(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)).multiplyScalar(d).add(target);
      camera.near = Math.max(0.1, d * 0.1); camera.far = d * 4 + 30;
      camera.setViewOffset(view.w, view.h, -lerp(a.x, b.x, t) * view.w, -lerp(a.y, b.y, t) * view.h, view.w, view.h);
      camera.lookAt(target); camera.updateMatrixWorld();
    },
  };
}
