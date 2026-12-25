// Диктум, the DT-1 robot recorder that sits on a window while Dictum is minimised (6.2, core/overlay.py).
// The site's 3D recorder with rubber-hose arms and legs, drawn live: moods are poses (functions of time returning
// numbers), a change of mood blends the numbers, so he never jumps from one pose to another. Units are the model's;
// the seat (the edge he sits on) is y = SEAT and lands on SEAT_LINE of the picture.
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

// The picture: 240 × 343 at scale 1, the seat 255 px down, the soles of a standing robot 310 px down.
// core/overlay.py has the same numbers.
export const BOX = { w: 240, h: 343, seat: 255, feet: 310 };
const SEAT = -4.7, FLOOR = SEAT - 3.22;

const TAU = Math.PI * 2;
const V = (x, y, z) => new THREE.Vector3(x, y, z);
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const smooth = (a, b, x) => { x = clamp((x - a) / (b - a)); return x * x * (3 - 2 * x); };
const pulse = (p, a, b, e = .05) => smooth(a, a + e, p) * (1 - smooth(b - e, b, p));
const sn = (p, k = 1, o = 0) => Math.sin(TAU * (k * p + o));
const blinkAt = (p, at) => { const d = Math.abs(p - at); return d < .012 ? .1 : d < .02 ? .55 : 1; };

/* ── the poses ────────────────────────────────────────────────────────────
   yaw/roll/pitch of the body, sq (squash), hands hL/hR with a turn rL/rR and dL/dR (1 = fingers down), feet fL/fR with
   a swing sL/sR, stand (1 = the feet stay on the floor), drop and grip (hiding behind the edge), paper and pencil,
   led, btn (how far the button is pressed), and the face: x, y, w, h, gap, open. `kind` and `wave` switch at a blink. */
const HANG_L = [-3.75, -3.55, .55], HANG_R = [3.75, -3.55, .55];
const REST_L = [-3.95, -3.85, 1.15], REST_R = [3.95, -3.85, 1.15];
const BASE = {
  yaw: 0, roll: 0, pitch: 0, sq: 0, hop: 0, drop: 0, grip: 0, stand: 0,
  hL: REST_L, hR: REST_R, rL: [-.35, 0, .12], rR: [-.35, 0, -.12], dL: 1, dR: 1,
  fL: [-1.7, -7, 2.1], fR: [1.7, -7, 2.1], sL: 0, sR: 0,
  paper: [0, -1.75, 2.35, -.5, .06, .03], paperOn: 0, ink: 0, pencil: [.6, -1.5, 3, -.35, 0, -.65], pencilOn: 0,
  led: 0, btn: 0, fx: 0, fy: 0, fw: 230, fh: 430, gap: 400, cy: 512, open: 1, wave: 0,
};
const rest = st => (st ? { hL: HANG_L, hR: HANG_R, rL: [0, 0, .05], rR: [0, 0, -.05] } : {});

