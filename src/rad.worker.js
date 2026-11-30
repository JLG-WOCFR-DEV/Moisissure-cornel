// Radiosité temps réel : ~1800 patchs, facteurs de forme précalculés (avec visibilité), résolue à chaque
// changement d'état de la moisissure. Sortie : éclairement indirect par patch, écrit dans un atlas RGBA16F.
import { BLOCKS, hitBlock, LE, PAL } from './geo.js';

let N = 0, M = 0, F, Fo, P, Gd, S, sm, texel, AW, AH, E, B, MAT = 4;
const f32 = new Float32Array(1), u32 = new Uint32Array(f32.buffer);
function toHalf(v) {
  f32[0] = v; const x = u32[0], s = (x >> 16) & 0x8000; let e = ((x >> 23) & 0xff) - 112, m = x & 0x7fffff;
  if (e <= 0) { if (e < -10) return s; m = (m | 0x800000) >> (1 - e); return s | (m >> 13); }
  if (e >= 31) return s | 0x7bff;
  return s | (e << 10) | (m >> 13);
}
const ss = (x, a, b) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

function formFactors(open) {
  F = new Float32Array(N * N); Fo = new Float32Array(N);
  const vis = (i, x, y, z) => {
    const ox = P[i * 7] + P[i * 7 + 3] * 0.003, oy = P[i * 7 + 1] + P[i * 7 + 4] * 0.003, oz = P[i * 7 + 2] + P[i * 7 + 5] * 0.003;
    return !(hitBlock(BLOCKS[0], ox, oy, oz, x, y, z) || hitBlock(BLOCKS[1], ox, oy, oz, x, y, z));
  };
  for (let i = 0; i < N; i++) {
    const ix = P[i * 7], iy = P[i * 7 + 1], iz = P[i * 7 + 2], inx = P[i * 7 + 3], iny = P[i * 7 + 4], inz = P[i * 7 + 5];
    let sum = 0;
    for (let j = 0; j < N; j++) {
      if (j === i) continue;
      const jx = P[j * 7] + P[j * 7 + 3] * 0.003, jy = P[j * 7 + 1] + P[j * 7 + 4] * 0.003, jz = P[j * 7 + 2] + P[j * 7 + 5] * 0.003;
      const dx = jx - ix, dy = jy - iy, dz = jz - iz, r2 = dx * dx + dy * dy + dz * dz;
      const ci = inx * dx + iny * dy + inz * dz, cj = -(P[j * 7 + 3] * dx + P[j * 7 + 4] * dy + P[j * 7 + 5] * dz);
      if (ci <= 1e-6 || cj <= 1e-6) continue;
      const A = P[j * 7 + 6], f = ci * cj * A / (r2 * (Math.PI * r2 + A));   // approximation point-disque
      if (f < 1e-7 || !vis(i, jx, jy, jz)) continue;
      F[i * N + j] = f; sum += f;
    }
    for (let k = 0; k < M; k++) {
      const jx = open[k * 7], jy = open[k * 7 + 1], jz = open[k * 7 + 2];
      const dx = jx - ix, dy = jy - iy, dz = jz - iz, r2 = dx * dx + dy * dy + dz * dz;
      const ci = inx * dx + iny * dy + inz * dz, cj = -(open[k * 7 + 3] * dx + open[k * 7 + 4] * dy + open[k * 7 + 5] * dz);
      if (ci <= 1e-6 || cj <= 1e-6) continue;
      const A = open[k * 7 + 6], f = ci * cj * A / (r2 * (Math.PI * r2 + A));
      if (!vis(i, jx, jy, jz)) continue;
      Fo[i] += f; sum += f;
    }
    if (sum > 1) { const k = 1 / sum; for (let j = 0; j < N; j++) F[i * N + j] *= k; Fo[i] *= k; }
  }
}

