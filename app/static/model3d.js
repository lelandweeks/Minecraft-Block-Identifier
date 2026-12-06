// The 3D model view (three.js, vendored in /static/vendor/three, MIT). The page's classic script owns the project and
// the model; this module only draws it: textured blocks (flat textures from /api/textures/<id>.png, the local asset
// folder at runtime), orbit and zoom, a height cut (layers above it hidden), picking a part, and state outlines that
// differ by pattern as well as colour. Grid: x left to right seen from the front, y up, z from the front to the back;
// three.js z = -z so the front faces the starting camera.
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/three/OrbitControls.js";

const STATE_LINE = {   // colour and dash pattern per state (Show states on)
  likely: { color: 0x2f6fdf, dash: 0 },            // solid
  check: { color: 0xa86a00, dash: 0.25, gap: 0.18 }, // dashed
  unsure: { color: 0xe0592a, dash: 0.06, gap: 0.08 }, // dotted
  confirmed: { color: 0x17653a, dash: 0 },          // solid green
};
// Leaves and grass textures are grey in the game files (the game tints them by biome); tint them a plain green.
const TINT = /(^|_)(oak|jungle|acacia|dark_oak|mangrove|birch|spruce)_leaves$|^(grass_block|short_grass|tall_grass|fern|large_fern|vine)$/;

let renderer, scene, camera, controls, wrap, root, plane, onPick = null, opts = null, data = null;
let parts = [];            // per part: { mesh, lines, mat }
let showStates = true, selected = null, height = Infinity;
const texCache = new Map();
const loader = new THREE.TextureLoader();

function init(container) {
  wrap = container;
  renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  renderer.localClippingEnabled = true;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  container.prepend(renderer.domElement);
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xdfe7f0);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a80, 2.2));
  const sun = new THREE.DirectionalLight(0xffffff, 1.4);
  sun.position.set(0.6, 1, 0.8);
  scene.add(sun);
  camera = new THREE.PerspectiveCamera(40, 1, 0.1, 2000);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  plane = new THREE.Plane(new THREE.Vector3(0, -1, 0), 1e6);
  root = new THREE.Group();
  scene.add(root);
  let down = null;
  renderer.domElement.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener("pointerup", (e) => {
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) { down = null; return; }
    down = null; pick(e);
  });
  new ResizeObserver(resize).observe(container);
  resize();
  (function loop() { requestAnimationFrame(loop); controls.update(); renderer.render(scene, camera); })();
}

function resize() {
  if (!wrap) return;
  const w = Math.max(1, wrap.clientWidth), h = Math.max(1, wrap.clientHeight);
  renderer.setSize(w, h, false);
  renderer.domElement.style.width = w + "px"; renderer.domElement.style.height = h + "px";
  camera.aspect = w / h; camera.updateProjectionMatrix();
}

// ---------- geometry: unit-cell boxes per voxel form (app/model3d/spec.py cell_boxes, same numbers) ----------
function cellBoxes(form, facing, half, nb, pane) {
  if (form === "cube") return [[0, 0, 0, 1, 1, 1]];
  if (form === "slab") return half === "top" ? [[0, 0.5, 0, 1, 1, 1]] : [[0, 0, 0, 1, 0.5, 1]];
  if (form === "stairs") {
    const base = half === "top" ? [0, 0.5, 0, 1, 1, 1] : [0, 0, 0, 1, 0.5, 1];
    const [y0, y1] = half === "top" ? [0, 0.5] : [0.5, 1];
    const step = { back: [0, y0, 0.5, 1, y1, 1], front: [0, y0, 0, 1, y1, 0.5],
                   right: [0.5, y0, 0, 1, y1, 1], left: [0, y0, 0, 0.5, y1, 1] }[facing] || [0, y0, 0, 1, y1, 1];
    return [base, step];
  }
  if (form === "post") {
    const out = [[0.375, 0, 0.375, 0.625, 1, 0.625]];
    for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      if (!nb(dx, dz)) continue;
      const x = dx > 0 ? [0.625, 1] : dx < 0 ? [0, 0.375] : [0.4375, 0.5625];
      const z = dz > 0 ? [0.625, 1] : dz < 0 ? [0, 0.375] : [0.4375, 0.5625];
      out.push([x[0], 0.4, z[0], x[1], 0.9, z[1]]);
    }
    return out;
  }
  if (form === "panel") {
    if (pane && (facing === "front" || facing === "back")) return [[0, 0, 0.4375, 1, 1, 0.5625]];
    if (pane && (facing === "left" || facing === "right")) return [[0.4375, 0, 0, 0.5625, 1, 1]];
    const t = 0.1875;
    return [{ front: [0, 0, 0, 1, 1, t], back: [0, 0, 1 - t, 1, 1, 1], left: [0, 0, 0, t, 1, 1],
              right: [1 - t, 0, 0, 1, 1, 1], up: [0, 1 - t, 0, 1, 1, 1], down: [0, 0, 0, 1, t, 1] }[facing || "front"]];
  }
  return [[0, 0, 0, 1, 1, 1]];
}

