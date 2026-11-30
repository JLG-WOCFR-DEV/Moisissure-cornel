// Géométrie analytique de la boîte de Cornell (mêmes cotes que moisissure_build.py, repère Blender : Z en haut)
export const W = 0.555, D = 0.555, H = 0.555, HX = W / 2;
const rad = (d) => d * Math.PI / 180;
export const BLOCKS = [
  { cx: 0.095, cy: 0.175, hs: 0.0825, h: 0.165, th: rad(-17) },
  { cx: -0.095, cy: 0.375, hs: 0.0825, h: 0.330, th: rad(17) },
].map((b) => ({ ...b, c: Math.cos(b.th), s: Math.sin(b.th) }));
export const LAMP = { x0: -0.065, x1: 0.065, y0: 0.2275, y1: 0.3325, z: H - 0.0006 };
export const LE = [34 * 1.0, 34 * 0.80, 34 * 0.58];   // radiance du plafonnier (Emission 34, couleur 1 / 0,80 / 0,58)

// segment p->q coupé par le bloc b ?
export function hitBlock(b, px, py, pz, qx, qy, qz) {
  const dx0 = px - b.cx, dy0 = py - b.cy, dx1 = qx - b.cx, dy1 = qy - b.cy;
  const ax = b.c * dx0 + b.s * dy0, ay = -b.s * dx0 + b.c * dy0;
  const bx = b.c * dx1 + b.s * dy1, by = -b.s * dx1 + b.c * dy1;
  let t0 = 1e-4, t1 = 1 - 1e-4, d, u, v, w;
  d = bx - ax;
  if (Math.abs(d) < 1e-12) { if (ax < -b.hs || ax > b.hs) return false; }
  else { u = (-b.hs - ax) / d; v = (b.hs - ax) / d; if (u > v) { w = u; u = v; v = w; } if (u > t0) t0 = u; if (v < t1) t1 = v; if (t0 > t1) return false; }
  d = by - ay;
  if (Math.abs(d) < 1e-12) { if (ay < -b.hs || ay > b.hs) return false; }
  else { u = (-b.hs - ay) / d; v = (b.hs - ay) / d; if (u > v) { w = u; u = v; v = w; } if (u > t0) t0 = u; if (v < t1) t1 = v; if (t0 > t1) return false; }
  d = qz - pz;
  if (Math.abs(d) < 1e-12) { if (pz < -0.002 || pz > b.h) return false; }
  else { u = (-0.002 - pz) / d; v = (b.h - pz) / d; if (u > v) { w = u; u = v; v = w; } if (u > t0) t0 = u; if (v < t1) t1 = v; if (t0 > t1) return false; }
  return true;
}

// Éclairement direct géométrique du plafonnier en (p, n) : [sans occlusion, bloc 1 seul, bloc 2 seul]
const LS = 5;
export function lampG(px, py, pz, nx, ny, nz, out) {
  const ox = px + nx * 0.003, oy = py + ny * 0.003, oz = pz + nz * 0.003;
  const dA = (LAMP.x1 - LAMP.x0) * (LAMP.y1 - LAMP.y0) / (LS * LS);
  let g0 = 0, g1 = 0, g2 = 0;
  for (let i = 0; i < LS; i++) for (let j = 0; j < LS; j++) {
    const lx = LAMP.x0 + (i + 0.5) / LS * (LAMP.x1 - LAMP.x0), ly = LAMP.y0 + (j + 0.5) / LS * (LAMP.y1 - LAMP.y0), lz = LAMP.z;
    const dx = lx - ox, dy = ly - oy, dz = lz - oz, r2 = dx * dx + dy * dy + dz * dz, r = Math.sqrt(r2);
    const cp = (nx * dx + ny * dy + nz * dz) / r, cl = dz / r;       // normale lampe = -Z
    if (cp <= 0 || cl <= 0) continue;
    const f = cp * cl / r2 * dA;
    g0 += f;
    if (!hitBlock(BLOCKS[0], ox, oy, oz, lx, ly, lz)) g1 += f;
    if (!hitBlock(BLOCKS[1], ox, oy, oz, lx, ly, lz)) g2 += f;
  }
  out[0] = g0; out[1] = g0 - g1; out[2] = g0 - g2;   // G0, perte due au bloc 1, perte due au bloc 2
}