const rho = new Float32Array(3);
function albedo(age, sp, wall, inh, modeA) {
  const g = Math.min(1, Math.max(0, age / MAT));
  const wc = PAL.wall[wall], st = ss(age, -1.6, 0) * 0.38 * 0.55, y = PAL.young, md = PAL.mid[sp], dk = PAL.dark[sp];
  const pg = ss(g, 0.3, 1), cl = ss(age, 0.25, 1.9), cov = ss(age, 0, 0.18) * (1 - 0.85 * inh);
  const fz = cov * (1 - 0.55 * g) * (sp === 0 ? 1 : sp === 1 ? 0.65 : 0.35);
  for (let c = 0; c < 3; c++) {
    const sub = modeA ? y[c] : wc[c] + (PAL.stain[c] - wc[c]) * st;
    const pig = md[c] + (dk[c] - md[c]) * pg, col = y[c] + (pig - y[c]) * cl;
    rho[c] = (sub + (col - sub) * cov) * (1 - 0.24 * fz);
  }
}

function solve(time, modeA, dim) {
  const R = new Float32Array(N * 3), X = new Float32Array(N), bg = modeA ? PAL.worldA : [0, 0, 0];
  for (let i = 0; i < N; i++) {
    let r = 0, g = 0, b = 0, ex = 0;
    for (let k = 0; k < S; k++) {
      const o = i * S + k, T = modeA ? sm.TA[o] : sm.TB[o], age = time - T;
      if (modeA && (age < 0 || sm.lz[o] > 0.5)) continue;
      albedo(age, modeA ? sm.wall[o] : sm.sp[o], sm.wall[o], modeA ? 0 : sm.inh[o], modeA);
      r += rho[0]; g += rho[1]; b += rho[2]; ex++;
    }
    const k = ex ? 1 / ex : 0;
    R[i * 3] = r * k; R[i * 3 + 1] = g * k; R[i * 3 + 2] = b * k; X[i] = ex / S;
  }
  const sky = [Math.PI * bg[0], Math.PI * bg[1], Math.PI * bg[2]];
  for (let it = 0; it < 3; it++) {
    for (let i = 0; i < N; i++) for (let c = 0; c < 3; c++)
      B[i * 3 + c] = X[i] * R[i * 3 + c] * (Gd[i] * LE[c] * dim + E[i * 3 + c]) + (1 - X[i]) * sky[c];
    for (let i = 0; i < N; i++) {
      let r = 0, g = 0, b = 0; const row = i * N;
      for (let j = 0; j < N; j++) { const f = F[row + j]; if (f !== 0) { r += f * B[j * 3]; g += f * B[j * 3 + 1]; b += f * B[j * 3 + 2]; } }
      E[i * 3] = r + Fo[i] * sky[0]; E[i * 3 + 1] = g + Fo[i] * sky[1]; E[i * 3 + 2] = b + Fo[i] * sky[2];
    }
  }
  const out = new Uint16Array(AW * AH * 4);
  for (let i = 0; i < N; i++) { const t = texel[i] * 4; out[t] = toHalf(E[i * 3]); out[t + 1] = toHalf(E[i * 3 + 1]); out[t + 2] = toHalf(E[i * 3 + 2]); out[t + 3] = 15360; }
  return out;
}

self.onmessage = (ev) => {
  const m = ev.data;
  if (m.type === 'init') {
    P = m.patches; N = P.length / 7; M = m.open.length / 7; Gd = m.Gd; S = m.S; sm = m.samples; texel = m.texel; AW = m.AW; AH = m.AH; MAT = m.mat;
    E = new Float32Array(N * 3); B = new Float32Array(N * 3);
    const t0 = performance.now(); formFactors(m.open);
    self.postMessage({ type: 'ready', N, ms: performance.now() - t0 });
  } else if (m.type === 'solve') {
    const t0 = performance.now();
    if (m.reset) E.fill(0);
    let out = solve(m.time, m.modeA, m.dim);
    if (m.reset) { solve(m.time, m.modeA, m.dim); out = solve(m.time, m.modeA, m.dim); }
    self.postMessage({ type: 'atlas', data: out, id: m.id, ms: performance.now() - t0 }, [out.buffer]);
  }
};