const POSES = {
  idle: { period: 11, make(p, c) {                         // looks around for a moment, then sits still
    const a = pulse(p, .05, .2, .04), b = pulse(p, .27, .42, .04), look = b - a, w = pulse(p, .02, .46, .06);
    return { yaw: (c.st ? -.1 : -.16) + look * .14, roll: w * sn(p, 6) * .012, pitch: -.03, ...rest(c.st),
      fL: [-1.7, -7 + .1 * w * Math.abs(sn(p, 6)), 2.1 + .7 * w * sn(p, 6)], fR: [1.7, -7 + .1 * w * Math.abs(sn(p, 6, .25)), 2.1 + .7 * w * sn(p, 6, .42)],
      sL: .3 * w * sn(p, 6, -.06), sR: .3 * w * sn(p, 6, .36), fx: look * 150, open: blinkAt(p, .235) * blinkAt(p, .47) * blinkAt(p, .8) };
  } },
  rec: { period: 3, make(p, c) {                           // a hand at the ear, nodding along
    const nod = Math.max(0, sn(p, 3)) ** 2 * c.level;
    return { yaw: .2, roll: -.085 + .01 * sn(p), pitch: .035 + .03 * nod, sq: -.008 * nod, ...rest(c.st),
      hR: [3.95, 2.15 + .06 * sn(p), 1.15], rR: [.1, -.75, .18], dR: 0,
      fL: [-1.7, -7, 2.15 + .1 * sn(p)], fR: [1.7, -6.95, 2.2], sR: -.34 * nod,
      cy: 310, fh: 330, fw: 210, open: blinkAt(p, .42), wave: 1, led: c.ledBlink, btn: 1 };
  } },
  pause: { period: 3, make: p => ({                        // both ears covered, the eyes are the pause sign
    yaw: -.12, roll: .01 * sn(p), pitch: -.02, sq: .004 * sn(p, 2),
    hL: [-3.62, 2.35, .75], hR: [3.62, 2.35, .75], rL: [0, .35, -.1], rR: [0, -.35, .1], dL: 0, dR: 0,
    fL: [-1.7, -7, 2.1 + .12 * sn(p)], fR: [1.7, -7, 2.1 + .12 * sn(p, 1, .3)], sL: .05 * sn(p), sR: .05 * sn(p, 1, .3),
    fw: 200, fh: 600, gap: 210, btn: .5 }) },
  sleep: { period: 4, make(p, c) {
    const b = (1 - Math.cos(TAU * p)) / 2;
    return { yaw: .12, roll: (c.st ? .07 : .13) + .012 * b, pitch: .07 + .02 * b, sq: .012 * b,
      hL: [-3.7, -3.9, 1.5], hR: [3.55, -4.2, 1.4], rL: [-.5, 0, .25], rR: [-.5, 0, -.25], ...rest(c.st),
      fL: [-1.75, -7.1, 1.95], fR: [1.65, -7.1, 1.95], sL: .16, sR: .12, fx: -120, led: .35, btn: 1 };
  } },
  whisper: { period: 3, make(p, c) {                       // leans towards you, big eyes
    const n = sn(p);
    return { yaw: -.1 + .02 * n, roll: .06, pitch: .2 + .012 * n, ...rest(c.st),
      hL: [-3.75, 2.5 + .05 * n, 1.25], rL: [.12, .75, -.18], dL: 0,
      fL: [-1.7, -6.9, 1.7], fR: [1.7, -6.9, 1.7], sL: .25, sR: .25, fw: 290, fh: 500, cy: 502, open: blinkAt(p, .7), led: .6 + .4 * sn(p, 2), btn: 1 };
  } },
  work: { period: 4, make(p, c) {                          // writes it down; the sheet fills with the progress
    const line = (p * 3) % 1, row = Math.floor(clamp(c.progress, 0, .99) * 6);
    const px = -.85 + line * 1.7, py = -1.05 - row * .3, j = .09 * sn(p, 24);
    return { yaw: .1, roll: .015 * sn(p, 3), pitch: .06, paper: [-.15, -1.75, 2.35, -.5, .06, .03], paperOn: 1, ink: clamp(c.progress, .04, 1),
      hL: [-1.95, -2.7, 2.55], rL: [.25, .3, -.75], dL: 0, hR: [1.05 + px * .6, py - 1.35 + j, 3.35], rR: [.1, .2, .55], dR: 0,
      pencil: [px * .75 + .05, py - .25 + j, 3 + .05 * row, -.35, 0, -.65], pencilOn: 1,
      fL: [-1.7, -7, 2.2 + .1 * sn(p)], fR: [1.7, -7, 2.2], sR: -.1, fx: -20 + (line - .5) * 150, fy: 150, fh: 300, open: blinkAt(p, .98) };
  } },
  done: { period: 2.4, make(p) {                           // the sheet over his head
    const h = Math.abs(sn(p, 2));
    return { yaw: -.12 + .05 * sn(p), roll: .03 * sn(p), pitch: -.05, sq: .012 * (h - .5), paper: [0, 6.95 + .14 * h, 1.2, .12, 0, .05 * sn(p)], paperOn: 1, ink: 1,
      hL: [-2.05, 5 + .14 * h, 1.3], hR: [2.05, 5 + .14 * h, 1.3], rL: [0, 0, -.1], rR: [0, 0, .1], dL: 0, dR: 0,
      fL: [-1.7, -6.8, 2.2 + .8 * sn(p, 2)], fR: [1.7, -6.8, 2.2 - .8 * sn(p, 2)], sL: .35 * sn(p, 2), sR: -.35 * sn(p, 2), fy: 20 * h };
  } },
  happy: { period: 1.6, make(p, c) {
    const h = Math.abs(sn(p, 1));
    return { yaw: -.08, roll: .05 * sn(p), pitch: -.04, sq: .02 * (h - .5), hop: c.st ? .35 * h : 0, ...rest(c.st),
      fL: [-1.7, -6.9, 2.1 + .7 * sn(p)], fR: [1.7, -6.9, 2.1 - .7 * sn(p)], sL: .3 * sn(p), sR: -.3 * sn(p), fy: 15 * h };
  } },
  sad: { period: 5, make: (p, c) => ({ yaw: -.1, roll: -.05, pitch: .13 + .01 * sn(p), sq: -.012, ...rest(c.st),
    fL: [-1.7, -7.05, 1.9], fR: [1.7, -7.05, 1.9], fy: 60, open: blinkAt(p, .5) }) },
  peek: { period: 7, make(p) {                             // only the eyes and the fingers over the edge
    const r = pulse(p, .12, .4, .05), l = pulse(p, .55, .82, .05), look = r - l;
    return { yaw: look * .12, roll: .02 * sn(p), drop: -5.15 + .1 * sn(p, 2), grip: 1, dL: 0, dR: 0, fx: look * 190, open: blinkAt(p, .5) };
  } },
  air: { period: .7, make: p => ({                         // held by the pointer, or falling
    yaw: .1 * sn(p), roll: .07 * sn(p), pitch: -.06, sq: .02,
    hL: [-3.9, 3.1 + .5 * sn(p), .7], hR: [3.9, 3.1 - .5 * sn(p), .7], rL: [0, .3, .2], rR: [0, -.3, -.2], dL: 0, dR: 0,
    fL: [-1.9, -7.4, .9 + .9 * sn(p)], fR: [1.9, -7.4, .9 - .9 * sn(p)], sL: .4 * sn(p), sR: -.4 * sn(p), fw: 270, fh: 470 }) },
};
const FACE = { sleep: "sleep", done: "happy", happy: "happy", sad: "sad", air: "round" };
export const MOODS = Object.keys(POSES);

