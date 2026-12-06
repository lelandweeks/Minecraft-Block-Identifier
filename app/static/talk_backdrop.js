// The backdrop of /talk: an original dusk landscape drawn in code from flat shapes and the local block textures.
// It has its own orthographic camera (1 unit = 1 px of a 1920 x 1080 stage, origin at the stage center) and is drawn
// before the slides' scene, behind everything.
//
// One horizon band per slide. talk.js gives the boxes of everything on the slide (text, labels, charts, bars, the 3D
// scene) with every step shown; the band starts 40 px below the lowest of them and runs to the bottom edge, across
// the full width. Nothing of the backdrop is drawn above that line (only the clouds, below). Over the first 120 px
// of the band one full-width fade goes from the page color to clear. A band under 90 px shows only a thin horizon
// glow along the bottom edge.
//   sky        a gradient (deep purple, a thin warm pink-orange band), fitted into the band
//   mountains  4 layers of flat stair-stepped silhouettes (16 px steps), lighter toward the horizon, scaled into
//              the band, each drifting sideways at its own speed and shifted by the camera move between slides
//   terrain    one merged mesh of 48 px blocks along the bottom edge (grass, dirt, stone, a cherry tree, flowers,
//              2 torches with a warm glow), drawn over the fade; a column (or the tree) that would reach above the
//              band sinks below the edge
//   clouds     flat stepped strips near the top corners, very low contrast, drifting slowly; on "full" slides only,
//              and only those with no content within 80 px
// Levels (talk.json "backdrop"): full = all of it; light = mountains at half opacity, terrain only in the corners,
// no clouds; minimal = the farthest mountain layer only. Missing textures are drawn in flat colors.
import * as THREE from "three";

const STEP = 16;                  // mountain steps, px at 1080p
const PERIOD = 3840;              // the mountains repeat every PERIOD px (a multiple of STEP)
const B = 48;                     // a terrain block, px at 1080p
const TILT = 0.38;                // the terrain leans toward the camera so block tops show
const GAP = 40;                   // the band starts this far below the lowest content
const FADE = 120;                 // the fade at the top of the band
const MIN_BAND = 90;              // a shorter band shows only the thin glow
const THIN = 40;                  // the thin glow's height
const CLOUD_GAP = 80;             // a cloud shows only with no content this close
const CORNER = 720;               // light level: terrain only where |x| > CORNER (the outer 240 px each side)
const RATE = 5;                   // how fast things change (1/s)

// The landscape is drawn for a band from REF_TOP to the bottom (1080) and scaled into each slide's band.
const REF_TOP = 702, REF_H = 1080 - REF_TOP;
// Colors. Everything purple is derived from the page background (talk.json "background"), so a new background keeps
// the landscape in step: mix(bg, LAVENDER, t) lightens it, mix(bg, black, t) darkens it. The warm band is fixed.
const LAVENDER = 0xc8b4f0;
export function mix(a, b, t) {
  const ch = (v, k) => (v >> k) & 255, m = (k) => Math.round(ch(a, k) + (ch(b, k) - ch(a, k)) * t);
  return (m(16) << 16) | (m(8) << 8) | m(0);
}
// bg: 0xRRGGBB -> every color the backdrop and the slides' empty cells use
export function palette(bg) {
  return {
    background: bg,
    fade: bg,                                   // the fade over the top of the band is the background itself
    empty: mix(bg, 0x000000, 0.3),              // the empty part of bars and block rows: a darker purple
    cloud: mix(bg, 0xffffff, 0.05),             // very low contrast
    thin: mix(bg, 0xc0607a, 0.45),              // the bottom of the thin horizon glow
    sky: [   // [stage y from the top in px, color], in the reference band
      [702, bg], [792, mix(bg, LAVENDER, 0.1)], [842, mix(bg, 0x8a4d9a, 0.55)], [868, 0x9a5078], [884, 0xe0866c],
      [894, 0xeea270], [906, 0xc06878], [940, mix(bg, LAVENDER, 0.35)], [1080, mix(bg, LAVENDER, 0.22)],
    ],
    // far to near: the farthest lightest; each at least 1.08:1 from the background and from the next
    mountains: [0.44, 0.3, 0.18, 0.08].map((t) => mix(bg, LAVENDER, t)),
  };
}
const MOUNTAINS = [   // far to near: top range (stage y px), drift (px/s), shift per slide (px)
  { top: [764, 904], drift: 2.5, shift: 30, seed: 11 },
  { top: [832, 962], drift: 5, shift: 60, seed: 23 },
  { top: [900, 1012], drift: 8, shift: 100, seed: 37 },
  { top: [962, 1052], drift: 12, shift: 150, seed: 53 },
];
const CLOUD_SWAY = 46;            // how far a cloud drifts either way (px)
const CLOUD_SHIFT = 14;           // and how far it moves per slide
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
const approachRate = (a, b, dt, rate) => a + (b - a) * (1 - Math.exp(-dt * rate));

