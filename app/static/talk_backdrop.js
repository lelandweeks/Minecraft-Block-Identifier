// The backdrop of /talk: an original dusk landscape drawn in code from flat shapes and the local block textures.
// It has its own orthographic camera (1 unit = 1 px of a 1920 x 1080 stage, origin at the stage centre) and is drawn
// before the slides' scene, behind everything.
//   sky        one plane, dark at the top (the page colour), a gradient only in the bottom 35%: deep purple, then a
//              thin warm pink-orange band
//   mountains  4 layers of flat stair-stepped silhouettes (16 px steps), lighter toward the horizon, each drifting
//              sideways at its own speed and shifted by the camera move between slides
//   clouds     5 flat stepped strips near the top corners, very low contrast, drifting slowly
//   terrain    one merged mesh of blocks along the bottom edge (grass, dirt, stone, a cherry tree, flowers, 2 torches
//              with a warm glow), at most 14% of the slide height. Columns near text or a scene sink below the edge.
//   scrims     the page colour, solid over every text box, label, bar and 3D object of the slide (boxes that touch
//              are merged) and fading out over 56 px around it, so the backdrop never shows behind content.
// Levels (talk.json "backdrop"): full = all of it; light = mountains at half opacity, terrain only in the corners,
// no clouds; minimal = the farthest mountain layer only. Missing textures are drawn in flat colours.
import * as THREE from "three";

const STEP = 16;                  // mountain steps, px at 1080p
const PERIOD = 3840;              // the mountains repeat every PERIOD px (a multiple of STEP)
const B = 24;                     // a terrain block, px at 1080p
const TILT = 0.38;                // the terrain leans toward the camera so block tops show
const MAX_TERRAIN = 0.14;         // of the slide height
const FEATHER = 56, PAD = 10;     // scrims: soft edge, and the solid margin around content (px at 1080p)
const CLEAR = 44;                 // terrain stays this far from any text or scene (so no scrim dims it)
const CORNER = 720;               // light level: terrain only where |x| > CORNER (the outer 240 px each side)
const RATE = 5;                   // how fast levels change (1/s)

const SKY = [   // [stage y from the top in px, colour]; above the first stop the page colour shows
  [702, 0x14161a], [792, 0x211a30], [842, 0x3f2952], [868, 0x8a4d74], [884, 0xd9826c], [894, 0xe9a06e],
  [906, 0xb56478], [940, 0x5a3c6c], [1080, 0x3a2a52],
];
const MOUNTAINS = [   // far to near: colour, top range (stage y px), drift (px/s), shift per slide (px)
  { color: 0x5b4278, top: [764, 904], drift: 2.5, shift: 30, seed: 11 },
  { color: 0x47325f, top: [832, 962], drift: 5, shift: 60, seed: 23 },
  { color: 0x37284c, top: [900, 1012], drift: 8, shift: 100, seed: 37 },
  { color: 0x291e3a, top: [962, 1052], drift: 12, shift: 150, seed: 53 },
];
const CLOUD = 0x1f2231;
const CLOUDS = [   // stage px: left edge, bottom, widths of the stacked rows (bottom row first)
  { x: 40, y: 52, rows: [224, 144, 64], ph: 0 }, { x: 300, y: 30, rows: [128, 64], ph: 2 },
  { x: 1500, y: 44, rows: [256, 176, 80], ph: 4 }, { x: 1730, y: 70, rows: [144, 80], ph: 1 },
  { x: 1240, y: 24, rows: [112, 48], ph: 3 },
];
export const LEVELS = {
  full:    { sky: 1, mountains: [1, 1, 1, 1], clouds: 1, terrain: "anywhere" },
  light:   { sky: 1, mountains: [0.5, 0.5, 0.5, 0.5], clouds: 0, terrain: "corners" },
  minimal: { sky: 1, mountains: [0.5, 0, 0, 0], clouds: 0, terrain: null },
};