const KEYS = Object.keys(BASE);
function mix(a, b, k) {
  const o = {};
  for (const n of KEYS) o[n] = Array.isArray(b[n]) ? b[n].map((v, i) => a[n][i] + (v - a[n][i]) * k) : a[n] + (b[n] - a[n]) * k;
  return o;
}

export function createRobot(canvas, { scale = 1, dpr = window.devicePixelRatio || 1 } = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(dpr, 2));
  renderer.setSize(BOX.w * scale, BOX.h * scale, false);
  renderer.setClearColor(0, 0);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  const pm = new THREE.PMREMGenerator(renderer);
  scene.environment = pm.fromScene(new RoomEnvironment(), .04).texture;
  scene.environmentIntensity = .8;
  pm.dispose();
  const camera = new THREE.PerspectiveCamera(11.8, BOX.w / BOX.h, 1, 300);
  camera.position.set(0, 12, 97);
  camera.lookAt(0, .15, 0);
  camera.updateMatrixWorld();
  const sun = new THREE.DirectionalLight(0xffffff, 2.1);
  sun.position.set(-7, 16, 20);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -10, right: 10, top: 12, bottom: -12, near: 1, far: 60 });
  Object.assign(sun.shadow, { bias: -.0006, normalBias: .03, radius: 4 });
  scene.add(sun, new THREE.HemisphereLight(0xffffff, 0x9a958c, .5));

  // What he sits on takes the shadow of his legs; behind the edge nothing of him is drawn (peek).
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(30, 16), new THREE.ShadowMaterial({ opacity: .34 }));
  wall.position.set(0, SEAT - 8, .9);
  wall.receiveShadow = true;
  const floor = new THREE.Mesh(new THREE.CircleGeometry(1, 40), new THREE.MeshBasicMaterial({ map: blob(), transparent: true, depthWrite: false }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, FLOOR, .7);
  floor.scale.set(4.4, 4.6, 1);
  const occluder = new THREE.Mesh(new THREE.PlaneGeometry(30, 20), new THREE.MeshBasicMaterial({ colorWrite: false }));
  occluder.position.set(0, SEAT - 10, .88);
  occluder.renderOrder = -5;
  scene.add(wall, floor, occluder);

  const rig = new THREE.Group();                     // turns around the seat
  rig.rotation.order = "YXZ";
  scene.add(rig);
  const up = new THREE.Group();                      // the body's own space, the origin in its middle
  up.position.y = -SEAT;
  rig.add(up);
  const holder = new THREE.Group();
  holder.rotation.x = Math.PI / 2;
  up.add(holder);
  const dev = new THREE.Group();
  dev.position.y = -.6;
  holder.add(dev);

  const recorder = buildRecorder(dev);
  const { btn, ledMat, screen, TOP } = recorder;
  const limbs = buildLimbs(up);
  const { hand, shoe, hose, paper, paintPaper, pencil } = limbs;
  const face = createFace(screen);

  let mood = "idle", time = 0, blend = 1, from = null, shown = null, faceKind = "", waveOn = false, swap = 0;
  let quiet = false, dirty = true;
  const look = { x: 0, y: 0, tx: 0, ty: 0 };
  const lv = { value: 0, target: 0 };
  const ctx = { st: false, level: .4, progress: 0, ledBlink: 1 };
  let kick = 0, lean = 0, leanTo = 0, ledTime = 0;

  function limb(mesh, a, b, l, pole, r) {            // two bones, then a hose through the joint
    const d = b.clone().sub(a);
    let L = d.length();
    const max = l * 2 * .995;
    if (L > max) { b = a.clone().add(d.multiplyScalar(max / L)); L = max; d.copy(b).sub(a); }
    const n = d.clone().normalize();
    const pp = pole.clone().sub(n.clone().multiplyScalar(pole.dot(n))).normalize();
    const j = a.clone().add(b).multiplyScalar(.5).add(pp.multiplyScalar(Math.sqrt(Math.max(0, l * l - L * L / 4))));
    const m1 = a.clone().lerp(j, .6), m2 = b.clone().lerp(j, .6);
    const c = new THREE.CatmullRomCurve3([a, m1, j.clone().lerp(m1.clone().add(m2).multiplyScalar(.5), .35), m2, b], false, "centripetal");
    mesh.geometry.dispose();
    mesh.geometry = new THREE.TubeGeometry(c, 28, r, 12);
    return { b, dir: b.clone().sub(m2).normalize() };
  }

  function apply(o) {
    rig.rotation.set(o.pitch - look.y * .05, o.yaw + look.x * .16, o.roll + lean);
    rig.position.set(0, SEAT + o.drop + o.hop, o.grip * -.6);
    const s = 1 + o.sq + kick;
    rig.scale.set(1 / Math.sqrt(s), s, 1 / Math.sqrt(s));
    const hidden = o.grip > .5;
    occluder.visible = o.drop < -.05;
    wall.visible = o.stand < .5 && !occluder.visible && mood !== "air";
    floor.visible = o.stand > .01 && !occluder.visible;
    floor.material.opacity = .5 * o.stand * (1 - clamp(o.hop, 0, .6));
    paper.visible = o.paperOn > .02;
    paper.position.set(...o.paper.slice(0, 3));
    paper.rotation.set(...o.paper.slice(3));
    paper.scale.setScalar(Math.max(.01, o.paperOn));
    if (paper.visible) paintPaper(o.ink);
    pencil.visible = o.pencilOn > .02;
    pencil.position.set(...o.pencil.slice(0, 3));
    pencil.rotation.set(...o.pencil.slice(3));
    pencil.scale.setScalar(Math.max(.01, o.pencilOn));
    ledMat.emissiveIntensity = o.led * 2.2;
    btn.position.y = TOP - .02 - .16 * o.btn;
    rig.updateMatrixWorld(true);
    for (const k of "LR") {
      const side = k === "L" ? -1 : 1;
      const target = V(...o["h" + k]);
      if (o.grip > .001) target.lerp(up.worldToLocal(V(side * 2.75, SEAT - .55, 1.35)), o.grip);
      hose["a" + k].visible = hose["l" + k].visible = shoe[k].visible = !hidden;
      let at = target, dir = V(0, 1, 0);
      if (!hidden) {
        const a = limb(hose["a" + k], V(side * 3.08, .7, 0), target, 2.95, V(side, -.55, -.25), .25);
        at = a.b; dir = a.dir;
        const foot = V(...o["f" + k]);
        if (o.stand > .001) foot.lerp(up.worldToLocal(V(side * 1.65, FLOOR + .95, .35)), o.stand);
        const f = limb(hose["l" + k], V(side * 1.6, -4.35, .25), foot, 1.95, V(0, 1 - o.stand, 1.1), .29);
        shoe[k].position.copy(f.b).add(V(0, -.3, 0));
        shoe[k].rotation.set((.12 + o["s" + k]) * (1 - o.stand) - rig.rotation.x * o.stand, side * .16, -rig.rotation.z * o.stand);
      }
      const h = hand[k], r = o["r" + k];
      const d = dir.lerp(V(0, -1, .25).normalize(), o["d" + k]).normalize();
      h.position.copy(at);
      h.quaternion.setFromUnitVectors(V(0, 1, 0), o.grip > .5 ? V(0, 1, -.35).normalize() : d);
      h.rotateY(r[1] * (1 - o.grip)); h.rotateX(r[0] * (1 - o.grip)); h.rotateZ(r[2] * (1 - o.grip));
    }
  }

  function target() {
    const pose = POSES[mood];
    const o = { ...BASE, ...pose.make((time / pose.period) % 1, ctx) };
    o.stand = ctx.st && mood !== "peek" && mood !== "air" ? 1 : 0;
    return o;
  }

  const robot = {
    canvas, get mood() { return mood; },
    setMood(next, { stand = ctx.st, instant = false } = {}) {
      if (!POSES[next]) next = "idle";
      if (next === mood && stand === ctx.st) return;
      from = shown; blend = instant || !from ? 1 : 0;
      if (next !== mood) { time = 0; swap = instant ? 0 : 1; }
      mood = next; ctx.st = stand; dirty = true;
    },
    setLevel(v) { lv.target = clamp(v); },
    setProgress(v) { ctx.progress = clamp(v); },
    setLook(x, y) { look.tx = clamp(x, -1, 1); look.ty = clamp(y, -1, 1); },
    setLean(v) { leanTo = clamp(v, -.22, .22); },
    kick(v = -.09) { kick = v; dirty = true; },       // a squash: landed, or was poked
    // One step of dt seconds; false when nothing moved, so nothing was drawn (he sits still most of the time).
    step(dt, { calm = false } = {}) {
      const pose = POSES[mood];
      const before = time;
      time += calm && blend >= 1 ? 0 : dt;
      ledTime += dt;
      ctx.ledBlink = calm ? 1 : .55 + .45 * (Math.sin(ledTime * TAU) > 0 ? 1 : 0);
      if (blend < 1) blend = calm ? 1 : Math.min(1, blend + dt / .42);
      if (swap > 0) swap = Math.max(0, swap - dt / .24);
      lv.value += (lv.target - lv.value) * Math.min(1, dt * (lv.target > lv.value ? 22 : 7));
      ctx.level = .3 + .7 * lv.value;
      const lx = look.x, ly = look.y;
      look.x += (look.tx - look.x) * Math.min(1, dt * 8);
      look.y += (look.ty - look.y) * Math.min(1, dt * 8);
      const l0 = lean, k0 = kick;
      lean += (leanTo - lean) * Math.min(1, dt * 9);
      kick *= Math.exp(-dt * 9);
      if (Math.abs(kick) < .002) kick = 0;
      const p = (time / pose.period) % 1, was = (before / pose.period) % 1;
      const still = mood === "idle" && blend >= 1 && !swap && p > .49 && was > .49 && Math.abs(p - .8) > .03;
      const moving = Math.abs(look.x - lx) + Math.abs(look.y - ly) > .0008 || Math.abs(lean - l0) > .0004 || k0 !== kick;
      if (!dirty && (still || (calm && mood !== "rec")) && !moving) { quiet = true; return false; }
      quiet = false; dirty = false;
      const goal = target();
      shown = blend < 1 && from ? mix(from, goal, smooth(0, 1, blend)) : goal;
      if (swap <= .5) { faceKind = FACE[mood] || ""; waveOn = mood === "rec"; }
      const lid = swap > 0 ? Math.max(.08, Math.abs(swap - .5) * 2) : 1;          // the face changes behind a blink
      apply(shown);
      face({ ...shown, open: shown.open * lid, kind: swap > 0 && lid < .5 ? "" : faceKind, wave: waveOn ? shown.wave : 0,
             fx: shown.fx + look.x * 150, fy: shown.fy + look.y * 70 }, time, lv.value);
      renderer.render(scene, camera);
      return true;
    },
    get still() { return quiet; },
    // Where things are in the picture, in its own px at scale 1: the body, and the red button.
    spots() {
      const at = (x, y, z) => { const v = dev.localToWorld(V(x, y, z)).project(camera); return [(v.x + 1) / 2 * BOX.w, (1 - v.y) / 2 * BOX.h]; };
      const c = [[-3.1, 1.2, -4.7], [3.1, 1.2, -4.7], [-3.1, 1.2, 4.7], [3.1, 1.2, 4.7]].map(q => at(...q));
      const xs = c.map(q => q[0]), ys = c.map(q => q[1]), b = at(0, 1.4, 2.05);
      return { body: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)], button: b };
    },
    resize(next, ratio = window.devicePixelRatio || 1) {
      scale = next;
      renderer.setPixelRatio(Math.min(ratio, 2));
      renderer.setSize(BOX.w * scale, BOX.h * scale, false);
      dirty = true;
    },
    relabel() { recorder.paint.forEach(f => f()); dirty = true; },                // once the fonts are in
  };
  return robot;
}

