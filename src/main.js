import * as THREE from 'three/webgpu';
import {
  Fn, attribute, uniform, varying, texture, positionGeometry, normalGeometry, positionWorld, cameraPosition,
  mx_fractal_noise_float, mx_worley_noise_float, Discard, mix, smoothstep, float, vec3, vec4, dFdx, dFdy, fwidth,
  normalize, cross, dot, max, abs, sign, length, reflect, select, sin, cos, exp, pow,
} from 'three/tsl';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
// DATA_EXT est injecté par build.mjs : '.bin' par défaut, '.wasm' pour l'artefact claude.ai (qui refuse .bin)
/* global DATA_EXT */
import { H, BLOCKS, LAMP, LE, PAL, lampG, makeSurfaces, classify } from './geo.js';

const $ = (id) => document.getElementById(id);
const status = (t) => { $('load').textContent = t; };
const tick = () => new Promise((r) => setTimeout(r, 0));
function rng(seed) { let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

// ------------------------------------------------------------------------------------------------ uniforms
const U = {
  time: uniform(0), A: uniform(0), mat: uniform(4), thick: uniform(0.0045), b1: uniform(1), b2: uniform(1), dim: uniform(1),
  flen: uniform(0.006), frad: uniform(0.00005), px: uniform(0.0005), trad: uniform(0.0011),
};
const V3 = (a) => vec3(a[0], a[1], a[2]);
const LEc = V3(LE), lampC = vec3(0, 0.28, LAMP.z), lampHalf = vec3(0.065, 0.0525, 0);
const mr = (x, a, b, c = 0, d = 1) => smoothstep(a, b, x).mul(d - c).add(c);
const lin = (x, a, b) => x.sub(a).div(b - a).clamp(0, 1);
const byIndex = (i, c) => mix(mix(V3(c[0]), V3(c[1]), lin(i, 0.5, 0.6)), V3(c[2]), lin(i, 1.5, 1.6));
const nz01 = (p, oct) => mx_fractal_noise_float(p, oct, 2.0, 0.5).mul(0.35).add(0.5).clamp(0, 1);
const heightFn = (age, inh, lz, p) => {
  const g = age.div(U.mat).clamp(0, 1);
  const hvar = nz01(p.mul(70), 3).mul(1.2).add(0.4);
  return smoothstep(0, 1.5, age).mul(g.mul(0.6).add(0.4)).mul(hvar).mul(U.thick)
    .mul(inh.mul(0.9).oneMinus()).max(0).mul(lz.mul(0.92).oneMinus());
};
let atlasTex;
const indirect = (uv) => varying(texture(atlasTex, uv).level(0).rgb);
// reflet du plafonnier rectangulaire : point représentatif sur le rectangle, lobe de largeur alpha
const lampLobe = (P, R, alpha) => {
  const t = lampC.z.sub(P.z).div(R.z.max(1e-4));
  const hit = P.add(R.mul(t));
  const d = length(max(abs(hit.sub(lampC)).sub(lampHalf), 0).xy).div(t.max(1e-3));
  return exp(d.div(alpha).pow(2).negate()).mul(smoothstep(0.0, 0.05, R.z));
};

// ------------------------------------------------------------------------------------------------ surface
function surfaceMaterial() {
  const m = new THREE.MeshBasicNodeMaterial({ side: THREE.DoubleSide });
  const aT = attribute('aT', 'vec4'), aF = attribute('aF', 'vec4'), aG = attribute('aG', 'vec4');
  const pg = positionGeometry, n = normalGeometry;
  const T = mix(aT.y, aT.x, U.A), age = U.time.sub(T), g = age.div(U.mat).clamp(0, 1);
  const inh = aF.z.mul(U.A.oneMinus()), lz = aG.x, hum = aF.w, wall = aF.y, sp = mix(aF.x, aF.y, U.A);
  const h = heightFn(age, inh, lz, pg);
  m.positionNode = pg.add(n.mul(h));
  // normale lissée : pente de la hauteur = dh/dâge * (-grad T) + pente du bruit de hauteur
  const gT = mix(attribute('aGB', 'vec3'), attribute('aGA', 'vec3'), U.A);
  const dhda = heightFn(age.add(0.05), inh, lz, pg).sub(h).div(0.05);
  const t1 = normalize(cross(n, vec3(0.31, 0.52, 0.79))), t2 = cross(n, t1), eps = 0.0012;
  const gradH = gT.mul(dhda.negate()).mul(0.6)
    .add(t1.mul(heightFn(age, inh, lz, pg.add(t1.mul(eps))).sub(h).div(eps)))
    .add(t2.mul(heightFn(age, inh, lz, pg.add(t2.mul(eps))).sub(h).div(eps)));
  const vN = varying(normalize(n.sub(gradH)));
  const Ei = indirect(aT.zw);

  m.colorNode = Fn(() => {
    Discard(U.A.greaterThan(0.5).and(age.lessThan(0).or(lz.greaterThan(0.5))));
    const P = positionWorld, V = normalize(cameraPosition.sub(P)), Ng = normalize(n);
    const fp = length(fwidth(pg));
    // ---- couleur de base (même graphe que le matériau Substrat_Moisissure)
    const wallc = byIndex(wall, PAL.wall);
    const stained = mix(wallc, mix(wallc, V3(PAL.stain), 0.55), mr(age, -1.6, 0, 0, 0.38));
    const sub = mix(stained, V3(PAL.young), U.A);
    let pig = mix(byIndex(sp, PAL.mid), byIndex(sp, PAL.dark), mr(g, 0.3, 1));
    const fd = smoothstep(0.3, 0.9, fp.mul(700)).oneMinus();
    const dots = smoothstep(0.12, 0.22, mx_worley_noise_float(pg.mul(700))).oneMinus().mul(fd).add(fd.oneMinus().mul(0.03))
      .mul(mr(g, 0.55, 1)).mul(lin(sp, 0.5, 0.6).oneMinus());
    pig = mix(pig, V3(PAL.dots), dots.mul(0.85));
    const Td = nz01(pg.mul(40), 2).mul(0.9).add(T);
    const ring = sin(Td.mul(2 * Math.PI / 1.5)).mul(0.5).add(0.5);
    const ringf = ring.pow(3).mul(mr(age, 0.8, 2, 0, 0.14)).mul(mix(1.0, 0.3, U.A));
    let colony = mix(V3(PAL.young), pig, mr(age, 0.25, 1.9));
    colony = mix(colony, V3(PAL.ring), ringf);
    const cov = mr(age, 0, 0.18).mul(inh.mul(0.85).oneMinus());
    // le duvet fait de l'ombre à la surface et la voile d'un léger halo clair
    const splS = mix(mix(1.0, 0.65, lin(sp, 0.5, 0.6)), 0.35, lin(sp, 1.5, 1.6));
    const fz = cov.mul(g.mul(0.55).oneMinus()).mul(splS);
    const base = mix(mix(sub, colony, cov), byIndex(sp, PAL.hair), fz.mul(0.14)).mul(fz.mul(0.24).oneMinus());
    // ---- micro-relief (grain de spores), atténué quand il passe sous le pixel
    const fb = smoothstep(0.25, 0.8, fp.mul(1400)).oneMinus();
    const hgt = nz01(pg.mul(1400), 3).add(mx_worley_noise_float(pg.mul(2600)).oneMinus().mul(mr(g, 0.3, 1, 0, 0.8)))
      .mul(cov).mul(fb).mul(0.0004 * 0.55 * 0.4);
    const N0 = normalize(vN);
    const sx = dFdx(P), sy = dFdy(P), R1 = cross(sy, N0), R2 = cross(N0, sx), det = dot(sx, R1);
    const N = normalize(N0.mul(abs(det)).sub(R1.mul(dFdx(hgt)).add(R2.mul(dFdy(hgt))).mul(sign(det))));
    // ---- lumière : direct précalculé par sommet (ombres douces), indirect = radiosité recalculée en direct
    const Ld = normalize(lampC.sub(P));
    const ratio = dot(N, Ld).div(dot(Ng, Ld).max(0.08)).clamp(0, 3);
    const G = aG.y.sub(U.b1.mul(aG.z)).sub(U.b2.mul(aG.w)).max(0);
    const Ed = LEc.mul(U.dim).mul(G).mul(mix(1.0, ratio, cov.mul(0.3).oneMinus()));
    const E = Ed.add(Ei.mul(dot(N, Ng).mul(0.3).add(0.7)));
    const shadow = G.div(aG.y.max(1e-4)).clamp(0, 1);
    const NV = dot(N, V).clamp(0, 1), fres = float(0.04).add(float(0.96).mul(NV.oneMinus().pow(5)));
    const R = reflect(V.negate(), N);
    const rough = float(0.62).sub(cov.mul(0.12)), al = rough.mul(rough);
    const specBase = LEc.mul(U.dim).mul(G).mul(lampLobe(P, R, al)).mul(fres).div(al.mul(al).mul(4 * Math.PI));
    const coatW = hum.mul(cov).mul(g.mul(0.5).oneMinus());
    const specCoat = LEc.mul(U.dim).mul(lampLobe(P, R, 0.07)).mul(fres).mul(coatW).mul(shadow);
    const sheenW = cov.mul(mr(g, 0.25, 0.9)).mul(mix(0.45, 1.0, lin(sp, 1.5, 1.6)));
    const sheen = mix(pig, vec3(1), 0.5).mul(E).mul(sheenW).mul(NV.oneMinus().pow(2.5)).mul(0.9 / Math.PI);
    return vec4(base.mul(E).div(Math.PI).add(specBase).add(specCoat).add(sheen), 1);
  })();
  return m;
}

// ------------------------------------------------------------------------------------------------ duvet
function hairMaterial() {
  const m = new THREE.MeshBasicNodeMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide });
  const iA = attribute('iA', 'vec4'), iB = attribute('iB', 'vec4'), iC = attribute('iC', 'vec4'), iD = attribute('iD', 'vec4');
  const r1 = attribute('iR1', 'vec4'), r2 = attribute('iR2', 'vec4');
  const s = positionGeometry.x, side = positionGeometry.y;
  const root = iA.xyz, n = iB.xyz, T = mix(iA.w, iC.z, U.A), sp = mix(iB.w, iC.w, U.A);
  const inh = iC.x.mul(U.A.oneMinus()), lz = iC.y, age = U.time.sub(T), g = age.div(U.mat).clamp(0, 1);
  const h = heightFn(age, inh, lz, root);
  const dens = mr(age, 0, 0.35).mul(inh.oneMinus()).mul(g.mul(0.55).oneMinus()).mul(lz.oneMinus());
  const keep = r1.x.lessThan(dens);
  const spl = mix(mix(1.0, 0.65, lin(sp, 0.5, 0.6)), 0.35, lin(sp, 1.5, 1.6));
  const L = U.flen.mul(spl).mul(mix(0.25, 1.0, r1.y)).mul(mr(age, 0, 1.8, 0.08, 1));
  const dir = normalize(n.add(r2.xyz.sub(0.5).mul(1.5)));
  const bv = vec3(r1.z, r1.w, r2.w).sub(0.5).mul(0.6);
  const c = root.add(n.mul(h.mul(0.92))).add(dir.mul(L.mul(s))).add(bv.mul(s.mul(s).mul(L).mul(1.2)));
  const tan = normalize(dir.add(bv.mul(s.mul(2.4))));
  const toCam = cameraPosition.sub(c), sv = normalize(cross(tan, toCam));
  const wTrue = U.frad.mul(2).mul(s.mul(0.6).oneMinus()), wUse = max(wTrue, length(toCam).mul(U.px));
  m.positionNode = select(keep, c.add(sv.mul(side).mul(wUse).mul(0.5)), root);
  const Gd = iD.w.mul(s.mul(0.5).add(0.75));
  const E = LEc.mul(U.dim).mul(Gd).add(indirect(iD.xy));
  const alpha = varying(wTrue.div(wUse).mul(s.pow(4).mul(0.6).oneMinus()).mul(0.55).clamp(0, 1));
  m.colorNode = vec4(byIndex(varying(sp), PAL.hair).mul(varying(E)).mul(0.95 / Math.PI), 1);
  m.opacityNode = alpha;
  return m;
}

