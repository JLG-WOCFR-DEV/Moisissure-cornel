// Build : bundle l'app (ESM) et le worker de radiosité (IIFE) dans dist/, copie la page et les données.
//   node build.mjs            → dist/ (données en .bin)
//   node build.mjs --serve    → dist/ + serveur local avec rebuild à chaque modification (http://localhost:8000)
//   node build.mjs --artifact → dist/ avec les données renommées en .wasm (l'hébergement des artefacts claude.ai refuse .bin)
import * as esbuild from 'esbuild';
import { cpSync, mkdirSync, rmSync, readdirSync } from 'node:fs';

const serve = process.argv.includes('--serve');
const artifact = process.argv.includes('--artifact');
const ext = artifact ? '.wasm' : '.bin';

rmSync('dist', { recursive: true, force: true });
mkdirSync('dist/data', { recursive: true });
cpSync('public/index.html', 'dist/index.html');
for (const f of readdirSync('public/data')) {
  cpSync(`public/data/${f}`, `dist/data/${f.replace(/\.bin$/, ext)}`);
}

const common = { bundle: true, minify: !serve, target: 'es2022', logLevel: 'info', sourcemap: serve };
const app = { ...common, entryPoints: ['src/main.js'], format: 'esm', outfile: 'dist/app.js', define: { DATA_EXT: JSON.stringify(ext) } };
const worker = { ...common, entryPoints: ['src/rad.worker.js'], format: 'iife', outfile: 'dist/rad.js' };

if (serve) {
  const [ca, cw] = await Promise.all([esbuild.context(app), esbuild.context(worker)]);
  await Promise.all([ca.watch(), cw.watch()]);
  const { port } = await ca.serve({ servedir: 'dist', port: 8000 });
  console.log(`→ http://localhost:${port}`);
} else {
  await Promise.all([esbuild.build(app), esbuild.build(worker)]);
}