function blob() {                                    // a soft round shadow under the feet
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d"), r = g.createRadialGradient(64, 64, 4, 64, 64, 64);
  r.addColorStop(0, "rgba(0,0,0,.75)"); r.addColorStop(.55, "rgba(0,0,0,.32)"); r.addColorStop(1, "rgba(0,0,0,0)");
  g.fillStyle = r;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

/* ── the recorder: the model of getdictum.app ─────────────────────────── */
const SW = 1024, SH = 512;                           // the display's canvas (half the site's: he is small here)

function buildRecorder(dev) {
  const W = 6.2, H = 1.2, D = 9.4, TOP = H;
  const alu = new THREE.MeshPhysicalMaterial({ color: 0xdedcd7, metalness: .55, roughness: .4, clearcoat: .2, clearcoatRoughness: .45 });
  const body = new THREE.Mesh(new RoundedBoxGeometry(W, H, D, 8, .55), alu);
  body.position.y = H / 2;
  body.castShadow = body.receiveShadow = true;
  dev.add(body);
  const side = new THREE.Mesh(new RoundedBoxGeometry(.3, .42, 1.2, 3, .1), new THREE.MeshPhysicalMaterial({ color: 0xc9c7c1, metalness: .6, roughness: .35 }));
  side.position.set(W / 2 + .06, .62, -.9);
  side.castShadow = true;
  const side2 = side.clone();
  side2.scale.z = .55;
  side2.position.z = .6;
  dev.add(side, side2);

  const SCR = { w: 4.6, h: 2.3, z: -2.55 };
  const bezel = new THREE.Mesh(new RoundedBoxGeometry(SCR.w + .42, .1, SCR.h + .42, 4, .05),
    new THREE.MeshPhysicalMaterial({ color: 0x0c0c0d, roughness: .25, clearcoat: 1, clearcoatRoughness: .08 }));
  bezel.position.set(0, TOP - .01, SCR.z);
  const canvas = document.createElement("canvas");
  canvas.width = SW; canvas.height = SH;
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  const display = new THREE.Mesh(new THREE.PlaneGeometry(SCR.w, SCR.h), new THREE.MeshBasicMaterial({ map: texture, toneMapped: false }));
  display.rotation.x = -Math.PI / 2;
  display.position.set(0, TOP + .042, SCR.z);
  const glass = new THREE.Mesh(new THREE.PlaneGeometry(SCR.w + .3, SCR.h + .3),
    new THREE.MeshPhysicalMaterial({ color: 0, transparent: true, opacity: .08, roughness: .04, clearcoat: 1 }));
  glass.rotation.x = -Math.PI / 2;
  glass.position.set(0, TOP + .05, SCR.z);
  dev.add(bezel, display, glass);

  const cols = 17, rows = 4, step = .27;             // the speaker grille
  const holes = new THREE.InstancedMesh(new THREE.CylinderGeometry(.065, .065, .04, 12), new THREE.MeshStandardMaterial({ color: 0x29282a, roughness: .85 }), cols * rows);
  const m = new THREE.Matrix4();
  for (let r = 0, i = 0; r < rows; r++) for (let c = 0; c < cols; c++) { m.makeTranslation((c - (cols - 1) / 2) * step, TOP + .002, -.78 + r * step); holes.setMatrixAt(i++, m); }
  dev.add(holes);

  const well = new THREE.Mesh(new THREE.CylinderGeometry(1.24, 1.24, .06, 72), new THREE.MeshStandardMaterial({ color: 0x1f1f21, roughness: .55 }));
  well.position.set(0, TOP, 2.05);
  const profile = [[0, 0], [1.02, 0], [1.02, .31], [1.005, .37], [.96, .405], [.88, .42], [0, .42]].map(([x, y]) => new THREE.Vector2(x, y));
  const btn = new THREE.Mesh(new THREE.LatheGeometry(profile, 72),
    new THREE.MeshPhysicalMaterial({ color: 0xb8180e, roughness: .42, clearcoat: .55, clearcoatRoughness: .25, envMapIntensity: .55 }));
  btn.position.set(0, TOP - .02, 2.05);
  btn.castShadow = btn.receiveShadow = true;
  const ledMat = new THREE.MeshStandardMaterial({ color: 0x5a0f0a, emissive: 0xff1a08, emissiveIntensity: 0, roughness: .3 });
  const led = new THREE.Mesh(new THREE.SphereGeometry(.1, 20, 12), ledMat);
  led.position.set(-2.45, TOP + .01, .62);
  dev.add(well, btn, led);

  const ink = "rgba(52,50,47,.78)";
  function label(draw, w, h, x, z) {
    const c = document.createElement("canvas");
    c.width = 512; c.height = Math.round(512 * h / w);
    const g = c.getContext("2d"), t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 8;
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false }));
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.set(x, TOP + .004, z);
    dev.add(mesh);
    const paint = () => { g.clearRect(0, 0, c.width, c.height); g.fillStyle = ink; g.textBaseline = "middle"; draw(g, c.width, c.height); t.needsUpdate = true; };
    paint();
    return paint;
  }
  const paint = [
    label((g, w, h) => {
      g.font = '600 26px "Inter", system-ui'; g.textAlign = "left"; g.fillText("dictum", 4, h / 2);
      g.font = '500 15px "Inter", system-ui'; g.textAlign = "right"; g.fillText("DT-1   MEETING RECORDER", w - 4, h / 2);
    }, 4.9, .34, 0, 3.95),
    label((g, w, h) => { g.font = '600 120px "Inter", system-ui'; g.fillText("REC", 0, h / 2); }, .7, .2, -1.92, .62),
    label((g, w, h) => { g.font = '500 56px "Inter", system-ui'; g.textAlign = "right"; g.fillText("SYS + MIC", w, h / 2); }, 1.6, .2, 1.75, .62),
  ];
  return { btn, ledMat, TOP, paint, screen: { canvas, texture } };
}