// ------------------------------------------------------------------------------------------------ gouttes
function dropMaterial() {
  const m = new THREE.MeshBasicNodeMaterial();
  const iA = attribute('iA', 'vec4'), iB = attribute('iB', 'vec4'), iC = attribute('iC', 'vec4'), iD = attribute('iD', 'vec4'), r1 = attribute('iR1', 'vec4');
  const q = positionGeometry, root = iA.xyz, n = iB.xyz, T = mix(iA.w, iC.z, U.A), sp = mix(iB.w, iC.w, U.A);
  const inh = iC.x.mul(U.A.oneMinus()), lz = iC.y, age = U.time.sub(T), g = age.div(U.mat).clamp(0, 1);
  const h = heightFn(age, inh, lz, root), xg = mr(g, 0.6, 1);
  const keep = xg.greaterThan(0.02).and(inh.lessThan(0.3)).and(lz.lessThan(0.05));
  const r = mix(0.00035, 0.0014, r1.x).mul(xg);
  const t1 = normalize(cross(n, vec3(0.31, 0.52, 0.79))), t2 = cross(n, t1);
  const off = t1.mul(q.x).add(t2.mul(q.y)).mul(r).add(n.mul(q.z.mul(r).mul(0.6)));
  m.positionNode = select(keep, root.add(n.mul(h.add(r.mul(0.5)))).add(off), root);
  const vN = varying(normalize(t1.mul(q.x).add(t2.mul(q.y)).add(n.mul(q.z.div(0.6)))));
  const E = varying(LEc.mul(U.dim).mul(iD.w).add(indirect(iD.xy)));
  const under = varying(mix(byIndex(sp, PAL.mid), byIndex(sp, PAL.dark), mr(g, 0.3, 1)));
  m.colorNode = Fn(() => {
    const P = positionWorld, V = normalize(cameraPosition.sub(P)), N = normalize(vN);
    const NV = dot(N, V).clamp(0, 1), fres = float(0.02).add(float(0.98).mul(NV.oneMinus().pow(5)));
    const R = reflect(V.negate(), N);
    const body = V3(PAL.drop).mul(under).mul(E).mul(0.3 / Math.PI).mul(NV.pow(2).mul(0.8).add(0.2));
    const refl = LEc.mul(U.dim).mul(lampLobe(P, R, 0.05)).add(E.mul(0.35 / Math.PI));
    return vec4(mix(body, refl, fres).add(LEc.mul(lampLobe(P, R, 0.05)).mul(0.03)), 1);
  })();
  return m;
}