function rng(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
const approach = (a, b, dt) => a + (b - a) * (1 - Math.exp(-dt * RATE));
const flat = (opts) => new THREE.MeshBasicMaterial({ transparent: true, depthTest: false, depthWrite: false,
                                                      side: THREE.DoubleSide, ...opts });

// Axis-aligned rectangles [x0, y0, x1, y1] (backdrop units) as one geometry.
function rects(list, z = 0) {
  const pos = [], idx = [];
  for (const [x0, y0, x1, y1] of list) {
    const n = pos.length / 3;
    pos.push(x0, y0, z, x1, y0, z, x1, y1, z, x0, y1, z);
    idx.push(n, n + 1, n + 2, n, n + 2, n + 3);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  return g;
}

// ---------- mountains: a periodic height profile in 16 px steps, two periods wide so it can wrap ----------
function mountainGeo(m) {
  const r = rng(m.seed), waves = [2, 4, 7, 11, 17, 27].map((k, i) => ({ k, a: [1, 0.65, 0.5, 0.35, 0.22, 0.12][i], p: r() * 6.283 }));
  const cols = PERIOD / STEP, h = [];
  for (let j = 0; j < cols; j++) {
    const x = (j + 0.5) * STEP;
    h.push(waves.reduce((s, w) => s + w.a * Math.sin(6.2832 * w.k * x / PERIOD + w.p), 0));
  }
  const lo = Math.min(...h), hi = Math.max(...h), list = [];
  for (let j = 0; j < 2 * cols; j++) {
    const n = Math.pow((h[j % cols] - lo) / (hi - lo), 1.6);   // narrower peaks, wider valleys
    const top = Math.round((m.top[1] - n * (m.top[1] - m.top[0])) / STEP) * STEP;   // stage y, on the 16 px grid
    list.push([j * STEP, 540 - top, (j + 1) * STEP, -4000]);
  }
  return rects(list);
}

function cloudGeo(c) {
  const list = [];
  c.rows.forEach((w, i) => {
    const x0 = c.x + i * STEP * 2 - 960, y0 = 540 - c.y + i * STEP;
    list.push([x0, y0, x0 + w, y0 + STEP]);
  });
  return rects(list);
}

// ---------- terrain textures: one 64 x 64 atlas of 16 px tiles; flat colours until (and unless) a texture loads ----------
const TILES = ["grass_block", "grass_top", "dirt", "stone", "cherry_log", "cherry_leaves", "torch", "poppy",
               "dandelion", "cornflower", "allium", "oxeye_daisy", "azure_bluet", "short_grass"];
const PLANT_HEAD = { poppy: "#c8302a", dandelion: "#f2d23a", cornflower: "#4a6fd8", allium: "#b07ad8",
                     oxeye_daisy: "#f0f0e8", azure_bluet: "#e8ecf4" };
function drawFallback(ctx, id, x, y) {
  const r = rng(id.length * 97), px = (c, a, b, w, h) => { ctx.fillStyle = c; ctx.fillRect(x + a, y + b, w, h); };
  const noisy = (base, spread) => {
    for (let i = 0; i < 16; i++) for (let j = 0; j < 16; j++) {
      const c = new THREE.Color(base).multiplyScalar(1 - spread / 2 + r() * spread);
      px(`#${c.getHexString()}`, i, j, 1, 1);
    }
  };
  if (id === "grass_block") { noisy(0x86603e, 0.25); px("#5d8a3a", 0, 0, 16, 3); px("#5d8a3a", 2, 3, 3, 1); px("#5d8a3a", 9, 3, 4, 2); }
  else if (id === "grass_top") noisy(0x5d8a3a, 0.25);
  else if (id === "dirt") noisy(0x86603e, 0.25);
  else if (id === "stone") noisy(0x7e7e7e, 0.2);
  else if (id === "cherry_log") noisy(0x3a2230, 0.3);
  else if (id === "cherry_leaves") noisy(0xe6aec2, 0.25);
  else if (id === "torch") { px("#6b4a26", 7, 6, 2, 10); px("#f6c445", 7, 4, 2, 2); px("#fff2b0", 7, 5, 1, 1); }
  else if (id === "short_grass") { for (const [a, h] of [[3, 7], [6, 10], [9, 8], [12, 6]]) px("#5d8a3a", a, 16 - h, 1, h); }
  else if (PLANT_HEAD[id]) { px("#3f7a2a", 7, 8, 2, 8); px(PLANT_HEAD[id], 6, 5, 4, 3); }
}
function makeAtlas() {
  const cv = document.createElement("canvas");
  cv.width = cv.height = 64;
  const ctx = cv.getContext("2d");
  ctx.imageSmoothingEnabled = false;
  const tex = new THREE.CanvasTexture(cv);
  tex.magFilter = tex.minFilter = THREE.NearestFilter;
  tex.generateMipmaps = false;
  tex.colorSpace = THREE.SRGBColorSpace;
  const at = (id) => { const k = TILES.indexOf(id); return [(k % 4) * 16, Math.floor(k / 4) * 16]; };
  for (const id of TILES) drawFallback(ctx, id, ...at(id));
  for (const id of TILES) {
    if (id === "grass_top") continue;
    const img = new Image();
    img.onload = () => {
      const [x, y] = at(id), s = Math.min(img.width, img.height);
      ctx.clearRect(x, y, 16, 16);
      ctx.drawImage(img, 0, 0, s, s, x, y, 16, 16);
      if (id === "grass_block") {   // no top texture in the folder: a top made from the green pixels of the side
        const d = ctx.getImageData(x, y, 16, 3).data, greens = [];
        for (let i = 0; i < d.length; i += 4) if (d[i + 1] > d[i] && d[i + 1] > d[i + 2] && d[i + 3] > 200) greens.push([d[i], d[i + 1], d[i + 2]]);
        if (greens.length > 8) {
          const [gx, gy] = at("grass_top"), r = rng(5);
          for (let i = 0; i < 16; i++) for (let j = 0; j < 16; j++) {
            const c = greens[Math.floor(r() * greens.length)];
            ctx.fillStyle = `rgb(${c[0]},${c[1]},${c[2]})`;
            ctx.fillRect(gx + i, gy + j, 1, 1);
          }
        }
      }
      tex.needsUpdate = true;
    };
    img.onerror = () => {};   // missing: the flat colours stay
    img.src = `/api/textures/${id}.png`;
  }
  const uv = (id) => {   // [u0, v0, u1, v1] of a tile, a hair inside its edges
    const [x, y] = at(id), e = 0.02;
    return [(x + e) / 64, 1 - (y + 16 - e) / 64, (x + 16 - e) / 64, 1 - (y + e) / 64];
  };
  return { tex, uv };
}

// ---------- terrain: blocks two rows deep, one merged mesh; every vertex belongs to a "unit" (a column, or the tree) ----
function buildTerrain(atlas) {
  const N = 100, X0 = -N * B / 2, r = rng(2026);
  const col = (stageX) => Math.floor((stageX - 960 - X0) / B);
  // the tree stands where no slide's text reaches the bottom (between the footer of slide 10 and its caption)
  const T = col(760), torches = [col(30), col(1866)];
  const front = [], back = [];
  let h = 2, run = 0, bh = 3;
  for (let c = 0; c < N; c++, run++) {
    const q = r();
    if (run >= 3 && (q < 0.22 || q > 0.78)) { h = Math.max(2, Math.min(4, h + (q < 0.5 ? -1 : 1))); run = 0; }
    if (c % 4 === 0) bh = Math.min(4, h + (r() < 0.5 ? 1 : 0));
    front.push(h);
    back.push(Math.max(h, bh));
  }
  for (let c = T - 2; c <= T + 2; c++) { front[c] = 2; back[c] = 2; }
  const unitOf = (c) => (c >= T - 2 && c <= T + 2 ? T : c);
  const cells = new Map(), key = (c, y, z) => `${c},${y},${z}`;
  const put = (c, y, z, type) => cells.set(key(c, y, z), type);
  for (let c = 0; c < N; c++) {
    [front[c], back[c]].forEach((hh, z) => {
      const rock = r() < 0.08 && Math.abs(c - T) > 2;   // grass under the tree
      for (let y = 0; y < hh; y++) put(c, y, z, y === hh - 1 ? (rock ? "stone" : "grass") : y === 0 ? "stone" : "dirt");
    });
  }
  const g = front[T];   // the cherry tree, on the back row
  put(T, g, 1, "log"); put(T, g + 1, 1, "log");
  for (let c = T - 2; c <= T + 2; c++) for (const z of [0, 1]) put(c, g + 2, z, "leaves");
  for (let c = T - 1; c <= T + 1; c++) for (const z of [0, 1]) put(c, g + 3, z, "leaves");
  put(T - 2, g + 1, 0, "leaves"); put(T + 2, g + 1, 0, "leaves");
  const plants = [];
  const FLOWERS = ["poppy", "dandelion", "cornflower", "allium", "oxeye_daisy", "azure_bluet"];
  for (let c = 0; c < N; c++) {
    if (Math.abs(c - T) <= 2 || cells.get(key(c, front[c] - 1, 0)) !== "grass") continue;
    if (torches.includes(c)) { plants.push([c, front[c], "torch"]); continue; }
    const q = r();
    if (q < 0.12) plants.push([c, front[c], FLOWERS[Math.floor(r() * FLOWERS.length)]]);
    else if (q < 0.24) plants.push([c, front[c], "short_grass"]);
  }
  for (const c of torches) if (!plants.some((p) => p[0] === c)) plants.push([c, front[c], "torch"]);

  const pos = [], uvs = [], colors = [], units = [], idx = [];
  const quad = (pts, tile, shade, unit) => {
    const n = pos.length / 3, [u0, v0, u1, v1] = atlas.uv(tile), c = new THREE.Color().setScalar(shade);
    pts.forEach((p) => { pos.push(...p); colors.push(c.r, c.g, c.b); units.push(unit); });
    uvs.push(u0, v0, u1, v0, u1, v1, u0, v1);
    idx.push(n, n + 1, n + 2, n, n + 2, n + 3);
  };
  const SIDE = { grass: "grass_block", dirt: "dirt", stone: "stone", log: "cherry_log", leaves: "cherry_leaves" };
  const TOP = { grass: "grass_top", dirt: "dirt", stone: "stone", log: "cherry_log", leaves: "cherry_leaves" };
  for (const [k, type] of cells) {
    const [c, y, z] = k.split(",").map(Number), x0 = X0 + c * B, x1 = x0 + B, y0 = y * B, y1 = y0 + B;
    const zf = -z * B, zb = zf - B, u = unitOf(c);
    if (!cells.has(key(c, y + 1, z)) || type === "leaves")
      quad([[x0, y1, zf], [x1, y1, zf], [x1, y1, zb], [x0, y1, zb]], TOP[type], 1, u);
    if (z === 0 || !cells.has(key(c, y, z - 1)) || cells.get(key(c, y, z - 1)) === "leaves")
      quad([[x0, y0, zf], [x1, y0, zf], [x1, y1, zf], [x0, y1, zf]], SIDE[type], type === "leaves" ? 0.72 : 0.6, u);
  }
  for (const [c, y, id] of plants) {   // two crossed planes
    const cx = X0 + (c + 0.5) * B, cz = -B / 2, d = B * 0.35, y0 = y * B, y1 = y0 + B;
    quad([[cx - d, y0, cz - d], [cx + d, y0, cz + d], [cx + d, y1, cz + d], [cx - d, y1, cz - d]], id, 0.9, unitOf(c));
    quad([[cx - d, y0, cz + d], [cx + d, y0, cz - d], [cx + d, y1, cz - d], [cx - d, y1, cz + d]], id, 0.9, unitOf(c));
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geo.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
  geo.setIndex(idx);
  // transparent only so that it is drawn in render order with the flat layers (it is cut out, never see-through)
  const mat = new THREE.MeshBasicMaterial({ map: atlas.tex, vertexColors: true, alphaTest: 0.5, side: THREE.DoubleSide,
                                            transparent: true });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.frustumCulled = false;
  // per unit: x range and the top at full height, after the tilt (local units)
  const cos = Math.cos(TILT), sin = Math.sin(TILT), info = new Map();
  for (let i = 0; i < units.length; i++) {
    const x = pos[3 * i], yy = pos[3 * i + 1] * cos - pos[3 * i + 2] * sin, u = units[i];
    const o = info.get(u) || { x0: Infinity, x1: -Infinity, top: -Infinity };
    o.x0 = Math.min(o.x0, x); o.x1 = Math.max(o.x1, x); o.top = Math.max(o.top, yy);
    info.set(u, o);
  }
  const torchAt = plants.filter((p) => p[2] === "torch").map(([c, y]) => ({
    unit: unitOf(c), x: X0 + (c + 0.5) * B, y: (y + 0.62) * B, z: -B / 2 }));
  return { mesh, base: Float32Array.from(pos), units: Int32Array.from(units), info, torches: torchAt, N, unitOf };
}

function glowTexture() {
  const cv = document.createElement("canvas");
  cv.width = cv.height = 64;
  const ctx = cv.getContext("2d"), gr = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);
  gr.addColorStop(0, "rgba(255,190,110,0.9)"); gr.addColorStop(0.35, "rgba(255,150,70,0.35)"); gr.addColorStop(1, "rgba(255,120,40,0)");
  ctx.fillStyle = gr; ctx.fillRect(0, 0, 64, 64);
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

// ---------- scrims: one instanced quad per box, solid in the page colour inside, fading out over FEATHER ----------
const MAX_SCRIMS = 256;
function makeScrims(bg) {
  const geo = new THREE.PlaneGeometry(1, 1);
  const half = new THREE.InstancedBufferAttribute(new Float32Array(MAX_SCRIMS * 2), 2);
  geo.setAttribute("aHalf", half);
  const mat = new THREE.ShaderMaterial({
    transparent: true, depthTest: false, depthWrite: false,
    // this shader writes its colour to the canvas as is (no colour conversion), so the hex digits give exactly the page colour
    uniforms: { uColor: { value: new THREE.Vector3(((bg >> 16) & 255) / 255, ((bg >> 8) & 255) / 255, (bg & 255) / 255) },
                uFeather: { value: FEATHER }, uAlpha: { value: 1 } },
    vertexShader: `attribute vec2 aHalf; varying vec2 vP; varying vec2 vHalf; uniform float uFeather;
      void main() { vHalf = aHalf; vP = position.xy * 2.0 * (aHalf + uFeather);
        gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0); }`,
    fragmentShader: `uniform vec3 uColor; uniform float uFeather; uniform float uAlpha; varying vec2 vP; varying vec2 vHalf;
      void main() { float d = length(max(abs(vP) - vHalf, 0.0));
        gl_FragColor = vec4(uColor, uAlpha * (1.0 - smoothstep(0.0, uFeather, d))); }`,
  });
  const mesh = new THREE.InstancedMesh(geo, mat, MAX_SCRIMS);
  mesh.frustumCulled = false;
  mesh.count = 0;
  return { mesh, half };
}

// Boxes [x0, y0, x1, y1] -> fewer boxes: any two that come within gap of each other become the box around both.
function mergeBoxes(list, gap) {
  const out = list.filter((b) => b[2] > b[0] && b[3] > b[1]).map((b) => b.slice());
  for (let changed = true; changed;) {
    changed = false;
    for (let i = 0; i < out.length && !changed; i++) {
      for (let j = i + 1; j < out.length; j++) {
        const a = out[i], b = out[j];
        if (a[0] - gap < b[2] && b[0] - gap < a[2] && a[1] - gap < b[3] && b[1] - gap < a[3]) {
          out[i] = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
          out.splice(j, 1);
          changed = true;
          break;
        }
      }
    }
  }
  return out;
}

// ---------- the backdrop ----------
export function createBackdrop(renderer, bg) {
  const scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-960, 960, 540, -540, -1000, 1000);
  scene.background = new THREE.Color(bg);   // drawn first every frame: this clears the canvas to the page colour
  camera.position.z = 500;
  const st = {
    enabled: true, master: 1, level: LEVELS.full,
    sky: 1, mountains: [1, 1, 1, 1], clouds: 1,
    W: 1920, H: 1080, stageW: 1920, stageH: 1080, k: 1, left: -960, bottom: -540,
  };

  const skyMat = flat({ vertexColors: true, dithering: true });
  const sky = new THREE.Mesh(new THREE.BufferGeometry(), skyMat);
  sky.renderOrder = 0; sky.frustumCulled = false;
  scene.add(sky);

  const mountains = MOUNTAINS.map((m, i) => {
    const mesh = new THREE.Mesh(mountainGeo(m), flat({ color: m.color }));
    mesh.renderOrder = 1 + i; mesh.frustumCulled = false;
    scene.add(mesh);
    return { ...m, mesh };
  });

  const cloudMat = flat({ color: CLOUD });
  const clouds = CLOUDS.map((c) => {
    const mesh = new THREE.Mesh(cloudGeo(c), cloudMat);
    mesh.renderOrder = 6; mesh.frustumCulled = false;
    scene.add(mesh);
    return { ...c, mesh };
  });

  const atlas = makeAtlas(), terrain = buildTerrain(atlas);
  const tg = new THREE.Group();
  tg.rotation.x = TILT;
  tg.add(terrain.mesh);
  terrain.mesh.renderOrder = 7;
  scene.add(tg);
  const DROP = 8 * B;   // how far a sunk unit goes down (local units): below the bottom edge
  const rise = new Map(), target = new Map();
  for (const u of terrain.info.keys()) { rise.set(u, 1); target.set(u, 1); }
  let riseDirty = true;
  const terrainTop = Math.max(...[...terrain.info.values()].map((o) => o.top));
  const fit = Math.min(1, (MAX_TERRAIN * 1080 - 4) / (terrainTop - B * 0.5 * Math.cos(TILT)));   // height above the edge
  tg.scale.setScalar(fit);

  const glowMat = flat({ map: glowTexture(), blending: THREE.AdditiveBlending, color: 0xffffff });
  const GLOW = 46;
  const glows = terrain.torches.map((t, i) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(2 * GLOW, 2 * GLOW), glowMat.clone());
    m.renderOrder = 8; m.frustumCulled = false;
    scene.add(m);
    return { ...t, mesh: m, ph: i * 1.7 };
  });

  const scrims = makeScrims(bg);
  scrims.mesh.renderOrder = 10;
  scene.add(scrims.mesh);

  function buildSky() {
    const stops = SKY.map(([y, c]) => [540 - y, new THREE.Color(c)]);
    if (st.bottom < stops[stops.length - 1][0]) stops.push([st.bottom - 1, stops[stops.length - 1][1]]);
    const pos = [], col = [], idx = [], x0 = st.left - 1, x1 = -st.left + 1;
    stops.forEach(([y, c], i) => {
      pos.push(x0, y, 0, x1, y, 0); col.push(c.r, c.g, c.b, c.r, c.g, c.b);
      if (i) { const n = 2 * i; idx.push(n - 2, n - 1, n + 1, n - 2, n + 1, n); }
    });
    sky.geometry.dispose();
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
    g.setIndex(idx);
    sky.geometry = g;
  }

  // window W x H CSS px, stage stageW x stageH CSS px, centred in it
  function resize(W, H, stageW, stageH) {
    Object.assign(st, { W, H, stageW, stageH, k: 1080 / stageH });
    const hw = W * st.k / 2, hh = H * st.k / 2;
    Object.assign(camera, { left: -hw, right: hw, top: hh, bottom: -hh });
    camera.updateProjectionMatrix();
    st.left = -hw; st.bottom = -hh;
    tg.position.y = st.bottom - B * 0.5 * Math.cos(TILT) * fit;   // the lowest half block sits under the bottom edge
    buildSky();
  }

  function setLevel(name, instant) {
    st.level = LEVELS[name] || LEVELS.full;
    if (instant) snap = true;
  }
  let snap = true;

  // Stage CSS px box [x0, y0, x1, y1] -> backdrop units
  const toUnits = (b) => {
    const k = st.k, cx = st.stageW / 2, cy = st.stageH / 2;
    return [(b[0] - cx) * k, (cy - b[3]) * k, (b[2] - cx) * k, (cy - b[1]) * k];   // x0, y0 (bottom), x1, y1 (top)
  };
  const unitBox = (u) => {   // a unit at full height, backdrop units
    const o = terrain.info.get(u);
    return [o.x0 * fit, st.bottom - B * 0.5 * Math.cos(TILT) * fit, o.x1 * fit, tg.position.y + o.top * fit];
  };

  // t: seconds; slideX: camera x in slides (1.5 = halfway from slide 2 to 3); scrimBoxes: stage px boxes of all
  // content on screen; clearBoxes: those of the current slide, which the terrain keeps away from.
  function update(t, dt, slideX, scrimBoxes, clearBoxes) {
    const L = st.level, inst = snap;
    snap = false;
    const go = (a, b) => (inst ? b : approach(a, b, dt));
    st.master = go(st.master, st.enabled ? 1 : 0);
    st.sky = go(st.sky, L.sky);
    st.clouds = go(st.clouds, L.clouds);
    skyMat.opacity = st.sky * st.master;
    sky.visible = skyMat.opacity > 0.003;
    mountains.forEach((m, i) => {
      st.mountains[i] = go(st.mountains[i], L.mountains[i]);
      m.mesh.material.opacity = st.mountains[i] * st.master;
      m.mesh.visible = m.mesh.material.opacity > 0.003;
      const off = (((m.drift * t + m.shift * slideX) % PERIOD) + PERIOD) % PERIOD;
      m.mesh.position.x = st.left - off;
    });
    cloudMat.opacity = st.clouds * st.master;
    clouds.forEach((c, i) => {
      c.mesh.visible = cloudMat.opacity > 0.003;
      c.mesh.position.x = 40 * Math.sin(t * 0.07 + c.ph) - 14 * slideX + (i % 2 ? 6 : -6) * Math.sin(t * 0.03);
    });

    // terrain: a unit stands when the level allows it there and it is clear of every box of the current slide
    const clear = clearBoxes.map(toUnits);
    for (const u of terrain.info.keys()) {
      let want = st.enabled && L.terrain ? 1 : 0;
      if (want) {
        const [x0, y0, x1, y1] = unitBox(u);
        if (L.terrain === "corners" && x0 < CORNER && x1 > -CORNER) want = 0;
        for (const b of clear) {
          if (!want) break;
          if (x0 < b[2] + CLEAR && b[0] - CLEAR < x1 && y0 < b[3] + CLEAR && b[1] - CLEAR < y1) want = 0;
        }
      }
      target.set(u, want);
    }
    // no stray columns: a standing run shorter than 3 columns sinks too
    for (let c = 0; c < terrain.N;) {
      let e = c;
      while (e < terrain.N && target.get(terrain.unitOf(e)) === target.get(terrain.unitOf(c))) e++;
      if (target.get(terrain.unitOf(c)) === 1 && e - c < 3) for (let k = c; k < e; k++) target.set(terrain.unitOf(k), 0);
      c = e;
    }
    for (const [u, want] of target) {
      const r0 = rise.get(u), r1 = inst ? want : approach(r0, want, dt * 0.8);
      if (Math.abs(r1 - r0) > 1e-4 || (inst && r1 !== r0)) { rise.set(u, Math.abs(r1 - want) < 1e-3 ? want : r1); riseDirty = true; }
    }
    if (riseDirty) {
      const p = terrain.mesh.geometry.attributes.position, a = p.array, base = terrain.base, un = terrain.units;
      for (let i = 0; i < un.length; i++) a[3 * i + 1] = base[3 * i + 1] - (1 - rise.get(un[i])) * DROP;
      p.needsUpdate = true;
      riseDirty = false;
    }
    terrain.mesh.visible = [...rise.values()].some((v) => v > 0.001);
    const cos = Math.cos(TILT), sin = Math.sin(TILT);
    for (const g of glows) {
      const r = rise.get(g.unit), y = g.y - (1 - r) * DROP;
      g.mesh.position.set(g.x * fit, tg.position.y + (y * cos - g.z * sin) * fit, 0);
      g.mesh.material.opacity = r * st.master * (0.78 + 0.12 * Math.sin(t * 6.1 + g.ph) + 0.06 * Math.sin(t * 13.7 + g.ph));
      g.mesh.visible = g.mesh.material.opacity > 0.003;
    }

    // scrims: boxes that would touch are merged into one, so a chart gets one calm shape, not many
    const merged = mergeBoxes(scrimBoxes.map(toUnits), PAD + FEATHER / 2);
    const m4 = new THREE.Matrix4();
    let n = 0;
    for (const [x0, y0, x1, y1] of merged) {
      if (n >= MAX_SCRIMS) break;
      const hw = (x1 - x0) / 2 + PAD, hh = (y1 - y0) / 2 + PAD;
      if (!(hw > 0 && hh > 0)) continue;
      m4.makeScale(2 * (hw + FEATHER), 2 * (hh + FEATHER), 1).setPosition((x0 + x1) / 2, (y0 + y1) / 2, 0);
      scrims.mesh.setMatrixAt(n, m4);
      scrims.half.setXY(n, hw, hh);
      n++;
    }
    scrims.mesh.count = st.master > 0.002 ? n : 0;
    scrims.mesh.instanceMatrix.needsUpdate = true;
    scrims.half.needsUpdate = true;
  }

  return {
    scene, camera, resize, setLevel, update,
    get enabled() { return st.enabled; },
    set enabled(on) { st.enabled = !!on; },
    snap() { snap = true; },
    get visible() { return st.master > 0.002; },
    // for the screenshot script: how much of the slide height the standing terrain (and its glows) takes
    info() {
      let top = st.bottom;
      for (const [u, r] of rise) if (r > 0.5) top = Math.max(top, unitBox(u)[3]);
      for (const g of glows) if (rise.get(g.unit) > 0.5) top = Math.max(top, g.mesh.position.y + GLOW);
      const up = [...rise.values()].filter((r) => r > 0.5).length;
      return { terrain_fraction: (top - st.bottom) / 1080, units_up: up, units: rise.size, scrims: scrims.mesh.count,
               level: Object.keys(LEVELS).find((k) => LEVELS[k] === st.level), enabled: st.enabled };
    },
  };
}