// ---------- mountains: a periodic height profile, two periods wide so it can wrap; one quad per 16 px column ----------
function mountainLayer(m) {
  const r = rng(m.seed), waves = [2, 4, 7, 11, 17, 27].map((k, i) => ({ k, a: [1, 0.65, 0.5, 0.35, 0.22, 0.12][i], p: r() * 6.283 }));
  const cols = PERIOD / STEP, h = [];
  for (let j = 0; j < cols; j++) {
    const x = (j + 0.5) * STEP;
    h.push(waves.reduce((s, w) => s + w.a * Math.sin(6.2832 * w.k * x / PERIOD + w.p), 0));
  }
  const lo = Math.min(...h), hi = Math.max(...h), tops = [], list = [];
  for (let j = 0; j < 2 * cols; j++) {
    const n = Math.pow((h[j % cols] - lo) / (hi - lo), 1.6);   // narrower peaks, wider valleys
    tops.push(m.top[1] - n * (m.top[1] - m.top[0]));          // stage y, in the reference band
    list.push([j * STEP, 0, (j + 1) * STEP, -4000]);
  }
  return { geo: rects(list), tops };
}
// Put the tops into the band [T, 1080] scaled by s, on the 16 px grid and never above T.
function placeMountain(layer, T, s) {
  const p = layer.mesh.geometry.attributes.position, a = p.array;
  layer.tops.forEach((y, j) => {
    const top = Math.max(T, Math.ceil((T + (y - REF_TOP) * s) / STEP) * STEP);
    a[12 * j + 1] = a[12 * j + 4] = 540 - top;    // the two upper corners of column j (rects(): y0 first)
  });
  p.needsUpdate = true;
}

function cloudGeo(c) {
  const list = [];
  c.rows.forEach((w, i) => {
    const x0 = c.x + i * STEP * 2 - 960, y0 = 540 - c.y + i * STEP;
    list.push([x0, y0, x0 + w, y0 + STEP]);
  });
  return rects(list);
}
// a cloud's extent in stage px, over its whole drift, when the camera rests on slide i
function cloudBox(c, i) {
  const w = Math.max(...c.rows), top = c.y - c.rows.length * STEP, dx = -CLOUD_SHIFT * (i - 4.5);
  return [c.x + dx - CLOUD_SWAY, top, c.x + w + dx + CLOUD_SWAY, c.y];
}

// ---------- terrain textures: one 64 x 64 atlas of 16 px tiles; flat colors until (and unless) a texture loads ----------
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
    img.onerror = () => {};   // missing: the flat colors stay
    img.src = `/api/textures/${id}.png`;
  }
  const uv = (id) => {   // [u0, v0, u1, v1] of a tile, a hair inside its edges
    const [x, y] = at(id), e = 0.02;
    return [(x + e) / 64, 1 - (y + 16 - e) / 64, (x + 16 - e) / 64, 1 - (y + e) / 64];
  };
  return { tex, uv };
}