// ------------------------------------------------------------------------------------------------ vrilles
function tendrilMaterial() {
  const m = new THREE.MeshBasicNodeMaterial();
  const ctr = positionGeometry, tan = attribute('aTan', 'vec3'), n = attribute('aNrm', 'vec3'), aX = attribute('aX', 'vec4'), aL = attribute('aL', 'vec4');
  const age = U.time.sub(aX.x);
  const h = heightFn(age, aX.y, aX.z, ctr);
  const radius = U.trad.mul(mr(age, 0.6, 8, 0.12, 1)).mul(smoothstep(0.6, 0.9, age));
  const b1 = normalize(cross(tan, n)), b2 = cross(tan, b1);
  const rd = b1.mul(cos(aX.w)).add(b2.mul(sin(aX.w)));
  m.positionNode = ctr.add(n.mul(h.add(radius.mul(0.55)))).add(rd.mul(radius));
  const vN = varying(rd), vAge = varying(age);
  const E0 = varying(LEc.mul(U.dim).mul(aL.w)), Ei = indirect(aL.xy);
  m.colorNode = Fn(() => {
    Discard(vAge.lessThan(0.6));
    const P = positionWorld, V = normalize(cameraPosition.sub(P)), N = normalize(vN);
    const col = mix(V3(PAL.tend[0]), V3(PAL.tend[1]), nz01(ctr.mul(300), 3));
    const Ld = normalize(lampC.sub(P));
    const E = E0.mul(dot(N, Ld).mul(0.5).add(0.6).clamp(0, 1.4)).add(Ei);
    const fres = float(0.04).add(float(0.96).mul(dot(N, V).clamp(0, 1).oneMinus().pow(5)));
    const spec = LEc.mul(U.dim).mul(lampLobe(P, reflect(V.negate(), N), 0.14)).mul(fres).mul(0.35);
    return vec4(col.mul(E).div(Math.PI).add(spec), 1);
  })();
  return m;
}

function lampMaterial() {
  const m = new THREE.MeshBasicNodeMaterial({ side: THREE.DoubleSide });
  const cover = uniform(0); m.userData.cover = cover;
  const patch = smoothstep(0, 0.08, nz01(positionGeometry.mul(60), 4).sub(cover.oneMinus()));
  m.colorNode = vec4(mix(LEc.mul(patch.mul(0.5).oneMinus()), V3(PAL.lampMold).mul(0.3), patch.mul(0.6)), 1);
  return m;
}