// One merged geometry from boxes in three.js coordinates; UVs scaled by face size so half blocks show half a texture.
function mergeBoxes(boxes) {
  const pos = [], nor = [], uv = [], idx = [];
  for (const [x0, y0, z0, x1, y1, z1] of boxes) {
    const w = x1 - x0, h = y1 - y0, d = z1 - z0;
    const g = new THREE.BoxGeometry(w, h, d);
    g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
    const p = g.attributes.position.array, n = g.attributes.normal.array, t = g.attributes.uv.array;
    const dims = [[d, h], [d, h], [w, d], [w, d], [w, h], [w, h]];   // px, nx, py, ny, pz, nz
    const base = pos.length / 3;
    for (let v = 0; v < 24; v++) {
      const [du, dv] = dims[Math.floor(v / 4)];
      pos.push(p[3 * v], p[3 * v + 1], p[3 * v + 2]); nor.push(n[3 * v], n[3 * v + 1], n[3 * v + 2]);
      uv.push(t[2 * v] * du, t[2 * v + 1] * dv);
    }
    for (const i of g.index.array) idx.push(base + i);
    g.dispose();
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  out.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3));
  out.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  out.setIndex(idx);
  return out;
}

function hatchTexture() {
  if (texCache.has("#unknown")) return texCache.get("#unknown");
  const c = document.createElement("canvas"); c.width = c.height = 16;
  const g = c.getContext("2d");
  g.fillStyle = "#9a9a9a"; g.fillRect(0, 0, 16, 16);
  g.strokeStyle = "#5c5c5c"; g.lineWidth = 2;
  for (let k = -16; k <= 16; k += 6) { g.beginPath(); g.moveTo(k, 16); g.lineTo(k + 16, 0); g.stroke(); }
  const t = new THREE.CanvasTexture(c);
  t.magFilter = THREE.NearestFilter; t.colorSpace = THREE.SRGBColorSpace;
  texCache.set("#unknown", t);
  return t;
}
function texture(id) {
  if (texCache.has(id)) return texCache.get(id);
  const t = loader.load(`/api/textures/${encodeURIComponent(id)}.png`);
  t.magFilter = THREE.NearestFilter; t.minFilter = THREE.NearestFilter; t.colorSpace = THREE.SRGBColorSpace;
  texCache.set(id, t);
  return t;
}
function materialFor(id) {
  if (!id) return new THREE.MeshLambertMaterial({ map: hatchTexture(), clippingPlanes: [plane] });
  return new THREE.MeshLambertMaterial({ map: texture(id), alphaTest: 0.1, transparent: false, side: THREE.DoubleSide,
    color: TINT.test(id) ? 0x86c45a : 0xffffff, clippingPlanes: [plane] });
}

// ---------- the model ----------
function clear() {
  for (const p of parts) {
    root.remove(p.mesh); p.mesh.geometry.dispose(); p.mat.dispose();
    if (p.lines) { root.remove(p.lines); p.lines.geometry.dispose(); p.lines.material.dispose(); }
  }
  parts = [];
}