// ---------- terrain: 48 px blocks two rows deep, one merged mesh; every vertex belongs to a "unit" (a column, or the
// tree with the columns under it) that stands or sinks as one ----------
function buildTerrain(atlas) {
  const N = 50, X0 = -N * B / 2, r = rng(2026);
  const col = (stageX) => Math.floor((stageX - 960 - X0) / B);
  // the tree stands where slides 1, 5 and 10 have room under their text
  const T = col(760), torches = [col(80), col(1790)];
  const front = [], back = [];
  let h = 1, run = 0, bh = 1;
  for (let c = 0; c < N; c++, run++) {
    const q = r();
    if (run >= 3 && (q < 0.3 || q > 0.7)) { h = q < 0.5 ? 1 : 2; run = 0; }
    if (c % 3 === 0) bh = r() < 0.5 ? 2 : 1;
    front.push(h);
    back.push(Math.max(h, bh));
  }
  for (let c = T - 2; c <= T + 2; c++) { front[c] = 1; back[c] = 1; }
  const unitOf = (c) => (c >= T - 2 && c <= T + 2 ? T : c);
  const cells = new Map(), key = (c, y, z) => `${c},${y},${z}`;
  const put = (c, y, z, type) => cells.set(key(c, y, z), type);
  for (let c = 0; c < N; c++) {
    [front[c], back[c]].forEach((hh, z) => {
      const rock = r() < 0.1 && Math.abs(c - T) > 2;   // grass under the tree
      for (let y = 0; y < hh; y++) put(c, y, z, y === hh - 1 ? (rock ? "stone" : "grass") : "dirt");
    });
  }
  // the cherry tree: a trunk on the back row, a wide crown and two drooping ends
  put(T, 1, 1, "log"); put(T, 2, 1, "log");
  for (let c = T - 2; c <= T + 2; c++) for (const z of [0, 1]) put(c, 3, z, "leaves");
  for (let c = T - 1; c <= T + 1; c++) for (const z of [0, 1]) put(c, 4, z, "leaves");
  put(T - 2, 2, 0, "leaves"); put(T + 2, 2, 0, "leaves");
  const plants = [];
  const FLOWERS = ["poppy", "dandelion", "cornflower", "allium", "oxeye_daisy", "azure_bluet"];
  for (let c = 0; c < N; c++) {
    if (Math.abs(c - T) <= 2 || cells.get(key(c, front[c] - 1, 0)) !== "grass") continue;
    if (torches.includes(c)) continue;
    const q = r();
    if (q < 0.18) plants.push([c, front[c], FLOWERS[Math.floor(r() * FLOWERS.length)]]);
    else if (q < 0.3) plants.push([c, front[c], "short_grass"]);
  }
  for (const c of torches) plants.push([c, front[c], "torch"]);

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
  for (const [c, y, id] of plants) {   // two crossed planes (a torch a little larger, so it reads)
    const k = id === "torch" ? 1.4 : 1, cx = X0 + (c + 0.5) * B, cz = -B / 2, d = B * 0.35 * k, y0 = y * B, y1 = y0 + B * k;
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
    unit: unitOf(c), x: X0 + (c + 0.5) * B, y: (y + 0.62 * 1.4) * B, z: -B / 2 }));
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