// ------------------------------------------------------------------------------------------------ données
async function loadData() {
  status('Chargement du champ de croissance…');
  const meta = await (await fetch('data/meta.json')).json();
  const buf = await (await fetch('data/mesh' + DATA_EXT)).arrayBuffer();
  const tbuf = await (await fetch('data/tendrils' + DATA_EXT)).arrayBuffer();
  const n = meta.nv, nt = meta.nt; let o = 0;
  const posQ = new Uint16Array(buf, 0, n * 3); o = n * 6;
  const TAq = new Uint16Array(buf, o, n); o += n * 2;
  const TBq = new Uint16Array(buf, o, n); o += n * 2;
  const u8 = (k) => new Uint8Array(buf, o + k * n, n);
  const species = u8(0), wall = u8(1), humid = u8(2), inhib = u8(3), lz = u8(4); o += n * 5;
  const index = new Uint32Array(buf.slice(o, o + nt * 12));
  const pos = new Float32Array(n * 3), TA = new Float32Array(n), TB = new Float32Array(n);
  const sc = [0, 1, 2].map((c) => (meta.hi[c] - meta.lo[c]) / 65535);
  for (let i = 0; i < n; i++) {
    for (let c = 0; c < 3; c++) pos[i * 3 + c] = meta.lo[c] + posQ[i * 3 + c] * sc[c];
    TA[i] = TAq[i] === 65535 ? 1e6 : TAq[i] / 65534 * meta.TA_MAX;
    TB[i] = TBq[i] === 65535 ? 1e6 : TBq[i] / 65534 * meta.TB_MAX;
  }
  return { meta, n, nt, pos, TA, TB, species, wall, humid, inhib, lz, index, tbuf };
}

function gradients(d, T, nrm) {
  const { n, nt, pos, index } = d, out = new Float32Array(n * 3), wsum = new Float32Array(n);
  for (let t = 0; t < nt; t++) {
    const a = index[t * 3], b = index[t * 3 + 1], c = index[t * 3 + 2], Ta = T[a], Tb = T[b], Tc = T[c];
    if (Ta > 1e5 || Tb > 1e5 || Tc > 1e5) continue;
    const ax = pos[a * 3], ay = pos[a * 3 + 1], az = pos[a * 3 + 2];
    const e1x = pos[b * 3] - ax, e1y = pos[b * 3 + 1] - ay, e1z = pos[b * 3 + 2] - az;
    const e2x = pos[c * 3] - ax, e2y = pos[c * 3 + 1] - ay, e2z = pos[c * 3 + 2] - az;
    const Nx = e1y * e2z - e1z * e2y, Ny = e1z * e2x - e1x * e2z, Nz = e1x * e2y - e1y * e2x, len = Math.hypot(Nx, Ny, Nz);
    if (len < 1e-14) continue;
    // grad = [(Tb-Ta) N x (a-c) + (Tc-Ta) N x (b-a)] / |N|^2, pondéré par l'aire (|N|)
    const p = Tb - Ta, q = Tc - Ta;
    const gx = (p * (-(Ny * e2z - Nz * e2y)) + q * (Ny * e1z - Nz * e1y)) / len;
    const gy = (p * (-(Nz * e2x - Nx * e2z)) + q * (Nz * e1x - Nx * e1z)) / len;
    const gz = (p * (-(Nx * e2y - Ny * e2x)) + q * (Nx * e1y - Ny * e1x)) / len;
    for (const v of [a, b, c]) { out[v * 3] += gx; out[v * 3 + 1] += gy; out[v * 3 + 2] += gz; wsum[v] += len; }
  }
  for (let i = 0; i < n; i++) {
    if (!wsum[i]) continue;
    let x = out[i * 3] / wsum[i], y = out[i * 3 + 1] / wsum[i], z = out[i * 3 + 2] / wsum[i];
    const m = Math.hypot(x, y, z), k = m > 120 ? 120 / m : 1;
    out[i * 3] = x * k; out[i * 3 + 1] = y * k; out[i * 3 + 2] = z * k;
  }
  return out;
}