/* ── arms, legs, the sheet and the pencil ─────────────────────────────── */
function buildLimbs(up) {
  const hoseM = new THREE.MeshPhysicalMaterial({ color: 0x262527, roughness: .5, clearcoat: .4, clearcoatRoughness: .4 });
  const gloveM = new THREE.MeshPhysicalMaterial({ color: 0xf3f0e9, roughness: .62 });
  const shoeM = new THREE.MeshPhysicalMaterial({ color: 0x2a292b, roughness: .35, clearcoat: .7, clearcoatRoughness: .25 });
  const soleM = new THREE.MeshPhysicalMaterial({ color: 0xe9e5dc, roughness: .6 });
  const solid = m => { m.castShadow = m.receiveShadow = true; return m; };
  const ball = (r, sx, sy, sz, m) => { const o = solid(new THREE.Mesh(new THREE.SphereGeometry(r, 28, 20), m)); o.scale.set(sx, sy, sz); return o; };
  const finger = (r, l) => solid(new THREE.Mesh(new THREE.CapsuleGeometry(r, l, 8, 16), gloveM));

  function makeHand(side) {                          // fingers along +y, the thumb towards the body
    const g = new THREE.Group();
    const palm = ball(.62, 1, .95, .62, gloveM);
    palm.position.y = .55;
    g.add(palm);
    for (let i = 0; i < 3; i++) {
      const f = finger(.2, .42);
      f.position.set((i - 1) * .37, 1.16 - Math.abs(i - 1) * .08, -.05);
      f.rotation.set(-.18, 0, -(i - 1) * .16);
      g.add(f);
    }
    const thumb = finger(.19, .36);
    thumb.position.set(-side * .62, .62, -.05);
    thumb.rotation.z = side * .85;
    const cuff = solid(new THREE.Mesh(new THREE.TorusGeometry(.34, .14, 12, 28), gloveM));
    cuff.rotation.x = Math.PI / 2;
    cuff.position.y = -.02;
    g.add(thumb, cuff);
    return g;
  }
  function makeShoe() {
    const g = new THREE.Group();
    const toe = ball(.62, .92, .72, 1.35, shoeM);
    toe.position.set(0, -.12, .42);
    const heel = ball(.5, .95, .95, .95, shoeM);
    heel.position.set(0, .05, -.08);
    const sole = solid(new THREE.Mesh(new RoundedBoxGeometry(1.14, .24, 1.95, 4, .11), soleM));
    sole.position.set(0, -.5, .38);
    g.add(toe, heel, sole);
    return g;
  }
  const hand = { L: makeHand(-1), R: makeHand(1) }, shoe = { L: makeShoe(), R: makeShoe() }, hose = {};
  up.add(hand.L, hand.R, shoe.L, shoe.R);
  for (const k of ["aL", "aR", "lL", "lR"]) { hose[k] = solid(new THREE.Mesh(new THREE.BufferGeometry(), hoseM)); hose[k].frustumCulled = false; up.add(hose[k]); }
  for (const s of [-1, 1]) { const j = ball(.4, 1, 1, 1, hoseM); j.position.set(s * 3.08, .7, 0); up.add(j); }

  const pc = document.createElement("canvas");
  pc.width = 360; pc.height = 460;
  const pg = pc.getContext("2d"), pt = new THREE.CanvasTexture(pc);
  pt.colorSpace = THREE.SRGBColorSpace;
  pt.anisotropy = 8;
  const paper = solid(new THREE.Mesh(new THREE.PlaneGeometry(3.1, 3.96, 12, 12), new THREE.MeshStandardMaterial({ map: pt, side: THREE.DoubleSide, roughness: .9 })));
  const q = paper.geometry.attributes.position;
  for (let i = 0; i < q.count; i++) q.setZ(i, -.05 * q.getX(i) ** 2);
  paper.geometry.computeVertexNormals();
  up.add(paper);
  let painted = -1;
  function paintPaper(k) {                           // a title, a paragraph, three boxes to tick
    k = Math.round(k * 160) / 160;
    if (k === painted) return;
    painted = k;
    pg.fillStyle = "#fbf9f4";
    pg.fillRect(0, 0, 360, 460);
    pg.fillStyle = "#1b1b1c";
    const lines = [[36, 52, 190, 26], [36, 118, 288, 14], [36, 150, 262, 14], [36, 182, 280, 14], [36, 214, 170, 14], [74, 276, 230, 14], [74, 322, 250, 14], [74, 368, 200, 14]];
    lines.forEach(([x, y, w, h], i) => {
      const f = clamp(k * lines.length - i);
      pg.fillRect(x, y, w * f, h);
      if (i > 4 && f > 0) { pg.strokeStyle = "#1b1b1c"; pg.lineWidth = 5; pg.strokeRect(38, y - 5, 22, 22); }
    });
    pt.needsUpdate = true;
  }
  const pencil = new THREE.Group();
  const wood = solid(new THREE.Mesh(new THREE.CylinderGeometry(.13, .13, 2.1, 6), new THREE.MeshStandardMaterial({ color: 0xe2a31e, roughness: .5 })));
  wood.position.y = 1.35;
  const tip = solid(new THREE.Mesh(new THREE.ConeGeometry(.13, .36, 6), new THREE.MeshStandardMaterial({ color: 0xe9cfa4 })));
  tip.rotation.x = Math.PI;
  tip.position.y = .14;
  pencil.add(wood, tip);
  up.add(pencil);
  return { hand, shoe, hose, paper, paintPaper, pencil };
}