function setModel(model, options) {
  clear();
  data = model; opts = options; onPick = options.onPick; selected = null;
  if (!model) return;
  const occ = new Map();
  for (const v of model.voxels) occ.set(`${v[0]},${v[1]},${v[2]}`, v);
  const perPart = model.parts.map(() => []);
  for (const [x, y, z, pi, form, facing, half] of model.voxels) {
    const nb = (dx, dz) => { const o = occ.get(`${x + dx},${y},${z + dz}`); return !!o && (o[4] === "post" || o[4] === "cube"); };
    for (const b of cellBoxes(form, facing, half, nb, model.parts[pi].pane)) {
      // spec cell box -> three.js coordinates (z flipped)
      perPart[pi].push([x + b[0], y + b[1], -(z + b[5]), x + b[3], y + b[4], -(z + b[2])]);
    }
  }
  model.parts.forEach((p, i) => {
    if (!perPart[i].length) { parts.push(null); return; }
    const geo = mergeBoxes(perPart[i]);
    const mat = materialFor(opts.shown(i));
    const mesh = new THREE.Mesh(geo, mat);
    mesh.userData.part = i;
    root.add(mesh);
    parts.push({ mesh, mat, lines: null, geo, shownId: opts.shown(i) });
  });
  frame();
  refresh();
}

function frame() {
  const [lo, hi] = data.bounds;
  const c = new THREE.Vector3((lo[0] + hi[0] + 1) / 2, (lo[1] + hi[1] + 1) / 2, -(lo[2] + hi[2] + 1) / 2);
  // fit the bounding sphere in the narrower of the two fields of view, from the front-left corner, above
  const R = 0.5 * Math.hypot(hi[0] - lo[0] + 1, hi[1] - lo[1] + 1, hi[2] - lo[2] + 1);
  const vfov = THREE.MathUtils.degToRad(camera.fov), hfov = 2 * Math.atan(Math.tan(vfov / 2) * camera.aspect);
  const dist = 1.05 * R / Math.sin(Math.min(vfov, hfov) / 2);
  const dir = new THREE.Vector3(-1.1, 0.8, 1.5).normalize();
  controls.target.copy(c);
  camera.position.copy(c).addScaledVector(dir, dist);
  camera.near = 0.1; camera.far = dist * 10; camera.updateProjectionMatrix();
  controls.update();
}

// Re-read each part's shown block and state (after a pick) and redraw materials and outlines.
function refresh() {
  if (!data) return;
  parts.forEach((p, i) => {
    if (!p) return;
    const id = opts.shown(i);
    if (id !== p.shownId) { p.mat.dispose(); p.mat = materialFor(id); p.mesh.material = p.mat; p.shownId = id; }
    if (p.lines) { root.remove(p.lines); p.lines.geometry.dispose(); p.lines.material.dispose(); p.lines = null; }
    const st = opts.state(i), isSel = selected === i;
    const style = isSel ? { color: 0x1d9a55, dash: 0 } : showStates ? STATE_LINE[st] : null;
    p.mat.emissive = new THREE.Color(isSel ? 0x1d9a55 : 0x000000);
    p.mat.emissiveIntensity = isSel ? 0.35 : 0;
    if (!style) return;
    const eg = new THREE.EdgesGeometry(p.geo, 30);
    const m = style.dash ? new THREE.LineDashedMaterial({ color: style.color, dashSize: style.dash, gapSize: style.gap, clippingPlanes: [plane] })
                         : new THREE.LineBasicMaterial({ color: style.color, clippingPlanes: [plane] });
    const lines = new THREE.LineSegments(eg, m);
    if (style.dash) lines.computeLineDistances();
    lines.renderOrder = 2;
    root.add(lines); p.lines = lines;
  });
}

function setHeight(h) {   // show layers 0..h (voxel y <= h)
  height = h;
  plane.constant = h + 1.001;
}
function setShowStates(on) { showStates = on; refresh(); }
function select(i) { selected = i; refresh(); }

const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
function pick(e) {
  if (!data || !onPick) return;
  const r = renderer.domElement.getBoundingClientRect();
  ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const hits = ray.intersectObjects(parts.filter(Boolean).map((p) => p.mesh), false)
    .filter((h) => h.point.y <= height + 1.001);
  onPick(hits.length ? hits[0].object.userData.part : null);
}

window.view3d = { init, setModel, refresh, setHeight, setShowStates, select, resize };
export { cellBoxes, mergeBoxes, TINT };   // the talk page (app/static/talk.js) draws the saved model with the same geometry
window.dispatchEvent(new Event("view3d-ready"));