// Surfaces rectangulaires : origine o, arêtes u et v, normale n, grille de patchs nu x nv
export function makeSurfaces() {
  const S = [];
  const add = (o, u, v, n, nu, nv, block = -1) => S.push({ o, u, v, n, nu, nv, block });
  const NW = 16;
  add([-HX, 0, 0], [W, 0, 0], [0, D, 0], [0, 0, 1], NW, NW);     // sol
  add([-HX, 0, H], [W, 0, 0], [0, D, 0], [0, 0, -1], NW, NW);    // plafond
  add([-HX, D, 0], [W, 0, 0], [0, 0, H], [0, -1, 0], NW, NW);    // fond
  add([-HX, 0, 0], [0, D, 0], [0, 0, H], [1, 0, 0], NW, NW);     // gauche
  add([HX, 0, 0], [0, D, 0], [0, 0, H], [-1, 0, 0], NW, NW);     // droite
  BLOCKS.forEach((b, bi) => {
    const ux = [b.c, b.s, 0], uy = [-b.s, b.c, 0], e = 2 * b.hs, nz = Math.round(b.h / 0.0275);
    const P = (a, c2, z) => [b.cx + ux[0] * a + uy[0] * c2, b.cy + ux[1] * a + uy[1] * c2, z];
    add(P(-b.hs, -b.hs, b.h), [ux[0] * e, ux[1] * e, 0], [uy[0] * e, uy[1] * e, 0], [0, 0, 1], 6, 6, bi);
    add(P(b.hs, -b.hs, 0), [uy[0] * e, uy[1] * e, 0], [0, 0, b.h], ux, 6, nz, bi);
    add(P(-b.hs, -b.hs, 0), [uy[0] * e, uy[1] * e, 0], [0, 0, b.h], [-ux[0], -ux[1], 0], 6, nz, bi);
    add(P(-b.hs, b.hs, 0), [ux[0] * e, ux[1] * e, 0], [0, 0, b.h], uy, 6, nz, bi);
    add(P(-b.hs, -b.hs, 0), [ux[0] * e, ux[1] * e, 0], [0, 0, b.h], [-uy[0], -uy[1], 0], 6, nz, bi);
  });
  // atlas : une tuile par surface, rangées simples
  let x = 0, y = 0, rowH = 0; const AW = 128;
  for (const s of S) {
    if (x + s.nu > AW) { x = 0; y += rowH; rowH = 0; }
    s.tx = x; s.ty = y; x += s.nu; rowH = Math.max(rowH, s.nv);
    s.lu = Math.hypot(...s.u); s.lv = Math.hypot(...s.v);
  }
  let AH = 1; while (AH < y + rowH) AH *= 2;
  return { S, AW, AH };
}

// Surface la plus plausible pour un point (p, n) et ses coordonnées d'atlas
export function classify(S, AW, AH, px, py, pz, nx, ny, nz, out) {
  let best = -1, bestScore = -1e9, ba = 0, bb = 0;
  for (let k = 0; k < S.length; k++) {
    const s = S[k];
    const dx = px - s.o[0], dy = py - s.o[1], dz = pz - s.o[2];
    const dist = Math.abs(dx * s.n[0] + dy * s.n[1] + dz * s.n[2]);
    const a = (dx * s.u[0] + dy * s.u[1] + dz * s.u[2]) / (s.lu * s.lu), b = (dx * s.v[0] + dy * s.v[1] + dz * s.v[2]) / (s.lv * s.lv);
    const ma = 0.008 / s.lu, mb = 0.008 / s.lv;
    const outside = Math.max(0, -a - ma, a - 1 - ma) * s.lu + Math.max(0, -b - mb, b - 1 - mb) * s.lv;
    const score = (nx * s.n[0] + ny * s.n[1] + nz * s.n[2]) - dist * 120 - outside * 120;
    if (score > bestScore) { bestScore = score; best = k; ba = a; bb = b; }
  }
  const s = S[best];
  const cu = Math.min(Math.max(ba * s.nu, 0.5), s.nu - 0.5), cv = Math.min(Math.max(bb * s.nv, 0.5), s.nv - 0.5);
  out[0] = (s.tx + cu) / AW; out[1] = (s.ty + cv) / AH;
  out[2] = best; out[3] = Math.min(s.nu - 1, Math.max(0, Math.floor(ba * s.nu))) + s.nu * Math.min(s.nv - 1, Math.max(0, Math.floor(bb * s.nv)));
}

// Palette (valeurs linéaires, identiques aux nodes RGB du cadre PALETTE dans Blender)
export const PAL = {
  wall: [[0.73, 0.73, 0.70], [0.63, 0.065, 0.05], [0.14, 0.45, 0.091]],
  stain: [0.55, 0.47, 0.30], young: [0.86, 0.85, 0.80],
  mid: [[0.84, 0.82, 0.74], [0.78, 0.24, 0.30], [0.20, 0.50, 0.40]],
  dark: [[0.62, 0.60, 0.54], [0.30, 0.015, 0.035], [0.04, 0.15, 0.10]],
  dots: [0.05, 0.045, 0.04], ring: [0.93, 0.92, 0.88],
  hair: [[0.86, 0.85, 0.80], [0.92, 0.72, 0.75], [0.82, 0.88, 0.84]],
  drop: [1.0, 0.86, 0.55], tend: [[0.62, 0.50, 0.36], [0.82, 0.74, 0.60]],
  lampMold: [0.55, 0.50, 0.40], worldA: [0.030, 0.038, 0.050],
};