// ---------- the backdrop ----------
export function createBackdrop(renderer, bg) {
  const P = palette(bg);
  const scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-960, 960, 540, -540, -1000, 1000);
  scene.background = new THREE.Color(bg);   // drawn first every frame: this clears the canvas to the page color
  camera.position.z = 500;
  const st = {
    enabled: true, master: 1, level: LEVELS.full, slide: 0,
    sky: 1, mountains: [1, 1, 1, 1], thin: 0,
    T: REF_TOP, s: 1, targetT: REF_TOP, mode: "band", placed: null,
    W: 1920, H: 1080, stageW: 1920, stageH: 1080, k: 1, left: -960, bottom: -540,
  };
  let snap = true;

  // sky: one strip of vertex colors; its rows are moved into the band
  const skyMat = flat({ vertexColors: true, dithering: true });
  const sky = new THREE.Mesh(new THREE.BufferGeometry(), skyMat);
  sky.renderOrder = 0; sky.frustumCulled = false;
  scene.add(sky);
  function placeSky() {
    const top = st.T, rows = P.sky.map(([y, c]) => [top + (y - REF_TOP) * st.s, new THREE.Color(c)]);
    rows.push([Math.max(1080, 540 - st.bottom) + 1, rows[rows.length - 1][1]]);   // down to the window's bottom
    const pos = [], col = [], idx = [], x0 = st.left - 1, x1 = -st.left + 1;
    rows.forEach(([y, c], i) => {
      pos.push(x0, 540 - y, 0, x1, 540 - y, 0); col.push(c.r, c.g, c.b, c.r, c.g, c.b);
      if (i) { const n = 2 * i; idx.push(n - 2, n - 1, n + 1, n - 2, n + 1, n); }
    });
    sky.geometry.dispose();
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
    g.setIndex(idx);
    sky.geometry = g;
  }

  const mountains = MOUNTAINS.map((m, i) => {
    const layer = mountainLayer(m);
    const mesh = new THREE.Mesh(layer.geo, flat({ color: P.mountains[i] }));
    mesh.renderOrder = 1 + i; mesh.frustumCulled = false;
    scene.add(mesh);
    return { ...m, ...layer, mesh };
  });

  // the fade: the page color, solid above the band, clear 120 px into it (one full-width plane)
  const fadeMat = new THREE.ShaderMaterial({
    transparent: true, depthTest: false, depthWrite: false,
    // this shader writes its color to the canvas as is (no color conversion), so the hex digits give exactly the page color
    uniforms: { uColor: { value: new THREE.Vector3(((P.fade >> 16) & 255) / 255, ((P.fade >> 8) & 255) / 255, (P.fade & 255) / 255) },
                uTop: { value: 0 }, uBottom: { value: -FADE } },
    vertexShader: `varying float vY; void main() { vec4 w = modelMatrix * vec4(position, 1.0); vY = w.y;
      gl_Position = projectionMatrix * viewMatrix * w; }`,
    fragmentShader: `uniform vec3 uColor; uniform float uTop; uniform float uBottom; varying float vY;
      void main() { gl_FragColor = vec4(uColor, smoothstep(uBottom, uTop, vY)); }`,
  });
  const fade = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), fadeMat);
  fade.renderOrder = 6; fade.frustumCulled = false;
  scene.add(fade);

  // the thin glow (bands under 90 px): the page color at its top, a dim warm purple at the bottom edge
  const thinMat = flat({ vertexColors: true, dithering: true });
  const thinGeo = new THREE.BufferGeometry();
  const c0 = new THREE.Color(bg), c1 = new THREE.Color(P.thin);
  thinGeo.setAttribute("position", new THREE.Float32BufferAttribute(new Float32Array(12), 3));
  thinGeo.setAttribute("color", new THREE.Float32BufferAttribute([c1.r, c1.g, c1.b, c1.r, c1.g, c1.b, c0.r, c0.g, c0.b, c0.r, c0.g, c0.b], 3));
  thinGeo.setIndex([0, 1, 2, 0, 2, 3]);
  const thin = new THREE.Mesh(thinGeo, thinMat);
  thin.renderOrder = 7; thin.frustumCulled = false;
  scene.add(thin);

  const atlas = makeAtlas(), terrain = buildTerrain(atlas);
  const tg = new THREE.Group();
  tg.rotation.x = TILT;
  tg.add(terrain.mesh);
  terrain.mesh.renderOrder = 8;   // over the fade: the blocks are never faded, and never reach above the band
  scene.add(tg);
  const DROP = 5 * B;   // how far a sunk unit goes down (local units): below the bottom edge
  const rise = new Map(), target = new Map();
  for (const u of terrain.info.keys()) { rise.set(u, 0); target.set(u, 0); }
  let riseDirty = true;

  const glowMat = flat({ map: glowTexture(), blending: THREE.AdditiveBlending, color: 0xffffff });
  const GLOW = 60;
  const glows = terrain.torches.map((t, i) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(2 * GLOW, 2 * GLOW), glowMat.clone());
    m.renderOrder = 9; m.frustumCulled = false;
    scene.add(m);
    return { ...t, mesh: m, ph: i * 1.7 };
  });

  const clouds = CLOUDS.map((c) => {
    const mesh = new THREE.Mesh(cloudGeo(c), flat({ color: P.cloud, opacity: 0 }));
    mesh.renderOrder = 10; mesh.frustumCulled = false;
    scene.add(mesh);
    return { ...c, mesh, a: 0, want: 0 };
  });

  const cos = Math.cos(TILT), sin = Math.sin(TILT);
  const unitTop = (u) => {   // stage y of a unit's top at full height (its torch glow included)
    let top = tg.position.y + terrain.info.get(u).top;
    for (const g of glows) if (g.unit === u) top = Math.max(top, tg.position.y + g.y * cos - g.z * sin + GLOW);
    return 540 - top;
  };

  // window W x H CSS px, stage stageW x stageH CSS px, centerd in it
  function resize(W, H, stageW, stageH) {
    Object.assign(st, { W, H, stageW, stageH, k: 1080 / stageH });
    const hw = W * st.k / 2, hh = H * st.k / 2;
    Object.assign(camera, { left: -hw, right: hw, top: hh, bottom: -hh });
    camera.updateProjectionMatrix();
    st.left = -hw; st.bottom = -hh;
    tg.position.y = st.bottom - B * 0.5 * cos;   // the lowest half block sits under the bottom edge
    fade.scale.set(2 * hw + 2, 4000, 1);
    st.placed = null;
    pickTargets();
  }

  // The slide the camera goes to: the boxes (stage CSS px) of everything on it with every step shown, its level,
  // its number (for the clouds' place).
  let boxes = [];
  function setSlide(list, level, i, instant) {
    boxes = (list || []).map((b) => b.map((v) => v * st.k));   // stage px at 1080p
    st.level = LEVELS[level] || LEVELS.full;
    st.slide = i;
    pickTargets();
    if (instant) snap = true;
  }
  function pickTargets() {
    const edge = boxes.length ? Math.max(...boxes.map((b) => b[3])) : 0;
    st.targetT = edge + GAP;
    st.mode = 1080 - st.targetT >= MIN_BAND ? "band" : 1080 - st.targetT > 2 ? "thin" : "none";
    const L = st.level, band = st.mode === "band" && st.enabled;
    for (const u of terrain.info.keys()) {
      let want = band && L.terrain ? 1 : 0;
      const o = terrain.info.get(u);
      if (want && L.terrain === "corners" && o.x0 < CORNER && o.x1 > -CORNER) want = 0;
      if (want && unitTop(u) < st.targetT) want = 0;   // it must stay inside the band
      target.set(u, want);
    }
    for (let c = 0; c < terrain.N;) {   // no stray columns: a standing run shorter than 3 columns sinks too
      let e = c;
      while (e < terrain.N && target.get(terrain.unitOf(e)) === target.get(terrain.unitOf(c))) e++;
      if (target.get(terrain.unitOf(c)) === 1 && e - c < 3) for (let k = c; k < e; k++) target.set(terrain.unitOf(k), 0);
      c = e;
    }
    for (const c of clouds) {
      const [x0, y0, x1, y1] = cloudBox(c, st.slide);
      c.want = st.enabled && L.clouds && !boxes.some((b) =>
        x0 < b[2] + CLOUD_GAP && b[0] - CLOUD_GAP < x1 && y0 < b[3] + CLOUD_GAP && b[1] - CLOUD_GAP < y1) ? 1 : 0;
    }
  }

  // t: seconds; slideX: camera x in slides (1.5 = halfway from slide 2 to 3)
  function update(t, dt, slideX) {
    const L = st.level, inst = snap, band = st.mode === "band";
    snap = false;
    const go = (a, b, rate = RATE) => (inst ? b : approachRate(a, b, dt, rate));
    st.master = go(st.master, st.enabled ? 1 : 0);
    // the band's top and scale; the top moves down at once (never over the new slide's content), up gently
    const T1 = Math.min(1080, st.targetT), s1 = Math.min(1, (1080 - T1) / REF_H);
    st.T = inst || T1 > st.T ? T1 : go(st.T, T1);
    st.s = go(st.s, s1);
    if (!st.placed || Math.abs(st.placed[0] - st.T) > 0.05 || Math.abs(st.placed[1] - st.s) > 0.0005 || st.placed[2] !== st.left) {
      placeSky();
      for (const m of mountains) placeMountain(m, st.T, st.s);
      st.placed = [st.T, st.s, st.left];
    }
    fadeMat.uniforms.uTop.value = 540 - st.T;
    fadeMat.uniforms.uBottom.value = 540 - st.T - FADE;
    fade.position.set(0, 540 - st.T - FADE + 2000, 0);   // covers everything above the end of the fade

    st.sky = go(st.sky, band ? L.sky : 0);
    skyMat.opacity = st.sky * st.master;
    sky.visible = skyMat.opacity > 0.003;
    mountains.forEach((m, i) => {
      st.mountains[i] = go(st.mountains[i], band ? L.mountains[i] : 0);
      m.mesh.material.opacity = st.mountains[i] * st.master;
      m.mesh.visible = m.mesh.material.opacity > 0.003;
      const off = (((m.drift * t + m.shift * slideX) % PERIOD) + PERIOD) % PERIOD;
      m.mesh.position.x = st.left - off;
    });
    st.thin = go(st.thin, st.mode === "thin" ? 1 : 0);
    thinMat.opacity = st.thin * st.master;
    thin.visible = thinMat.opacity > 0.003;
    if (thin.visible) {   // from max(T, bottom - 40 px) down to the window's bottom
      const p = thinGeo.attributes.position, yTop = 540 - Math.max(st.T, 1080 - THIN), yBot = st.bottom - 1;
      p.array.set([st.left - 1, yBot, 0, -st.left + 1, yBot, 0, -st.left + 1, yTop, 0, st.left - 1, yTop, 0]);
      p.needsUpdate = true;
    }

    for (const [u, want] of target) {
      const r0 = rise.get(u), r1 = go(r0, want, RATE * 0.8);
      if (r1 !== r0) { rise.set(u, Math.abs(r1 - want) < 1e-3 ? want : r1); riseDirty = true; }
    }
    if (riseDirty) {
      const p = terrain.mesh.geometry.attributes.position, a = p.array, base = terrain.base, un = terrain.units;
      for (let i = 0; i < un.length; i++) a[3 * i + 1] = base[3 * i + 1] - (1 - rise.get(un[i])) * DROP;
      p.needsUpdate = true;
      riseDirty = false;
    }
    terrain.mesh.visible = [...rise.values()].some((v) => v > 0.001);
    for (const g of glows) {
      const r = rise.get(g.unit), y = g.y - (1 - r) * DROP;
      g.mesh.position.set(g.x, tg.position.y + y * cos - g.z * sin, 0);
      g.mesh.material.opacity = r * st.master * (0.78 + 0.12 * Math.sin(t * 6.1 + g.ph) + 0.06 * Math.sin(t * 13.7 + g.ph));
      g.mesh.visible = g.mesh.material.opacity > 0.003;
    }

    for (const c of clouds) {
      c.a = go(c.a, c.want);
      c.mesh.material.opacity = c.a * st.master;
      c.mesh.visible = c.mesh.material.opacity > 0.003;
      c.mesh.position.x = (CLOUD_SWAY - 6) * Math.sin(t * 0.07 + c.ph) + 6 * Math.sin(t * 0.03 + c.ph)
        - CLOUD_SHIFT * (slideX - 4.5);
    }
  }

  // backdrop units -> viewport CSS px
  const toPx = (x, y) => [st.W / 2 + x / st.k, st.H / 2 - y / st.k];
  return {
    scene, camera, resize, setSlide, update,
    get enabled() { return st.enabled; },
    set enabled(on) { st.enabled = !!on; pickTargets(); },
    snap() { snap = true; },
    // for the screenshot script: the band (viewport px), the tallest standing terrain, the clouds that show
    info() {
      const band = st.mode === "band", [, bandTop] = toPx(0, 540 - st.T);
      let tTop = null;
      for (const [u, r] of rise) if (r > 0.5) tTop = Math.min(tTop == null ? Infinity : tTop, unitTop(u));
      const cl = clouds.filter((c) => c.mesh.visible).map((c) => {
        const bx = new THREE.Box3().setFromObject(c.mesh), a = toPx(bx.min.x, bx.max.y), b = toPx(bx.max.x, bx.min.y);
        return [a[0], a[1], b[0], b[1]];
      });
      return { palette: P, mode: st.enabled ? st.mode : "off", band_top: bandTop, band_px: Math.max(0, 1080 - st.T),
               level: Object.keys(LEVELS).find((k) => LEVELS[k] === st.level), enabled: st.enabled,
               terrain_top: tTop == null ? null : toPx(0, 540 - tTop)[1], terrain_units: [...rise.values()].filter((r) => r > 0.5).length,
               clouds: cl };
    },
  };
}
