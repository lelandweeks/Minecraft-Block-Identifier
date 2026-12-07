// The presentation page (/talk). One three.js scene holds every slide side by side; the camera slides from one to the
// next. Text is HTML on a 16:9 stage over the canvas. All text and numbers come from /static/talk.json; bars and
// block grids are drawn from the numbers written there. Textures (/api/textures/<id>.png) and the saved 3D model
// (/api/talk/model/<build>) are read from the local folders at runtime; when one is missing the block is drawn in a
// plain color. Behind it all, the backdrop (/static/talk_backdrop.js) at the level each slide names in "backdrop".
// No model calls.
//
// Keys: right / left arrow (also PageDown / PageUp, Space) = next / previous step or slide, Home, End, F = full
// screen, H = hide the slide number, B = backdrop off / on. /talk#4 opens slide 4; /talk#4.2 opens it at step 2.
// /talk?fps shows the frame rate next to the slide number.
import * as THREE from "three";
import { cellBoxes, mergeBoxes, TINT } from "/static/model3d.js";
import { createBackdrop, palette } from "/static/talk_backdrop.js";

const FOV = 30, CAM_Z = 20;                       // at z = 0 the 16:9 stage is VW x VH scene units
const VH = 2 * CAM_Z * Math.tan(THREE.MathUtils.degToRad(FOV / 2)), VW = VH * 16 / 9;
const SPACING = 36, MOVE_S = 0.7, REVEAL_S = 0.45;
const PLAIN = 0xcfd2d6, LINE = 0x5a606b;
// the page background (talk.json "background") and the empty cells of bars and block rows, derived from it
let BG = 0x2b2150, CELL_OFF = palette(BG).empty;

const stage = document.getElementById("stage"), hud = document.getElementById("hud"), err = document.getElementById("err");
const canvas = document.getElementById("gl");
const showFps = new URLSearchParams(location.search).has("fps");

let renderer, scene, camera, backdrop, accent = new THREE.Color(0xf2a53a);
let slides = [], cur = 0, move = null, fps = 0;
let frozenT = null, showContent = true;   // set by the screenshot script (window.talk.freeze / view)
let bandsDirty = false;                   // a slide's content changed size (the 3D model loaded)
let relayout = false;                     // a slide's text moved (the screenshot beside the model loaded)

// ---------- small helpers ----------
const clamp01 = (v) => Math.min(1, Math.max(0, v));
const ease = (p) => 1 - Math.pow(1 - clamp01(p), 3);
const easeInOut = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
// "5 of 27" -> { to: 5, of: 27 }; "10 → 13 of 16" -> { from: 10, to: 13, of: 16 }; no numbers -> null
function parseCount(text) {
  const s = String(text || "");
  let m = s.match(/(\d+)\s*(?:→|->)\s*(\d+)\s+of\s+(\d+)/);
  if (m) return { from: +m[1], to: +m[2], of: +m[3] };
  m = s.match(/(\d+)\s+of\s+(\d+)/);
  return m ? { from: +m[1], to: +m[1], of: +m[2] } : null;
}

// ---------- block materials: a plain color at once, the texture when (and if) it arrives ----------
const FALLBACK = {
  pale_oak_trapdoor: 0xe3d9d3, birch_trapdoor: 0xd7c98d, iron_trapdoor: 0xcacaca, pale_oak_planks: 0xe3d9d3,
  polished_tuff: 0x636b68, polished_tuff_stairs: 0x636b68, tuff_bricks: 0x5f6764, stone_bricks: 0x7b7b7b,
  andesite: 0x8a8b8a, cobblestone: 0x808080, cherry_planks: 0xe2b3ac, spruce_planks: 0x73553a, red_sandstone: 0xb5622a,
  copper_block: 0xc06c50, iron_block: 0xd8d8d8, gold_block: 0xf0d23c, diamond_block: 0x62dcd6,
};
function fallbackColor(id) {
  if (FALLBACK[id] != null) return FALLBACK[id];
  let h = 0;
  for (const ch of String(id)) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return new THREE.Color().setHSL((h % 360) / 360, 0.18, 0.42 + ((h >> 9) % 20) / 100).getHex();
}
const loader = new THREE.TextureLoader(), matCache = new Map();
function blockMat(id, dim = 1) {
  const key = `${id}|${dim}`;
  if (matCache.has(key)) return matCache.get(key);
  const mat = new THREE.MeshLambertMaterial({ color: new THREE.Color(id ? fallbackColor(id) : 0x8a8a8a).multiplyScalar(dim) });
  matCache.set(key, mat);
  if (id) {
    loader.load(`/api/textures/${encodeURIComponent(id)}.png`, (t) => {
      t.magFilter = THREE.NearestFilter; t.colorSpace = THREE.SRGBColorSpace;
      mat.map = t; mat.alphaTest = 0.1; mat.side = THREE.DoubleSide;
      mat.color.set(TINT.test(id) ? 0x86c45a : 0xffffff).multiplyScalar(dim);
      mat.needsUpdate = true;
    }, undefined, () => {});   // missing texture: the plain color stays
  }
  return mat;
}
const geoCache = new Map();
function shapeGeo(kind) {   // unit block centered on the origin
  if (geoCache.has(kind)) return geoCache.get(kind);
  const boxes = {
    cube: [[-0.5, -0.5, -0.5, 0.5, 0.5, 0.5]],
    trapdoor: [[-0.5, -0.5, -0.094, 0.5, 0.5, 0.094]],          // standing, so the face shows as it turns
    panel: [[-0.5, -0.5, -0.06, 0.5, 0.5, 0.06]],
    stairs: [[-0.5, -0.5, -0.5, 0.5, 0, 0.5], [-0.5, 0, -0.5, 0.5, 0.5, 0]],
    slab: [[-0.5, -0.25, -0.5, 0.5, 0.25, 0.5]],
  }[kind];
  const g = mergeBoxes(boxes);
  geoCache.set(kind, g);
  return g;
}
const kindOf = (id) => (/_trapdoor$/.test(id) ? "trapdoor" : /_stairs$/.test(id) ? "stairs" : /_slab$/.test(id) ? "slab" : "cube");
function blockMesh(id, size, opts = {}) {
  const m = new THREE.Mesh(shapeGeo(opts.kind || kindOf(id)), opts.material || blockMat(id, opts.dim || 1));
  m.scale.setScalar(size);
  return m;
}
function outline(size, dash) {   // an accent wire box; dash = [dash, gap] or null
  const g = new THREE.EdgesGeometry(new THREE.BoxGeometry(size, size, size));
  const mat = dash ? new THREE.LineDashedMaterial({ color: accent, dashSize: dash[0], gapSize: dash[1] })
                   : new THREE.LineBasicMaterial({ color: accent });
  const l = new THREE.LineSegments(g, mat);
  if (dash) l.computeLineDistances();
  return l;
}