/* ── the face on the display: blocks on an 8-px grid (coordinates are the site's 2048 × 1024) ── */
function createFace({ canvas, texture }) {
  const g = canvas.getContext("2d");
  const FG = "#f2eee3", RED = "#ff4a3a", K = 2048;
  const dots = document.createElement("canvas");
  dots.width = SW; dots.height = SH;
  const d = dots.getContext("2d");
  d.fillStyle = "rgba(255,255,255,.03)";
  for (let y = 2; y < SH; y += 4) for (let x = 2; x < SW; x += 4) d.fillRect(x, y, 2, 2);
  const q = v => Math.round(v / 16) * 16;
  const block = (x, y, w, h) => { g.beginPath(); g.roundRect(q(x), q(y), Math.max(16, q(w)), Math.max(16, q(h)), 14); g.fill(); };
  const Z = [[0, 0], [1, 0], [2, 0], [3, 0], [2, 1], [1, 2], [0, 3], [1, 3], [2, 3], [3, 3]];
  const zed = (x, y, s) => Z.forEach(([i, j]) => g.fillRect(x + i * s, y + j * s, s * .86, s * .86));
  return function draw(f, t, level) {
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.fillStyle = "#09090a";
    g.fillRect(0, 0, SW, SH);
    g.drawImage(dots, 0, 0);
    g.scale(SW / K, SW / K);
    const cx = K / 2 + f.fx, cy = f.cy + f.fy;
    g.fillStyle = FG;
    for (const s of [-1, 1]) {
      const x = cx + s * f.gap, h = f.fh * f.open;
      if (f.kind === "happy") for (let i = 0; i < 5; i++) block(x - 200 + i * 80, cy - 90 + [2, 1, 0, 1, 2][i] * 72, 84, 110);
      else if (f.kind === "sleep") block(x - 170, cy + 40, 340, 64);
      else if (f.kind === "sad") for (let i = 0; i < 4; i++) block(x - 160 + i * 80, cy - 60 + (s < 0 ? 3 - i : i) * 48, 84, 150 * f.open + 40);
      else if (f.kind === "round") { block(x - f.fw / 2, cy - h * .36, f.fw, h * .72); block(x - f.fw * .36, cy - h / 2, f.fw * .72, h); }
      else block(x - f.fw / 2, cy - Math.max(h, 56) / 2, f.fw, Math.max(h, 56));
    }
    if (f.kind === "round") block(K / 2 - 60, 860, 120, 100);
    if (f.wave > .01) {                              // what is being said, from the real levels
      g.fillStyle = RED;
      const n = 15;
      for (let i = 0; i < n; i++) {
        const env = Math.sin(Math.PI * (i + .7) / (n + .4));
        const wob = .5 + .28 * Math.sin(t * 9 + i * 1.45) + .22 * Math.sin(t * 15.7 + i * 2.6);
        const h = Math.min(330, Math.max(28, env * (.08 + level * 1.3 * wob) * 440 * f.wave));
        block(K / 2 - n * 48 + i * 96 + 16, 770 - h / 2, 60, h);
      }
    }
    if (f.kind === "sleep") {
      g.fillStyle = FG;
      const k = (t / 4) % 1;
      if (k > .25) zed(1560, 250, 34);
      if (k > .5) zed(1720, 90, 46);
    }
    texture.needsUpdate = true;
  };
}
