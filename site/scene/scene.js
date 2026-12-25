// The whole desk in one scene. The page gives it a scroll position `u` (in rests from the top of the story), the pointer,
// and the running simulation; everything on screen follows from those. When nothing moves, nothing is drawn.
import {
  CanvasTexture, DirectionalLight, HemisphereLight, Mesh, MeshBasicMaterial, NeutralToneMapping, PCFShadowMap, PerspectiveCamera, PlaneGeometry, PMREMGenerator,
  RoomEnvironment, Scene, ShadowMaterial, SRGBColorSpace, Vector3, WebGLRenderer,
} from "../vendor/three.js";
import { canvas2d, clamp, damp, lerp, ramp } from "./kit.js";
import { makeDesk } from "./desk.js";
import { StampAgent } from "./agents.js";
import { Race } from "./race.js";
import { Tale } from "./tale.js";
import { shots } from "./camera.js";
import { DESK_H, PLACES } from "./places.js";

const FOV = 25, ANSWER_TAKES = 3.4;
const angle = (a) => Math.atan2(Math.sin(a), Math.cos(a));

export function createScene({ canvas, desk, agents }) {
  const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "high-performance" });
  renderer.outputColorSpace = SRGBColorSpace; renderer.toneMapping = NeutralToneMapping;
  renderer.localClippingEnabled = true; renderer.shadowMap.enabled = true; renderer.shadowMap.type = PCFShadowMap;
  const small = Math.min(screen.width, screen.height) < 700;
  let dpr = Math.min(devicePixelRatio || 1, small ? 1.75 : 2);

  const scene = new Scene(), camera = new PerspectiveCamera(FOV, 1, 0.1, 200), pm = new PMREMGenerator(renderer);
  scene.environment = pm.fromScene(new RoomEnvironment(), 0.04).texture; pm.dispose(); scene.environmentIntensity = 0.3;
  const sun = new DirectionalLight("#fff7ea", 2.25), sky = new HemisphereLight("#ffffff", "#dcd0b8", 0.62);
  sun.castShadow = true; sun.shadow.mapSize.setScalar(small ? 1024 : 2048); sun.shadow.radius = 3.5; sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.022;
  Object.assign(sun.shadow.camera, { left: -8.5, right: 8.5, top: 8.5, bottom: -8.5, near: 1, far: 40 });
  sun.position.set(-6.5, 13, 6.5); scene.add(sun, sun.target, sky);

  let floor = new Mesh(new PlaneGeometry(120, 120).rotateX(-Math.PI / 2), new ShadowMaterial({ color: "#3a2c18", opacity: 0.26 }));
  floor.receiveShadow = true; floor.position.y = -DESK_H - 0.01; scene.add(floor);
  const shadows = !/^Apple/.test(navigator.vendor) || shadowsWork();
  if (!shadows) { renderer.shadowMap.enabled = false; sun.castShadow = false; scene.remove(floor); floor = null; }
  /** Some phones answer "dark" to every shadow lookup. Draw nothing but the empty floor: it must come out clear. */
  function shadowsWork() {
    const gl = renderer.getContext(), px = new Uint8Array(4);
    renderer.setSize(16, 16, false); camera.position.set(0, 9, 0.01); camera.lookAt(0, 0, 0); renderer.render(scene, camera); gl.readPixels(8, 8, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    return px[3] < 12;
  }

  const bodies = agents.map((_, k) => { const a = new StampAgent(k + 1); scene.add(a.g); return a; });
  let set = null, race = null, tale = null, path = null, side = "";
  /** The desk is built again only when the window turns from wide to tall. */
  function build(layout) {
    const P = PLACES[layout]; if (P.side === side) return; side = P.side;
    if (set) { scene.remove(set.g, race.g, tale.g); }
    set = makeDesk(P); race = new Race(desk, agents, bodies, P); tale = new Tale(P, side === "front"); scene.add(set.g, race.g, tale.g);
    if (!shadows) {
      const c = canvas2d(512, 512), x = c.getContext("2d"); x.shadowColor = "#3a2c18"; x.shadowBlur = 46; x.shadowOffsetX = 2000; x.beginPath(); x.roundRect(76 - 2000, 76, 360, 360, 12); x.fill();
      const m = new Mesh(new PlaneGeometry(P.W * 1.42, P.D * 1.42).rotateX(-Math.PI / 2), new MeshBasicMaterial({ map: new CanvasTexture(c), transparent: true, opacity: 0.4, depthWrite: false })); m.position.set(0.35, -DESK_H - 0.01, 0.3); set.g.add(m);
    }
  }

  // ------------------------------------------------------------------ state
  const view = { w: 1, h: 1, layout: "wide" }, ptr = { x: 0, y: 0, sx: 0, sy: 0 }, story = { x: 0, z: 0 }, v = new Vector3(), press = {};
  let u = 0, uS = 0, allowed = false, running = false, raf = 0, last = 0, quietFor = 0, frames = 0, slow = 0, dirty = true, onFrame = () => {}, blinkTimer = 0;
  const page = { blocked: false, answer: "", sent: 0 };

  function resize(w, h, layout, hero) {
    Object.assign(view, { w, h, layout }); build(layout);
    renderer.setPixelRatio(dpr); renderer.setSize(w, h, false); camera.aspect = w / h; path = shots(layout, hero, FOV, w / h); dirty = true; wake();
  }

  function pose(dt, now) {
    let busy = false;
    path.aim(camera, uS, view, ptr.sx, ptr.sy);
    const intoStory = ramp(0.14, 0.55, uS);
    if (intoStory < 1) { desk.tick(dt); agents.forEach((a) => a.tick(dt)); }             // away from the hero the race holds its breath
    if (race.update(intoStory < 1 ? dt : 0) && intoStory < 1) busy = true;
    race.g.visible = true; for (const c of race.cards.values()) c.slip.mesh.scale.multiplyScalar(1 - intoStory * 0.999);

    if (page.answer && page.sent < 1) { page.sent = Math.min(1, page.sent + dt / ANSWER_TAKES); busy = true; }
    const answered = Math.max(uS > 3.9 ? page.sent : 0, clamp((uS - 4.6) / 0.42));
    tale.update(uS, answered, page); tale.drawer(uS, set);
    const off = ramp(0.3, 0.95, uS), wide = side === "right"; set.leaf.visible = off < 1; set.leaf.position.set(wide ? -off * off * 11 : 0, Math.sin(off * Math.PI) * 0.35, wide ? 0 : -off * off * 9); set.leaf.rotation.y = wide ? off * 0.16 : 0;
    bodies.forEach((b, k) => {
      const r = race.poses[k], s = tale.pose(k, uS, answered, story), m = intoStory, mix = (key) => lerp(r[key], s[key], m);
      const x = mix("x"), z = mix("z"), sq = mix("squash");
      b.g.position.set(x, mix("y") + (m > 0 && m < 1 ? Math.sin(m * Math.PI * 3) ** 2 * 0.12 * clamp(Math.hypot(r.x - s.x, r.z - s.z)) : 0), z); b.g.rotation.set(mix("lean"), angle(r.turn) * (1 - m) + s.turn * m, mix("roll"), "YXZ"); b.body.scale.set(1 + sq * 0.5, 1 - sq, 1 + sq * 0.5);
      // idle eyes follow the pointer; at work they follow the work
      const free = agents[k].phase === "idle" || m > 0.5 ? 1 : 0.25, faceX = mix("lookX") + ptr.sx * 0.75 * free - x * 0.03 * free, faceY = mix("lookY") + ptr.sy * 0.6 * free;
      if (b.face(faceX, faceY, mix("lid"), now, dt)) busy = true;
    });
    for (const [name, box] of Object.entries(set.apps)) { const t = press[name]; if (t === undefined) continue; press[name] = t + dt; const k = Math.min(1, t / 0.42), b = Math.sin(k * Math.PI * 2) * (1 - k); box.scale.set(1 + b * 0.07, 1 - b * 0.2, 1 + b * 0.07); if (k >= 1) { delete press[name]; box.scale.setScalar(1); } busy = true; }
    sun.target.position.copy(path.target).multiplyScalar(0.4); sun.position.copy(sun.target.position).add(v.set(-6.5, 13, 6.5)); sun.target.updateMatrixWorld();
    return busy;
  }

  function frame(ms) {
    if (!running) return;
    const now = ms / 1000, real = now - last, dt = clamp(real || 0.016, 0.001, 0.05); last = now;
    uS = Math.abs(u - uS) < 0.0004 ? u : damp(uS, u, 9, dt);
    const px = ptr.sx, py = ptr.sy; ptr.sx = damp(px, ptr.x, 5, dt); ptr.sy = damp(py, ptr.y, 5, dt);
    const moving = pose(dt, now) || uS !== u || Math.abs(ptr.sx - px) + Math.abs(ptr.sy - py) > 0.0003 || dirty;
    dirty = false; renderer.render(scene, camera); onFrame(uS);
    quietFor = moving ? 0 : quietFor + dt;
    if (quietFor > 0.25) { running = false; return; }                                   // still: stop until something happens
    raf = requestAnimationFrame(frame);
    if (++frames > 40 && real < 0.2) { slow = slow * 0.95 + (real > 0.026 ? 0.05 : 0); if (slow > 0.6 && dpr > 1) { dpr = Math.max(1, dpr * 0.75); slow = 0; frames = 0; renderer.setPixelRatio(dpr); renderer.setSize(view.w, view.h, false); } }
  }
  function wake() { quietFor = 0; if (allowed && !running && path) { running = true; last = performance.now() / 1000; raf = requestAnimationFrame(frame); } }
  function blink() { clearTimeout(blinkTimer); if (!allowed) return; blinkTimer = setTimeout(() => { const b = bodies[Math.random() < 0.5 ? 0 : 1]; b.blink(performance.now() / 1000); wake(); blink(); }, 2600 + Math.random() * 3600); }

  const toScreen = (p) => { p.project(camera); return [(p.x * 0.5 + 0.5) * view.w, (0.5 - p.y * 0.5) * view.h]; };
  /** The box on screen around something x wide, y high and z deep, standing at p. */
  function around(p, w, h, d) {
    const xs = [], ys = [];
    for (const a of [-1, 1]) for (const b of [0, 1]) for (const c of [-1, 1]) { const [x, y] = toScreen(v.set(p.x + (a * w) / 2, p.y + b * h, p.z + (c * d) / 2)); xs.push(x); ys.push(y); }
    const x = Math.min(...xs), y = Math.min(...ys); return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
  }
  return {
    resize, wake,
    set onFrame(f) { onFrame = f; },
    setScroll(x, jump) { if (x === u && !jump) return; u = x; if (jump) uS = x; wake(); },
    pointer(x, y, inside) { ptr.x = inside ? (x / view.w) * 2 - 1 : 0; ptr.y = inside ? (y / view.h) * 2 - 1 : 0; wake(); },
    dropped(app) { press[app] = 0; wake(); },
    refuse(on) { page.blocked = on; dirty = true; wake(); },
    answer(text) { page.answer = text; page.sent = 0; dirty = true; wake(); },
    agentBox: (k) => around(bodies[k].g.position, 1.0, 1.55, 0.8),
    appBox: (name) => around(set.apps[name].position, 1.72, 1.12, 1.05),
    allow(on) { allowed = on; if (on) { wake(); blink(); } else { running = false; cancelAnimationFrame(raf); clearTimeout(blinkTimer); } },
    get still() { return !running; },
  };
}