// ---------- a slide: its HTML, its group in the scene, things that appear on a step, labels that follow blocks ----------
class Slide {
  constructor(data, i) {
    this.data = data; this.i = i; this.step = 0;
    this.group = new THREE.Group();
    this.group.position.x = i * SPACING;
    this.group.visible = false;
    this.revs = [];       // { step, delay, clock, p, apply(eased, raw) }
    this.labels = [];     // { el, pos (in the group), rev, anchor }
    this.ticks = [];      // (t, dt) => void, called while the slide is on screen
    this.layouts = [];    // () => void, called after a resize
    this.textBoxes = [];  // [x0, y0, x1, y1] of each line of text, stage px (measured after a resize)
    this.el = el("section", `slide L-${data.layout || "left"} S-${(data.scene || {}).type || "none"}`);
    this.stepEls = [];
    if (data.heading) this.el.append(el("h1", "", data.heading));
    if (data.lines && data.lines.length) {
      const box = el("div", "lines");
      data.lines.forEach((ln, k) => {
        const p = el("p", "line" + (ln.bullet ? " bullet" : "") + (ln.accent ? " accent" : ""), ln.text);
        if (ln.source) p.append(el("span", "src", `(${ln.source})`));
        this.addStepEl(p, ln.step != null ? ln.step : k + 1);
        ln._el = p;
        box.append(p);
      });
      this.el.append(box);
    }
    if (data.caption) {
      const c = el("p", "caption", data.caption.text != null ? data.caption.text : data.caption);
      this.addStepEl(c, data.caption.step || 0);
      this.el.append(c);
    }
    if (data.scene && data.scene.caption) {   // one sentence per line
      const c = el("p", "figcap");
      for (const t of String(data.scene.caption).split(/(?<=\.)\s+/)) c.append(el("span", "", t));
      this.el.append(c);
    }
    if (data.credit) this.el.append(el("p", "credit", data.credit));
    if (data.footer) this.el.append(el("p", "footer", data.footer));
    stage.append(this.el);
    scene.add(this.group);
  }
  addStepEl(e, step) { e.dataset.step = step; this.stepEls.push([e, step]); }
  rev(step, delay, apply) {
    const r = { step: step || 0, delay: delay || 0, clock: 0, p: 0, e: 0, apply };
    this.revs.push(r);
    return r;
  }
  // An object that grows in on a step.
  appear(obj, step, delay) {
    const s0 = obj.scale.clone();
    obj.visible = false;
    return this.rev(step, delay, (e) => { obj.visible = e > 0.001; obj.scale.copy(s0).multiplyScalar(Math.max(e, 0.001)); });
  }
  // anchor: "top" (under pos), "bottom" (over pos), "center", "left" (starts at pos), "right" (ends at pos).
  // size: a square of that many scene units (at z = 0), for outlines drawn over a block.
  label(text, pos, opts = {}) {
    const e = el("div", "lbl " + (opts.cls || ""), text);
    this.el.append(e);
    this.labels.push({ el: e, pos, rev: opts.rev || null, anchor: opts.anchor || "top", size: opts.size || null });
    return e;
  }
  // An outline over a block in one of the app's three marker styles: "likely", "check" or "unsure" (with a "?" tag).
  marker(state, pos, size, rev) {
    const e = el("div", "mk " + state);
    if (state === "unsure") e.append(el("span", "num", "?"));
    this.el.append(e);
    this.labels.push({ el: e, pos, rev: rev || null, anchor: "center", size: [size, size] });
    return e;
  }
  get maxStep() {
    return Math.max(0, ...this.stepEls.map(([, s]) => s), ...this.revs.map((r) => r.step));
  }
  setStep(step, instant) {
    this.step = step;
    for (const [e, s] of this.stepEls) e.classList.toggle("on", step >= s);
    if (instant) for (const r of this.revs) r.clock = step >= r.step ? 99 : 0;
  }
  update(t, dt) {
    for (const r of this.revs) {
      if (this.step >= r.step) { r.clock += dt; r.p = clamp01((r.clock - r.delay) / REVEAL_S); }
      else { r.clock = 0; r.p = Math.max(0, r.p - dt / 0.2); }
      r.e = ease(r.p);
      if (r.apply) r.apply(r.e, r);
    }
    for (const f of this.ticks) f(t, dt);
  }
  placeLabels(rect) {
    const v = new THREE.Vector3(), unit = rect.height / VH;   // px per scene unit at z = 0
    const shift = { top: "-50%, 0", bottom: "-50%, -100%", center: "-50%, -50%", left: "0, -50%", right: "-100%, -50%" };
    for (const l of this.labels) {
      v.copy(l.pos); this.group.localToWorld(v); v.project(camera);
      const x = (v.x * 0.5 + 0.5) * innerWidth - rect.left, y = (-v.y * 0.5 + 0.5) * innerHeight - rect.top;
      if (l.size) { l.el.style.width = `${(l.size[0] * unit).toFixed(1)}px`; l.el.style.height = `${(l.size[1] * unit).toFixed(1)}px`; }
      l.el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(${shift[l.anchor] || shift.top})`;
      l.el.style.opacity = l.rev ? l.rev.e.toFixed(3) : "1";
    }
  }
  // After a resize: the size of each label and the boxes of the slide's lines of text (steps not shown yet sit
  // 10 px lower, so each box also reaches 10 px higher).
  measure(rect) {
    for (const l of this.labels) if (!l.size) { l.w = l.el.offsetWidth; l.h = l.el.offsetHeight; }
    const u = rect.height / 1080, r = document.createRange();
    this.textBoxes = [];
    for (const e of this.el.querySelectorAll("h1, .line, .caption, .figcap, .credit, .footer, .plabel")) {
      r.selectNodeContents(e);
      for (const q of r.getClientRects()) {
        if (q.width > 0 && q.height > 0) this.textBoxes.push([q.left - rect.left, q.top - rect.top - 10 * u, q.right - rect.left, q.bottom - rect.top]);
      }
    }
    for (const e of this.el.querySelectorAll(".pframe")) {   // the framed screenshot, when it is shown
      const q = e.getBoundingClientRect();
      if (q.width > 0 && q.height > 0) this.textBoxes.push([q.left - rect.left, q.top - rect.top, q.right - rect.left, q.bottom - rect.top]);
    }
  }
}

// ---------- what the backdrop stays under: boxes (stage px) around the text, labels and 3D objects of a slide ----------
const ANCHOR = { top: [-0.5, 0], bottom: [-0.5, -1], center: [-0.5, -0.5], left: [0, -0.5], right: [-1, -0.5] };
const _v = new THREE.Vector3(), _c = new THREE.Vector3(), _mi = new THREE.Matrix4(), _mw = new THREE.Matrix4();
function toStage(v, cam, rect) {   // world point -> stage px
  _v.copy(v).project(cam);
  return [(_v.x * 0.5 + 0.5) * innerWidth - rect.left, (-_v.y * 0.5 + 0.5) * innerHeight - rect.top, _v.x, _v.y];
}
function sphereBox(center, r, cam, rect) {   // a world sphere -> a stage px box that holds it (null when behind)
  _v.copy(center).applyMatrix4(cam.matrixWorldInverse);
  const depth = -_v.z;
  if (depth < 0.1) return null;
  const tanV = Math.tan(THREE.MathUtils.degToRad(cam.fov / 2)), tanH = tanV * cam.aspect;
  const [x, y, nx, ny] = toStage(center, cam, rect);
  const px = innerHeight / (2 * depth * tanV) * r * (1 + (nx * tanH) ** 2 + (ny * tanV) ** 2);   // wider off axis
  return [x - px, y - px, x + px, y + px];
}
const union = (a, b) => (!a ? b : !b ? a : [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);
// Every mesh and line under obj: one box each (an instanced mesh: one box around all its instances, shown or not
// yet). An object with userData.boundR is one sphere of that radius (the turning 3D model).
function objectBoxes(obj, cam, rect, out) {
  if (!obj.visible) return;
  if (obj.userData.boundR != null) {
    obj.getWorldPosition(_c);
    const b = sphereBox(_c, obj.userData.boundR * obj.matrixWorld.getMaxScaleOnAxis(), cam, rect);
    if (b) out.push(b);
    return;
  }
  if ((obj.isMesh || obj.isLine) && obj.geometry) {
    const g = obj.geometry;
    if (!g.boundingSphere) g.computeBoundingSphere();
    const bs = g.boundingSphere;
    let box = null;
    if (obj.isInstancedMesh) {
      for (let i = 0; i < obj.instanceMatrix.count; i++) {
        obj.getMatrixAt(i, _mi);
        _mw.multiplyMatrices(obj.matrixWorld, _mi);
        box = union(box, sphereBox(_c.copy(bs.center).applyMatrix4(_mw), bs.radius * _mw.getMaxScaleOnAxis(), cam, rect));
      }
    } else {
      box = sphereBox(_c.copy(bs.center).applyMatrix4(obj.matrixWorld), bs.radius * obj.matrixWorld.getMaxScaleOnAxis(), cam, rect);
    }
    if (box) out.push(box);
  }
  for (const ch of obj.children) objectBoxes(ch, cam, rect, out);
}
function contentBoxes(s, cam, rect, out) {
  out.push(...s.textBoxes);
  const unit = rect.height / VH;
  for (const l of s.labels) {
    const w = l.size ? l.size[0] * unit : l.w || 0, h = l.size ? l.size[1] * unit : l.h || 0;
    if (!(w > 0 && h > 0)) continue;
    _c.copy(l.pos); s.group.localToWorld(_c);
    const [x, y] = toStage(_c, cam, rect), [fx, fy] = ANCHOR[l.anchor] || ANCHOR.top;
    out.push([x + fx * w, y + fy * h, x + fx * w + w, y + fy * h + h]);
  }
  for (const ch of s.group.children) objectBoxes(ch, cam, rect, out);   // (the group itself is hidden off its slide)
  return out;
}
// Every slide's boxes with all of its steps shown, seen from where the camera rests on it: the backdrop's band
// starts under the lowest of them. After a resize and when a slide's content changes size.
let rest = null;
function computeBands() {
  const rect = stage.getBoundingClientRect();
  for (const s of slides) {
    const saved = s.revs.map((r) => [r.clock, r.p, r.e]);
    for (const r of s.revs) { r.clock = 99; r.p = 1; r.e = 1; if (r.apply) r.apply(1, r); }
    s.group.updateMatrixWorld(true);
    rest.copy(camera); rest.position.set(s.i * SPACING, 0, CAM_Z); rest.updateMatrixWorld();
    s.boxes = contentBoxes(s, rest, rect, []);
    s.revs.forEach((r, k) => { [r.clock, r.p, r.e] = saved[k]; if (r.apply) r.apply(r.e, r); });
  }
  const s = slides[cur];
  if (s) backdrop.setSlide(s.boxes, s.data.backdrop || "full", cur, false);
}

// ---------- scenes ----------
const SCENES = {};
const modelCache = new Map();
function loadModel(build) {
  if (!modelCache.has(build)) {
    modelCache.set(build, fetch(`/api/talk/model/${encodeURIComponent(build)}`)
      .then((r) => (r.ok ? r.json() : null)).catch(() => null));
  }
  return modelCache.get(build);
}
// The saved model as one group, centered on the origin and scaled to fit; null when the data is unusable.
function modelGroup(model, dim) {
  if (!model || !Array.isArray(model.voxels) || !model.voxels.length || !Array.isArray(model.parts)) return null;
  const occ = new Map();
  for (const v of model.voxels) occ.set(`${v[0]},${v[1]},${v[2]}`, v);
  const perPart = model.parts.map(() => []);
  for (const [x, y, z, pi, form, facing, half] of model.voxels) {
    if (!perPart[pi]) continue;
    const nb = (dx, dz) => { const o = occ.get(`${x + dx},${y},${z + dz}`); return !!o && (o[4] === "post" || o[4] === "cube"); };
    for (const b of cellBoxes(form, facing, half, nb, model.parts[pi].pane)) {
      perPart[pi].push([x + b[0], y + b[1], -(z + b[5]), x + b[3], y + b[4], -(z + b[2])]);
    }
  }
  const g = new THREE.Group();
  model.parts.forEach((p, i) => {
    if (!perPart[i].length) return;
    const id = (p.options && p.options[0] && p.options[0].block_id) || p.whole_build || null;
    g.add(new THREE.Mesh(mergeBoxes(perPart[i]), blockMat(id, dim)));
  });
  const box = new THREE.Box3().setFromObject(g), size = box.getSize(new THREE.Vector3()), c = box.getCenter(new THREE.Vector3());
  g.position.copy(c).multiplyScalar(-1);
  const out = new THREE.Group();
  out.add(g);
  out.scale.setScalar(MODEL_R / (0.5 * size.length() || 1));   // its bounding sphere fits over its caption at every angle
  return out;
}
// Where things sit, in scene units at z = 0: px (on the 1920 x 1080 stage) -> x, y.
const sx = (px) => -VW / 2 + px * VW / 1920, sy = (px) => VH / 2 - px * VH / 1080;
// y of the middle (or, with at = 1, the bottom) of a line of text on its slide.
function yOfLine(p, at = 0.5) {
  const box = p.parentElement, H = stage.clientHeight || 1;
  return (0.5 - (box.offsetTop + p.offsetTop + p.offsetHeight * at) / H) * VH;
}
// Center a slide's lines in the room between its heading and its caption (or the bottom of the slide).
function centerLines(s, top = 190) {
  const box = s.el.querySelector(".lines");
  if (!box) return;
  const u = (stage.clientHeight || 1) / 1080, cap = s.el.querySelector(".caption");
  const bottom = cap ? cap.offsetTop - 40 * u : 1010 * u;
  box.style.top = `${Math.max(top * u, (top * u + bottom - box.offsetHeight) / 2).toFixed(1)}px`;
}

// The 3D model on slides 1 and 10. Alone: centered at (1444, MODEL_Y) px, turning inside a sphere of MODEL_R units, over
// its caption (.figcap in talk.html, which starts just under that sphere). With "original" in the scene and the
// screenshot on this machine (/api/talk/original/<slide>): the screenshot in a thin light frame at original.frame
// ([x, y, size] px), the model beside it at original.model ([x, y] px, radius in scene units), a label under each
// and the note under the model's label; the caption is then hidden. "pause": seconds the model rests facing front
// on each turn (it starts there when the slide opens).
const MODEL_Y = 360, MODEL_R = 3.6, SPIN = 0.22;
SCENES.model = (s, sc) => {
  const dim = sc.dim ? 0.6 : 1;
  const tilt = new THREE.Group(), pivot = new THREE.Group();
  const place = (x, y, r) => {
    tilt.position.set(sx(x) * 21 / 20, sy(y) * 21 / 20, -1);
    pivot.scale.setScalar(r / MODEL_R);
  };
  place(1444, MODEL_Y, MODEL_R);
  tilt.rotation.x = 0.32;
  tilt.add(pivot);
  s.group.add(tilt);
  let shown = blockMesh(sc.fallback_block || "stone_bricks", 2.8, { dim });   // until (or unless) the saved model loads
  pivot.add(shown);
  pivot.userData.boundR = 2.8 * 0.87;   // the backdrop stays under the sphere it turns in (times the pivot's scale)
  if (sc.build) {
    loadModel(sc.build).then((m) => {
      let g = null;
      try { g = modelGroup(m, dim); } catch (e) { g = null; }
      if (g) { pivot.remove(shown); pivot.add(g); pivot.userData.boundR = MODEL_R; bandsDirty = true; }
    });
  }
  const o = sc.original;
  if (o && o.image && Array.isArray(o.frame) && Array.isArray(o.model)) {
    const [fx, fy, fs] = o.frame, [mx, my, mr] = o.model, below = fy + fs + 18;
    const at = (e, x, y) => {   // x is the center of a label (the left edge of the frame)
      e.style.left = `calc(${x} * var(--u))`; e.style.top = `calc(${y} * var(--u))`;
      return e;
    };
    const pair = el("div", "pair");
    const img = at(el("img", "pframe"), fx, fy);
    img.style.width = img.style.height = `calc(${fs} * var(--u))`;
    img.alt = o.label || "";
    pair.append(img, at(el("p", "plabel", o.label || ""), fx + fs / 2, below),
                at(el("p", "plabel", o.model_label || ""), mx, below));
    const note = o.note ? at(el("p", "plabel note", o.note), mx, below + 45) : null;   // under the model's label
    if (note) pair.append(note);
    pair.hidden = true;
    s.el.append(pair);
    img.onload = () => {
      pair.hidden = false;
      const cap = s.el.querySelector(".figcap");
      if (cap) cap.hidden = true;
      place(mx, my, mr);
      relayout = true;
    };
    img.onerror = () => {};   // not on this machine: the model alone, as before
    img.src = `/api/talk/original/${encodeURIComponent(s.data.id)}`;
  }
  const pause = sc.pause || 0, turn = 2 * Math.PI / SPIN;
  s.ticks.push((t) => {
    if (!pause) { pivot.rotation.y = t * SPIN; return; }
    const c = Math.max(0, t - (s.enteredAt || 0)) % (turn + pause);   // rest facing front, then one turn
    pivot.rotation.y = c < pause ? 0 : (c - pause) * SPIN;
  });
};

// Rows of look-alike blocks under the text. Trapdoors stand still, all at one angle, facing the camera.
SCENES.lookalikes = (s, sc) => {
  const rows = sc.rows || [], ys = sc.row_y || [0.5, -2.75];
  const rev = s.rev(sc.names_step || 1, 0, null);
  rows.forEach((row, ri) => {
    const y = ys[ri] != null ? ys[ri] : 0.5 - ri * 3.25;
    const flat = row.every((id) => kindOf(id) === "trapdoor");
    const size = flat ? 2.0 : 1.75, gap = flat ? 4.4 : 3.7;
    row.forEach((id, k) => {
      const x = (k - (row.length - 1) / 2) * gap;
      const hold = new THREE.Group(), m = blockMesh(id, size);
      hold.position.set(x, y, 0); hold.rotation.x = flat ? 0.12 : 0.3;
      hold.add(m); s.group.add(hold);
      if (flat) m.rotation.y = 0.35;
      else s.ticks.push((t) => { m.rotation.y = t * 0.5 + k * 0.9 + ri * 0.5; });
      s.label(id, new THREE.Vector3(x, y - size * (flat ? 0.62 : 0.86), 0), { cls: "mono", rev });
    });
  });
};

// One block, its three candidates sliding out with their names, and the three states below in the app's outlines.
SCENES.candidates = (s, sc) => {
  const cx = sc.x != null ? sc.x : 4.4, gap = 2.65, yMain = 2.35, yCand = -0.35, yState = -3.15;
  const main = new THREE.Vector3(cx, yMain, 0);
  const hold = new THREE.Group(), m = blockMesh(sc.block, 1.9);
  hold.position.copy(main); hold.rotation.x = 0.3; hold.add(m); s.group.add(hold);
  s.ticks.push((t) => { m.rotation.y = t * 0.4; });
  (sc.candidates || []).forEach((id, k) => {
    const to = new THREE.Vector3(cx + (k - 1) * gap, yCand, 0);
    const h = new THREE.Group(), c = blockMesh(id, 1.2);
    h.rotation.x = 0.3; h.add(c); h.visible = false; s.group.add(h);
    const r = s.rev(sc.candidates_step || 1, k * 0.12, (e) => {
      h.visible = e > 0.001;
      h.position.lerpVectors(main, to, e);
      h.scale.setScalar(Math.max(e, 0.001));
    });
    s.ticks.push((t) => { c.rotation.y = t * 0.4 + 0.5 + k * 0.4; });
    s.label(id, new THREE.Vector3(to.x, yCand - 1.05, 0), { cls: "mono", rev: r });
  });
  (sc.states || []).forEach((st, k) => {
    const x = cx + (k - 1) * gap, h = new THREE.Group(), c = blockMesh(sc.block, 1.0);
    h.position.set(x, yState, 0); h.rotation.x = 0.3; c.rotation.y = 0.6; h.add(c); s.group.add(h);
    const r = s.appear(h, sc.states_step || 1, k * 0.12);
    s.marker(st.state, new THREE.Vector3(x, yState, 0), 1.55, r);
    s.label(st.label, new THREE.Vector3(x, yState - 0.95, 0), { rev: r });
  });
};

SCENES.flow = (s, sc) => {
  const L = sc.labels || {}, step = sc.step || 1, mat = sc.material || "stone_bricks", block = sc.block || mat;
  const P = { box: [-7.95, 0], views: [-4.1, 0], shape: [-0.35, 2.25], material: [-0.35, -2.25], block: [3.55, 0], state: [7.75, 0] };
  const D = { box: 0, views: 0.4, shape: 0.8, material: 0.8, block: 1.2, state: 1.6 };
  const sway = (obj, ph) => s.ticks.push((t) => { obj.rotation.y = 0.55 + Math.sin(t * 0.6 + ph) * 0.35; });
  const node = (key, build, labelDrop) => {
    const g = new THREE.Group();
    g.position.set(P[key][0], P[key][1], 0);
    s.group.add(g);
    const r = s.appear(g, step, D[key]);
    build(g, r);
    if (L[key]) s.label(L[key], new THREE.Vector3(P[key][0], P[key][1] - labelDrop, 0), { rev: r });
  };
  const tilted = (g) => { const h = new THREE.Group(); h.rotation.x = 0.3; g.add(h); return h; };
  node("box", (g) => {
    const h = tilted(g), m = blockMesh(mat, 1.45);
    m.add(outline(1.18, null));
    h.add(m); sway(m, 0);
  }, 1.55);
  node("views", (g) => {
    const h = tilted(g);
    const near = blockMesh(mat, 1.35); near.position.x = -1.05; h.add(near); sway(near, 1);
    const wall = new THREE.Group(); wall.position.x = 1.05;
    for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) {
      const c = blockMesh(mat, 0.58, { dim: a || b ? 0.6 : 1 }); c.position.set(a * 0.62, b * 0.62, 0);
      if (!a && !b) c.add(outline(1.1, null));
      wall.add(c);
    }
    h.add(wall); sway(wall, 2);
  }, 1.55);
  node("shape", (g) => {
    const m = blockMesh(block, 1.6, { kind: "stairs", material: new THREE.MeshLambertMaterial({ color: PLAIN }) });
    tilted(g).add(m); sway(m, 3);
  }, 1.3);
  node("material", (g) => {
    const m = blockMesh(mat, 1.6, { kind: "panel" });
    tilted(g).add(m); sway(m, 4);
  }, 1.3);
  node("block", (g) => {
    const m = blockMesh(block, 2.0, { kind: kindOf(block) });
    tilted(g).add(m); sway(m, 5);
  }, 1.75);
  node("state", (g, r) => {   // three blocks in the app's three marker outlines, each named
    (sc.states || []).forEach((st, k) => {
      const oy = (1 - k) * 1.85, h = new THREE.Group(), c = blockMesh(mat, 0.72);
      h.position.y = oy; h.rotation.x = 0.3; c.rotation.y = 0.55; h.add(c); g.add(h);
      s.marker(st.state, new THREE.Vector3(P.state[0], P.state[1] + oy, 0), 1.12, r);
      s.label(st.label, new THREE.Vector3(P.state[0], P.state[1] + oy - 0.66, 0), { rev: r });
    });
  }, 3.15);
  const lineMat = new THREE.MeshBasicMaterial({ color: LINE });
  const link = (a, b, delay, ra, rb) => {   // an arrow from node a to node b
    const A = new THREE.Vector2(...P[a]), B = new THREE.Vector2(...P[b]), d = B.clone().sub(A);
    d.normalize();
    const from = A.clone().addScaledVector(d, ra), to = B.clone().addScaledVector(d, -rb), n = from.distanceTo(to);
    const g = new THREE.Group();
    g.position.set(from.x, from.y, 0); g.rotation.z = Math.atan2(d.y, d.x);
    const bar = new THREE.Mesh(new THREE.BoxGeometry(1, 0.05, 0.05), lineMat);
    bar.scale.x = n - 0.2; bar.position.x = (n - 0.2) / 2;
    const head = new THREE.Mesh(new THREE.ConeGeometry(0.13, 0.3, 12), lineMat);
    head.rotation.z = -Math.PI / 2; head.position.x = n - 0.15;
    g.add(bar, head); g.visible = false; s.group.add(g);
    s.rev(step, delay, (e) => { g.visible = e > 0.001; g.scale.x = Math.max(e, 0.001); });
  };
  link("box", "views", 0.25, 1.15, 2.15);
  link("views", "shape", 0.65, 2.1, 1.2);
  link("views", "material", 0.65, 2.1, 1.2);
  link("shape", "block", 1.05, 1.2, 1.55);
  link("material", "block", 1.05, 1.2, 1.55);
  link("block", "state", 1.45, 1.55, 0.8);
};

// Bars of stacked blocks: one block per box, every bar the same full height, so the filled share is the accuracy.
SCENES.bars = (s, sc) => {
  const groups = sc.groups || [], total = groups.reduce((n, g) => n + g.bars.length, 0);
  const y0 = -3.4, H = 5.7, w = 1.3, left = -7.9, right = 7.45;
  // x positions: bars 2.2 units apart inside a group, the groups spread over the width
  const span = right - left, gapIn = 2.2, free = span - groups.reduce((n, g) => n + (g.bars.length - 1) * gapIn, 0);
  const gapOut = groups.length > 1 ? free / (groups.length - 1) : 0;
  const offMat = new THREE.MeshLambertMaterial({ color: CELL_OFF, transparent: true, opacity: 0.75 });
  const dummy = new THREE.Object3D();
  let x = total ? left : 0;
  groups.forEach((g) => {
    const xs = [];
    g.bars.forEach((b, bi) => {
      const c = parseCount(b.value) || { to: 0, of: 1 }, n = Math.max(1, c.of), k = Math.min(n, c.to), pitch = H / n;
      const col = new THREE.Group();
      col.position.set(x, y0, 0); col.rotation.y = 0.5;
      const geo = new THREE.BoxGeometry(w, pitch * 0.8, w);
      const on = new THREE.InstancedMesh(geo, blockMat(b.block), Math.max(1, k));
      const off = new THREE.InstancedMesh(geo, offMat, Math.max(1, n - k));
      for (let j = 0; j < n; j++) {
        dummy.position.set(0, (j + 0.5) * pitch, 0); dummy.updateMatrix();
        if (j < k) on.setMatrixAt(j, dummy.matrix); else off.setMatrixAt(j - k, dummy.matrix);
      }
      on.count = 0; off.visible = n > k;
      col.add(on, off); s.group.add(col);
      const r = s.rev(g.step || 1, bi * 0.15, (e, raw) => {
        col.visible = e > 0.001;
        on.count = Math.round(k * clamp01((raw.clock - raw.delay) / 0.9));
      });
      col.visible = false;
      s.label(b.value, new THREE.Vector3(x, y0 + H + 0.25, 0), { cls: "num", rev: r, anchor: "bottom" })
        .style.color = b.accent ? "var(--accent)" : "";
      s.label(b.label, new THREE.Vector3(x, y0 - 0.3, 0), { rev: r, cls: b.label.length > 12 ? "wrap" : "" });
      xs.push(x);
      x += gapIn;
    });
    if (g.note) {
      const r = s.rev(g.step || 1, 0.3, null);
      s.label(g.note, new THREE.Vector3((xs[0] + xs[xs.length - 1]) / 2, y0 - 1.05, 0), { cls: "muted", rev: r });
    }
    x += gapOut - gapIn;
  });
};

// Under each line, one bar per count ("a of b": b blocks in one row, a of them lit). A line gives its bars in "bars"
// ([{ value, label, label_side }]); without it, the count in its text. Each bar stays on one line: the block size
// shrinks to fit; the bars of one line share a block size. Labels sit left of the bar (in a shared gutter) or right.
SCENES.counts = (s, sc) => {
  const cap = sc.max_pitch || 0.5, gapY = 0.16, below = 0.25, xL = sx(96), xR = sx(1824);
  const dummy = new THREE.Object3D(), offColor = new THREE.Color(CELL_OFF), rows = [];
  (s.data.lines || []).forEach((ln, k) => {
    const step = ln.step != null ? ln.step : k + 1;
    const specs = ln.bars || (ln.blocks === false ? [] : [{ value: ln.text }]), bars = [];
    specs.forEach((b, bi) => {
      const c = parseCount(b.value);
      if (!c) return;
      const n = Math.max(1, c.of), lit = Math.min(n, c.to);
      const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshLambertMaterial({ color: 0xffffff }), n);
      for (let j = 0; j < n; j++) mesh.setColorAt(j, j < lit ? accent : offColor);
      mesh.count = 0;
      mesh.frustumCulled = false;
      s.group.add(mesh);
      const r = s.rev(step, bi * 0.2, (e, raw) => { mesh.count = Math.round(n * clamp01((raw.clock - raw.delay) / 0.6)); });
      const side = b.label_side === "right" ? "right" : "left", pos = new THREE.Vector3();
      const lab = b.label ? s.label(b.label, pos, { rev: r, anchor: side === "right" ? "left" : "right", cls: side === "left" ? "muted" : "" }) : null;
      bars.push({ mesh, n, lab, side, pos });
    });
    if (bars.length) rows.push({ ln, bars });
  });
  s.layouts.push(() => {
    const H = stage.clientHeight || 1, unit = H / VH, u = H / 1080;
    const wOf = (e) => e.offsetWidth / unit;
    const gutter = Math.max(0, ...rows.flatMap((row) => row.bars.filter((b) => b.lab && b.side === "left").map((b) => wOf(b.lab) + 0.3)));
    const x0 = xL + gutter;
    for (const row of rows) {
      row.pitch = Math.min(cap, ...row.bars.map((b) => (xR - x0 - (b.lab && b.side === "right" ? wOf(b.lab) + 0.3 : 0)) / b.n));
      const h = row.bars.length * row.pitch + (row.bars.length - 1) * gapY + below;
      row.ln._el.style.marginBottom = `${(h * unit + 56 * u).toFixed(1)}px`;
    }
    // the lines from the top and the closing line (the caption) right under the last bars, so that the backdrop
    // has room at the bottom
    const box = s.el.querySelector(".lines"), capEl = s.el.querySelector(".caption");
    box.style.top = `${(190 * u).toFixed(1)}px`;
    if (capEl) { capEl.style.bottom = "auto"; capEl.style.top = `${(box.offsetTop + box.offsetHeight).toFixed(1)}px`; }
    for (const row of rows) {
      let y = yOfLine(row.ln._el, 1) - below - row.pitch / 2;
      for (const b of row.bars) {
        for (let j = 0; j < b.n; j++) {
          dummy.position.set(x0 + (j + 0.5) * row.pitch, y, 0);
          dummy.rotation.set(0.35, 0.5, 0);
          dummy.scale.setScalar(row.pitch * 0.72);
          dummy.updateMatrix();
          b.mesh.setMatrixAt(j, dummy.matrix);
        }
        b.mesh.instanceMatrix.needsUpdate = true;
        b.pos.set(b.side === "right" ? x0 + b.n * row.pitch + 0.3 : x0 - 0.3, y, 0);
        y -= row.pitch + gapY;
      }
    }
  });
};

// A small still scene beside each line that has an "emblem": "options" (three blocks side by side), "unsure" (a block
// in the app's unsure outline), "change" (a block that turns once and shows another texture), "off" (a block behind
// an off switch). Each appears with its line.
SCENES.emblems = (s, sc) => {
  const cx = sc.x != null ? sc.x : 4.4, size = sc.size || 1.25;
  const items = [];
  (s.data.lines || []).forEach((ln, k) => {
    const em = ln.emblem;
    if (!em) return;
    const step = ln.step != null ? ln.step : k + 1, kind = em.kind || em, ids = em.blocks || ["polished_tuff"];
    const g = new THREE.Group(), pos = new THREE.Vector3(cx, 0, 0);
    s.group.add(g);
    const r = s.appear(g, step, 0.1);
    const turn = (id) => (kindOf(id) === "trapdoor" ? 0.3 : 0.6);   // a trapdoor shows more of its face
    const cube = (id, x) => {
      const h = new THREE.Group(), m = blockMesh(id, size);
      h.position.x = x; h.rotation.x = 0.3; m.rotation.y = turn(id); h.add(m); g.add(h);
      return m;
    };
    if (kind === "options") ids.slice(0, 3).forEach((id, j) => cube(id, (j - 1) * size * 1.75));
    else if (kind === "unsure") { cube(ids[0], 0); s.marker("unsure", pos, size * 1.5, r); }
    else if (kind === "change") {
      const m = cube(ids[0], 0), a = blockMat(ids[0]), b = blockMat(ids[1] || ids[0]);
      s.rev(step, 1.1, (e, raw) => {   // one half turn, the new texture from the middle of the turn on
        const p = easeInOut(clamp01((raw.clock - raw.delay) / 0.6));
        m.rotation.y = turn(ids[0]) + Math.PI * p;
        m.material = p >= 0.5 ? b : a;
      });
    } else if (kind === "off") {
      cube(ids[0], 0);
      s.label("", pos, { cls: "sw", anchor: "center", size: [size * 1.3, size * 0.62], rev: r });
    }
    items.push({ g, pos, ln });
  });
  s.layouts.push(() => {
    centerLines(s, 220);   // room above the first scene
    for (const it of items) {
      const y = yOfLine(it.ln._el);
      it.g.position.set(cx, y, 0);
      it.pos.set(cx, y, 0);
    }
  });
};

// ---------- navigation ----------
function go(i, step, instant) {
  i = Math.min(slides.length - 1, Math.max(0, i));
  const s = slides[i];
  step = Math.min(s.maxStep, Math.max(0, step || 0));
  const moved = i !== cur || !s.group.visible;
  if (moved) {
    slides.forEach((o, k) => o.el.classList.toggle("cur", k === i));
    if (i !== cur) for (const r of s.revs) { r.clock = 0; r.p = 0; }
    s.group.visible = true;
    const to = i * SPACING;
    move = instant ? null : { x0: camera.position.x, x1: to, t: 0 };
    if (instant) { camera.position.set(to, 0, CAM_Z); slides.forEach((o, k) => { o.group.visible = k === i; }); }
    cur = i;
    backdrop.setSlide(s.boxes, s.data.backdrop || "full", i, instant);
  }
  // when the slide opened (frame() uses the same clock): the 3D model rests facing front from then
  if (moved || instant) s.enteredAt = frozenT != null ? frozenT : performance.now() / 1000;
  s.setStep(step, instant);
  history.replaceState(null, "", `#${i + 1}${step ? "." + step : ""}`);
  drawHud();
}
function next() {
  const s = slides[cur];
  if (s.step < s.maxStep) go(cur, s.step + 1);
  else if (cur < slides.length - 1) go(cur + 1, 0);
}
function prev() {
  const s = slides[cur];
  if (s.step > 0) go(cur, s.step - 1);
  else if (cur > 0) { go(cur - 1, slides[cur - 1].maxStep); slides[cur].setStep(slides[cur].maxStep, true); }
}
function drawHud() {
  hud.textContent = `${cur + 1} / ${slides.length}` + (showFps ? ` · ${fps.toFixed(0)} fps` : "");
}
addEventListener("keydown", (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey || !slides.length) return;
  const k = e.key;
  if (k === "ArrowRight" || k === "PageDown" || k === " ") next();
  else if (k === "ArrowLeft" || k === "PageUp") prev();
  else if (k === "Home") go(0, 0);
  else if (k === "End") { const n = slides.length - 1; go(n, slides[n].maxStep); slides[n].setStep(slides[n].maxStep, true); }
  else if (k === "f" || k === "F") {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen().catch(() => {});
  } else if (k === "h" || k === "H") hud.classList.toggle("off");
  else if (k === "b" || k === "B") backdrop.enabled = !backdrop.enabled;
  else return;
  e.preventDefault();
});

// ---------- layout and the frame loop ----------
function resize() {
  const W = innerWidth, H = innerHeight, w = Math.min(W, H * 16 / 9), h = w * 9 / 16;
  stage.style.width = w + "px"; stage.style.height = h + "px";
  document.documentElement.style.setProperty("--u", w / 1920 + "px");
  renderer.setSize(W, H, false);
  camera.aspect = W / H;
  // keep the 16:9 stage in view: fixed height when the window is wider, fixed width when it is taller
  camera.fov = camera.aspect >= 16 / 9 ? FOV
    : THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(FOV / 2)) * (16 / 9) / camera.aspect));
  camera.updateProjectionMatrix();
  backdrop.resize(W, H, w, h);
  for (const s of slides) for (const f of s.layouts) f();
  const rect = stage.getBoundingClientRect();
  for (const s of slides) s.measure(rect);
  computeBands();
}