// ------------------------------------------------------------------------------------------------ scène
async function main() {
  const canvas = $('c');
  const qs = new URLSearchParams(location.search);
  const renderer = new THREE.WebGPURenderer({ canvas, antialias: true, forceWebGL: qs.has('gl') });
  await renderer.init();
  renderer.toneMapping = THREE.AgXToneMapping; renderer.toneMappingExposure = 1.0;
  $('backend').textContent = renderer.backend.isWebGPUBackend ? 'WebGPU' : 'WebGL 2 (repli)';
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, 0.002, 6); camera.up.set(0, 0, 1);

  const d = await loadData(); const { meta, n } = d;
  status('Calcul de la lumière directe…'); await tick();
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(d.pos, 3));
  geo.setIndex(new THREE.BufferAttribute(d.index, 1));
  geo.computeVertexNormals();
  const nrm = geo.attributes.normal.array;
  { // les normales doivent regarder vers l'intérieur de la pièce
    let s = 0; for (let i = 0; i < n; i += 97) if (d.pos[i * 3 + 2] < 0.002) s += nrm[i * 3 + 2];
    if (s < 0) for (let i = 0; i < nrm.length; i++) nrm[i] = -nrm[i];
  }
  const { S, AW, AH } = makeSurfaces();
  const aT = new Float32Array(n * 4), aF = new Float32Array(n * 4), aG = new Float32Array(n * 4);
  const pid = new Int32Array(n), base = []; let NP = 0; for (const s of S) { base.push(NP); NP += s.nu * s.nv; }
  const g3 = [0, 0, 0], c4 = [0, 0, 0, 0], blockT = [[], []];
  for (let i = 0; i < n; i++) {
    const x = d.pos[i * 3], y = d.pos[i * 3 + 1], z = d.pos[i * 3 + 2], nx = nrm[i * 3], ny = nrm[i * 3 + 1], nz = nrm[i * 3 + 2];
    lampG(x, y, z, nx, ny, nz, g3); classify(S, AW, AH, x, y, z, nx, ny, nz, c4);
    aT[i * 4] = d.TA[i]; aT[i * 4 + 1] = d.TB[i]; aT[i * 4 + 2] = c4[0]; aT[i * 4 + 3] = c4[1];
    aF[i * 4] = d.species[i]; aF[i * 4 + 1] = d.wall[i]; aF[i * 4 + 2] = d.inhib[i] / 255; aF[i * 4 + 3] = d.humid[i] / 255;
    aG[i * 4] = d.lz[i] / 255; aG[i * 4 + 1] = g3[0]; aG[i * 4 + 2] = g3[1]; aG[i * 4 + 3] = g3[2];
    pid[i] = base[c4[2]] + c4[3];
    if (S[c4[2]].block >= 0 && d.TA[i] < 1e5) blockT[S[c4[2]].block].push(d.TA[i]);
  }
  blockT.forEach((a) => a.sort((p, q) => p - q));
  geo.setAttribute('aT', new THREE.BufferAttribute(aT, 4));
  geo.setAttribute('aF', new THREE.BufferAttribute(aF, 4));
  geo.setAttribute('aG', new THREE.BufferAttribute(aG, 4));
  geo.setAttribute('aGA', new THREE.BufferAttribute(gradients(d, d.TA, nrm), 3));
  geo.setAttribute('aGB', new THREE.BufferAttribute(gradients(d, d.TB, nrm), 3));

  // ---- atlas d'éclairement indirect + worker de radiosité
  atlasTex = new THREE.DataTexture(new Uint16Array(AW * AH * 4), AW, AH, THREE.RGBAFormat, THREE.HalfFloatType);
  atlasTex.magFilter = atlasTex.minFilter = THREE.LinearFilter; atlasTex.generateMipmaps = false; atlasTex.needsUpdate = true;
  status('Radiosité : facteurs de forme…'); await tick();
  const SN = 6, patches = new Float32Array(NP * 7), Gd = new Float32Array(NP), texel = new Int32Array(NP);
  S.forEach((s, k) => {
    for (let j = 0; j < s.nv; j++) for (let i = 0; i < s.nu; i++) {
      const p = base[k] + j * s.nu + i, a = (i + 0.5) / s.nu, b = (j + 0.5) / s.nv;
      const x = s.o[0] + s.u[0] * a + s.v[0] * b, y = s.o[1] + s.u[1] * a + s.v[1] * b, z = s.o[2] + s.u[2] * a + s.v[2] * b;
      patches.set([x, y, z, s.n[0], s.n[1], s.n[2], s.lu * s.lv / (s.nu * s.nv)], p * 7);
      lampG(x, y, z, s.n[0], s.n[1], s.n[2], g3); Gd[p] = Math.max(0, g3[0] - g3[1] - g3[2]);
      texel[p] = (s.ty + j) * AW + s.tx + i;
    }
  });
  const rnd = rng(7), cnt = new Int32Array(NP), sv = new Int32Array(NP * SN).fill(-1);
  for (let i = 0; i < n; i++) { const p = pid[i], c = cnt[p]++; if (c < SN) sv[p * SN + c] = i; else { const r = Math.floor(rnd() * (c + 1)); if (r < SN) sv[p * SN + r] = i; } }
  const samples = { TA: new Float32Array(NP * SN), TB: new Float32Array(NP * SN), sp: new Uint8Array(NP * SN), wall: new Uint8Array(NP * SN), inh: new Float32Array(NP * SN), lz: new Float32Array(NP * SN) };
  for (let p = 0; p < NP; p++) for (let k = 0; k < SN; k++) {
    let v = sv[p * SN + k]; if (v < 0) v = sv[p * SN + (cnt[p] ? k % cnt[p] : 0)];
    const o = p * SN + k;
    if (v < 0) { samples.TA[o] = samples.TB[o] = 1e6; continue; }
    samples.TA[o] = d.TA[v]; samples.TB[o] = d.TB[v]; samples.sp[o] = d.species[v]; samples.wall[o] = d.wall[v]; samples.inh[o] = d.inhib[v] / 255; samples.lz[o] = d.lz[v] / 255;
  }
  const NO = 8, open = new Float32Array(NO * NO * 7);
  for (let j = 0; j < NO; j++) for (let i = 0; i < NO; i++) open.set([-0.2775 + (i + 0.5) / NO * 0.555, 0, (j + 0.5) / NO * H, 0, 1, 0, 0.555 * H / (NO * NO)], (j * NO + i) * 7);
  const wsrc = await (await fetch('rad.js')).text();
  const worker = new Worker(URL.createObjectURL(new Blob([wsrc], { type: 'text/javascript' })));
  let radBusy = true, radId = 0, radDone = { time: -99, A: -1 };
  await new Promise((res) => {
    worker.onmessage = (ev) => {
      const m = ev.data;
      if (m.type === 'ready') { radBusy = false; res(); }
      else if (m.type === 'atlas') { atlasTex.image.data.set(m.data); atlasTex.needsUpdate = true; radBusy = false; app.radMs = m.ms; }
    };
    worker.postMessage({ type: 'init', patches, open, Gd, S: SN, samples, texel, AW, AH, mat: 4 });
  });

  // ---- échantillonnage de points sur la surface (duvet, gouttes)
  status('Duvet et gouttes…'); await tick();
  const cum = new Float32Array(d.nt); let area = 0;
  for (let t = 0; t < d.nt; t++) {
    const a = d.index[t * 3] * 3, b = d.index[t * 3 + 1] * 3, c = d.index[t * 3 + 2] * 3, p = d.pos;
    const e1x = p[b] - p[a], e1y = p[b + 1] - p[a + 1], e1z = p[b + 2] - p[a + 2], e2x = p[c] - p[a], e2y = p[c + 1] - p[a + 1], e2z = p[c + 2] - p[a + 2];
    area += 0.5 * Math.hypot(e1y * e2z - e1z * e2y, e1z * e2x - e1x * e2z, e1x * e2y - e1y * e2x); cum[t] = area;
  }
  function scatter(count, seed) {
    const r = rng(seed), iA = new Float32Array(count * 4), iB = new Float32Array(count * 4), iC = new Float32Array(count * 4), iD = new Float32Array(count * 4);
    const R1 = new Uint8Array(count * 4), R2 = new Uint8Array(count * 4);
    for (let k = 0; k < count; k++) {
      const x = r() * area; let lo = 0, hi = d.nt - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (cum[m] < x) lo = m + 1; else hi = m; }
      const v = [d.index[lo * 3], d.index[lo * 3 + 1], d.index[lo * 3 + 2]];
      const su = Math.sqrt(r()), u2 = r(), w = [1 - su, su * (1 - u2), su * u2];
      const top = v[w[0] > w[1] ? (w[0] > w[2] ? 0 : 2) : (w[1] > w[2] ? 1 : 2)];
      const I = (arr, st, off) => w[0] * arr[v[0] * st + off] + w[1] * arr[v[1] * st + off] + w[2] * arr[v[2] * st + off];
      const IT = (T) => (T[v[0]] > 1e5 || T[v[1]] > 1e5 || T[v[2]] > 1e5) ? 1e6 : w[0] * T[v[0]] + w[1] * T[v[1]] + w[2] * T[v[2]];
      let nx = I(nrm, 3, 0), ny = I(nrm, 3, 1), nz = I(nrm, 3, 2); const nl = Math.hypot(nx, ny, nz) || 1;
      iA.set([I(d.pos, 3, 0), I(d.pos, 3, 1), I(d.pos, 3, 2), IT(d.TB)], k * 4);
      iB.set([nx / nl, ny / nl, nz / nl, d.species[top]], k * 4);
      iC.set([I(aF, 4, 2), I(aG, 4, 0), IT(d.TA), d.wall[top]], k * 4);
      iD.set([aT[top * 4 + 2], aT[top * 4 + 3], I(aG, 4, 1), Math.max(0, I(aG, 4, 1) - I(aG, 4, 2) - I(aG, 4, 3))], k * 4);
      for (let c = 0; c < 4; c++) { R1[k * 4 + c] = r() * 256; R2[k * 4 + c] = r() * 256; }
    }
    return { iA, iB, iC, iD, R1, R2 };
  }
  function instanced(base, sc, count) {
    const g = new THREE.InstancedBufferGeometry(); g.index = base.index; g.setAttribute('position', base.attributes.position);
    for (const k of ['iA', 'iB', 'iC', 'iD']) g.setAttribute(k, new THREE.InstancedBufferAttribute(sc[k], 4));
    g.setAttribute('iR1', new THREE.InstancedBufferAttribute(sc.R1, 4, true)); g.setAttribute('iR2', new THREE.InstancedBufferAttribute(sc.R2, 4, true));
    g.instanceCount = count; return g;
  }
  const strip = new THREE.BufferGeometry();
  { const K = 4, p = [], ix = []; for (let i = 0; i <= K; i++) p.push(i / K, -1, 0, i / K, 1, 0); for (let i = 0; i < K; i++) { const a = i * 2; ix.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); }
    strip.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); strip.setIndex(ix); }
  const hairMat = hairMaterial(); let hair = null;
  function setHair(density) {
    if (hair) { scene.remove(hair); hair.geometry.dispose(); hair = null; }
    const count = Math.round(density * area); if (!count) return;
    hair = new THREE.Mesh(instanced(strip, scatter(count, 3), count), hairMat); hair.frustumCulled = false; hair.renderOrder = 2; scene.add(hair);
  }
  const dropCount = Math.round(2500 * area);
  const drops = new THREE.Mesh(instanced(new THREE.IcosahedronGeometry(1, 1), scatter(dropCount, 21), dropCount), dropMaterial()); drops.frustumCulled = false;

  // ---- vrilles : tubes le long des plus courts chemins exportés
  const m = meta.tend_pts, nc = meta.tend_curves, tb = d.tbuf; let o = 0;
  const tq = new Uint16Array(tb, 0, m * 3); o = m * 6; const tT = new Uint16Array(tb, o, m); o += m * 2;
  const tn = new Int8Array(tb, o, m * 3); o += m * 3; const ti = new Uint8Array(tb, o, m), tl = new Uint8Array(tb, o + m, m); o += m * 2;
  const tsz = new Uint16Array(tb.slice(o, o + nc * 2));
  const RN = 6, tp = [], tt = [], tnn = [], tx = [], tL = [], tix = []; let pi = 0, vi = 0;
  const sc3 = [0, 1, 2].map((c) => (meta.hi[c] - meta.lo[c]) / 65535), P3 = (i) => [0, 1, 2].map((c) => meta.lo[c] + tq[i * 3 + c] * sc3[c]);
  for (let c = 0; c < nc; c++) {
    const len = tsz[c];
    for (let k = 0; k < len; k++) {
      const i = pi + k, p = P3(i), a = P3(pi + Math.max(0, k - 1)), b = P3(pi + Math.min(len - 1, k + 1));
      let tg = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]; const l = Math.hypot(...tg) || 1; tg = tg.map((x) => x / l);
      const nn = [tn[i * 3] / 127, tn[i * 3 + 1] / 127, tn[i * 3 + 2] / 127];
      lampG(p[0], p[1], p[2], nn[0], nn[1], nn[2], g3); classify(S, AW, AH, p[0], p[1], p[2], nn[0], nn[1], nn[2], c4);
      const T = tT[i] === 65535 ? 1e6 : tT[i] / 65534 * meta.TB_MAX;
      for (let r = 0; r < RN; r++) { tp.push(...p); tt.push(...tg); tnn.push(...nn); tx.push(T, ti[i] / 255, tl[i] / 255, r / RN * 2 * Math.PI); tL.push(c4[0], c4[1], g3[0], Math.max(0, g3[0] - g3[1] - g3[2])); }
      if (k < len - 1) for (let r = 0; r < RN; r++) { const a0 = vi + r, a1 = vi + (r + 1) % RN, b0 = a0 + RN, b1 = a1 + RN; tix.push(a0, b0, a1, a1, b0, b1); }
      vi += RN;
    }
    pi += len;
  }
  const tgeo = new THREE.BufferGeometry();
  tgeo.setAttribute('position', new THREE.Float32BufferAttribute(tp, 3)); tgeo.setAttribute('aTan', new THREE.Float32BufferAttribute(tt, 3));
  tgeo.setAttribute('aNrm', new THREE.Float32BufferAttribute(tnn, 3)); tgeo.setAttribute('aX', new THREE.Float32BufferAttribute(tx, 4));
  tgeo.setAttribute('aL', new THREE.Float32BufferAttribute(tL, 4)); tgeo.setIndex(tix);
  const tendrils = new THREE.Mesh(tgeo, tendrilMaterial()); tendrils.frustumCulled = false;
  tendrils.material.side = THREE.DoubleSide;

  const surface = new THREE.Mesh(geo, surfaceMaterial()); surface.frustumCulled = false;
  const lampGeo = new THREE.BufferGeometry();
  lampGeo.setAttribute('position', new THREE.Float32BufferAttribute([LAMP.x0, LAMP.y0, LAMP.z, LAMP.x1, LAMP.y0, LAMP.z, LAMP.x1, LAMP.y1, LAMP.z, LAMP.x0, LAMP.y1, LAMP.z], 3));
  lampGeo.setIndex([0, 2, 1, 0, 3, 2]);
  const lamp = new THREE.Mesh(lampGeo, lampMaterial());
  const dbg = qs.get('only');
  const want = (k) => !dbg || dbg.split(',').includes(k);
  if (want('surface')) scene.add(surface); if (want('lamp')) scene.add(lamp); if (want('drops')) scene.add(drops); if (want('tendrils')) scene.add(tendrils);
  if (want('hair')) setHair(120000);
  if (dbg && dbg.includes('box')) scene.add(new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.2, 0.2), new THREE.MeshBasicNodeMaterial({ color: 0xff0000 })).translateY(0.28).translateZ(0.28));
  renderer.backend.device?.addEventListener('uncapturederror', (e) => console.error('GPU: ' + e.error.message));
  renderer.backend.device?.lost.then((i) => console.error('GPU LOST: ' + i.message));

  // ---- animations exportées de Blender (matrice caméra + temps par image)
  const anims = {};
  for (const [k, a] of Object.entries(meta.anims)) {
    const fr = a.frames.map((f) => { const M = new THREE.Matrix4().fromArray(f), p = new THREE.Vector3(), q = new THREE.Quaternion(), s = new THREE.Vector3(); M.decompose(p, q, s); return { p, q, t: f[16], foc: f[17] }; });
    anims[k] = { fr, half: Math.atan(a.sensor / 2 / a.lens), modeA: k === 'A' };
  }
  const controls = new OrbitControls(camera, canvas); controls.enableDamping = true; controls.minDistance = 0.03; controls.maxDistance = 2.5; controls.zoomSpeed = 0.6; controls.panSpeed = 0.6; controls.screenSpacePanning = true;
  const st = { anim: 'B', frame: 0, playing: true, free: false, hold: 0, half: 0.35 };
  const bgA = new THREE.Color().setRGB(...PAL.worldA.map((x) => x * 0.72)), bgB = new THREE.Color(0, 0, 0);
  const fwd = new THREE.Vector3();
  const setFree = (v) => {
    if (v && !st.free) {   // on repart de la vue du plan en cours, en visant le centre de ce qu'elle regarde
      camera.getWorldDirection(fwd); const c = new THREE.Vector3(0, 0.28, 0.25);
      controls.target.copy(camera.position).addScaledVector(fwd, Math.max(0.08, c.sub(camera.position).dot(fwd)));
    }
    st.free = v; $('free').setAttribute('aria-pressed', v); $('hint').hidden = !v;
  };
  controls.addEventListener('start', () => setFree(true));
  // déplacement au clavier : touches physiques (event.code), donc ZQSD en AZERTY et WASD en QWERTY
  const keys = new Set(), MOVE = { KeyW: [0, 0, 1], ArrowUp: [0, 0, 1], KeyS: [0, 0, -1], ArrowDown: [0, 0, -1], KeyA: [-1, 0, 0], ArrowLeft: [-1, 0, 0], KeyD: [1, 0, 0], ArrowRight: [1, 0, 0], KeyE: [0, 1, 0], KeyQ: [0, -1, 0] };
  canvas.tabIndex = 0;
  window.addEventListener('keydown', (e) => {
    if (!(e.code in MOVE) || e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    keys.add(e.code); setFree(true); e.preventDefault();
  });
  window.addEventListener('keyup', (e) => keys.delete(e.code));
  window.addEventListener('blur', () => keys.clear());
  const mv = new THREE.Vector3(), right = new THREE.Vector3(); let shift = false, tPrev = performance.now();
  window.addEventListener('keydown', (e) => { shift = e.shiftKey; }); window.addEventListener('keyup', (e) => { shift = e.shiftKey; });
  function fly() {
    const now = performance.now(), dt = Math.min(0.1, (now - tPrev) / 1000); tPrev = now;
    if (!keys.size) return;
    let x = 0, y = 0, z = 0; for (const k of keys) { x += MOVE[k][0]; y += MOVE[k][1]; z += MOVE[k][2]; }
    camera.getWorldDirection(fwd); right.crossVectors(fwd, camera.up).normalize();
    mv.set(0, 0, 0).addScaledVector(fwd, z).addScaledVector(right, x).addScaledVector(camera.up, y);
    if (mv.lengthSq() < 1e-9) return;
    mv.normalize().multiplyScalar(dt * (shift ? 0.6 : 0.2));
    camera.position.add(mv); controls.target.add(mv);
  }
  const fracBelow = (arr, t) => { let lo = 0, hi = arr.length; while (lo < hi) { const m2 = (lo + hi) >> 1; if (arr[m2] < t) lo = m2 + 1; else hi = m2; } return arr.length ? lo / arr.length : 1; };

  function apply() {
    const a = anims[st.anim], f = Math.min(240, Math.max(0, st.frame)), i0 = Math.floor(f), i1 = Math.min(240, i0 + 1), u = f - i0;
    const time = a.fr[i0].t + (a.fr[i1].t - a.fr[i0].t) * u;
    U.time.value = time; U.A.value = a.modeA ? 1 : 0; st.half = a.half;
    if (!st.free) { camera.position.lerpVectors(a.fr[i0].p, a.fr[i1].p, u); camera.quaternion.slerpQuaternions(a.fr[i0].q, a.fr[i1].q, u); }
    else { fly(); controls.update(); }
    const asp = canvas.clientWidth / Math.max(1, canvas.clientHeight);
    const halfV = asp >= 1 ? a.half : Math.atan(Math.tan(a.half) / asp);
    camera.fov = halfV * 360 / Math.PI; camera.aspect = asp; camera.updateProjectionMatrix();
    U.px.value = 2 * Math.tan(halfV) / Math.max(1, renderer.domElement.height);
    U.b1.value = a.modeA ? smooth01(fracBelow(blockT[0], time)) : 1; U.b2.value = a.modeA ? smooth01(fracBelow(blockT[1], time)) : 1;
    const cover = a.modeA ? 0 : Math.min(1, Math.max(0, (time - meta.lampT_B - 1) / 8));
    lamp.material.userData.cover.value = cover; U.dim.value = 1 - 0.5 * Math.min(1, Math.max(0, (cover - 0.3) / 0.5));
    scene.background = a.modeA ? bgA : bgB; tendrils.visible = !a.modeA;
    if (!radBusy && (radDone.A !== U.A.value || Math.abs(radDone.time - time) > 0.015)) {
      const reset = radDone.A !== U.A.value || Math.abs(radDone.time - time) > 1.5;
      radBusy = true; radDone = { time, A: U.A.value };
      worker.postMessage({ type: 'solve', time, modeA: a.modeA, dim: U.dim.value, reset, id: ++radId });
    }
    $('seek').value = f; $('day').textContent = 'jour ' + time.toFixed(1).replace('.', ',');
  }
  const smooth01 = (x) => x * x * (3 - 2 * x);

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2)); renderer.setSize(w, h, false);
  }
  window.addEventListener('resize', resize); resize();

  // ---- interface
  const setAnim = (k) => { st.anim = k; st.frame = 0; st.hold = 0; st.playing = true; sync(); };
  const sync = () => { document.querySelectorAll('[data-anim]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.anim === st.anim)); $('play').textContent = st.playing ? 'Pause' : 'Lecture'; };
  document.querySelectorAll('[data-anim]').forEach((b) => b.addEventListener('click', () => setAnim(b.dataset.anim)));
  $('play').addEventListener('click', () => { st.playing = !st.playing; if (st.playing && st.frame >= 240) st.frame = 0; sync(); });
  $('seek').addEventListener('input', (e) => { st.frame = +e.target.value; st.playing = false; sync(); });
  $('free').addEventListener('click', () => setFree(!st.free));
  $('fuzz').addEventListener('change', (e) => setHair(+e.target.value));
  sync();

  let last = performance.now(), frames = 0, acc = 0;
  const app = window.__app = { st, U, anims, renderer, scene, cam: camera, setAnim, radMs: 0, fps: 0, async shot(anim, frame, free) { st.anim = anim; st.frame = frame; st.playing = false; st.free = !!free; sync(); apply(); await new Promise((r) => setTimeout(r, 500)); apply(); await new Promise((r) => setTimeout(r, 300)); apply(); renderer.render(scene, camera); return canvas.toDataURL('image/png'); } };
  apply();
  $('load').hidden = true; $('ui').hidden = false;
  renderer.setAnimationLoop(() => {
    const now = performance.now(), dt = Math.min(0.1, (now - last) / 1000); last = now;
    if (st.playing) {
      if (st.frame >= 240) { st.hold += dt; if (st.hold > 1.5) { st.frame = 0; st.hold = 0; } }
      else st.frame = Math.min(240, st.frame + dt * 24);
    }
    apply(); renderer.render(scene, camera);
    frames++; acc += dt; if (acc > 0.5) { app.fps = frames / acc; $('fps').textContent = Math.round(app.fps) + ' i/s'; frames = 0; acc = 0; }
  });
}

main().catch((e) => { console.error(e); status('Erreur : ' + (e && e.message ? e.message : e)); });