let last = performance.now(), fpsN = 0, fpsT = 0;
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(0.1, (now - last) / 1000), t = frozenT != null ? frozenT : now / 1000;
  last = now;
  fpsN++; fpsT += dt;
  if (fpsT >= 0.5) { fps = fpsN / fpsT; fpsN = 0; fpsT = 0; if (showFps) drawHud(); }
  if (move) {
    move.t += dt / MOVE_S;
    const p = easeInOut(clamp01(move.t));
    camera.position.set(move.x0 + (move.x1 - move.x0) * p, 0, CAM_Z + 3 * Math.sin(Math.PI * p));
    if (move.t >= 1) { move = null; slides.forEach((o, k) => { o.group.visible = k === cur; }); }
  }
  camera.updateMatrixWorld();
  const rect = stage.getBoundingClientRect();
  for (const s of slides) {
    if (!s.group.visible) continue;
    s.update(t, dt);
    if (s === slides[cur]) s.placeLabels(rect);
  }
  if (relayout) { relayout = false; resize(); }   // also measures the text and recomputes the bands
  if (bandsDirty) { bandsDirty = false; computeBands(); }
  // the backdrop first (its scene clears the canvas to the page color)
  backdrop.update(t, dt, camera.position.x / SPACING);
  renderer.render(backdrop.scene, backdrop.camera);
  renderer.clearDepth();
  if (showContent) renderer.render(scene, camera);
}

async function start() {
  let deck;
  try {
    const r = await fetch("/static/talk.json", { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    deck = await r.json();
  } catch (e) {
    err.textContent = `Could not read /static/talk.json (${e.message}). Fix the file and reload.`;
    return;
  }
  if (/^#[0-9a-f]{6}$/i.test(deck.background || "")) {
    BG = parseInt(deck.background.slice(1), 16);
    CELL_OFF = palette(BG).empty;
    document.documentElement.style.setProperty("--bg", deck.background);
  }
  if (deck.accent) {
    document.documentElement.style.setProperty("--accent", deck.accent);
    accent = new THREE.Color(deck.accent);
  }
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(2, devicePixelRatio || 1));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.autoClear = false;   // the backdrop clears; the slides draw over it
  scene = new THREE.Scene();
  backdrop = createBackdrop(renderer, BG);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x565b66, 2.0));
  const sun = new THREE.DirectionalLight(0xffffff, 1.5);
  sun.position.set(0.5, 1, 0.9);
  scene.add(sun);
  camera = new THREE.PerspectiveCamera(FOV, 16 / 9, 0.1, 400);
  camera.position.set(0, 0, CAM_Z);
  rest = camera.clone();
  (deck.slides || []).forEach((d, i) => {
    const s = new Slide(d, i);
    const sc = d.scene || {};
    try { if (SCENES[sc.type]) SCENES[sc.type](s, sc); }
    catch (e) { console.error(`slide ${i + 1}: scene "${sc.type}" failed`, e); }   // the text still shows
    slides.push(s);
  });
  if (!slides.length) { err.textContent = "talk.json has no slides."; return; }
  resize();
  addEventListener("resize", resize);
  document.fonts.ready.then(resize);
  const m = location.hash.match(/^#(\d+)(?:\.(\d+))?$/);
  cur = -1;
  go(m ? +m[1] - 1 : 0, m && m[2] ? +m[2] : 0, true);
  requestAnimationFrame(frame);
  // for the screenshot script (tests/talk_shots.py)
  const frames = (n) => new Promise((res) => { const f = () => (n-- > 0 ? requestAnimationFrame(f) : res()); f(); });
  window.talk = { go: (i, step) => go(i, step == null ? slides[Math.min(slides.length - 1, i)].maxStep : step, true),
                  count: slides.length, steps: (i) => slides[i].maxStep, fps: () => fps, next, prev,
                  state: () => ({ slide: cur, step: slides[cur].step, moving: !!move }),
                  // the same frame on every call (null = the clock runs again)
                  freeze: (sec) => { frozenT = sec; },
                  // what is drawn: the backdrop, the slide's scene and text (text = false keeps its place, invisible)
                  view: ({ backdrop: b = true, content = true, text = true } = {}) => {
                    backdrop.enabled = b; backdrop.snap(); showContent = content;
                    stage.style.opacity = content ? "" : "0";   // (visibility would not hide the slide: it sets its own)
                    hud.style.opacity = content ? "" : "0";
                    document.body.classList.toggle("notext", !text);
                    return frames(3);
                  },
                  backdrop: () => backdrop.info() };
}
start();
