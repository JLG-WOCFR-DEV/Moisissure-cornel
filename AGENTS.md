# Contexte pour les agents (Codex, Gemini, ChatGPT, Claude)

Lire d'abord `README.md` : il décrit l'architecture, les formats binaires et le pipeline Blender.

## L'essentiel en 6 points

1. **Pas de simulation pas à pas.** Chaque sommet porte un temps d'arrivée `T` (jours) calculé une fois dans Blender. Tout dérive de `âge = U.time − T` dans les shaders TSL. Ne pas introduire d'état qui dépend de l'image précédente : le scrub et la lecture arrière doivent rester gratuits.
2. **Three.js 0.187, `three/webgpu` + `three/tsl`.** Matériaux `MeshBasicNodeMaterial` avec `colorNode` / `positionNode` : l'éclairage est fait à la main (direct précalculé + radiosité + spéculaire), pas par les lumières Three.js. Vérifier l'API TSL de cette version avant d'utiliser un node.
3. **Repère Blender : Z en haut.** `camera.up = (0, 0, 1)`, la boîte va de x = −0,2775 à +0,2775, y = 0 (ouverture) à 0,555, z = 0 à 0,555 (mètres).
4. **Palette = matériau Blender.** `PAL` dans `src/geo.js` reprend les nodes RGB du cadre « PALETTE » de `tools/blender/moisissure_build.py`. Si on change une couleur, la changer aux deux endroits, et dans `albedo()` de `src/rad.worker.js` si elle touche l'albédo.
5. **Données.** `public/data/*.bin` sont générés par `tools/export_from_blender.py` ; ne pas les éditer à la main. Le format est documenté dans le README.
6. **Build.** `npm run build` (dist/ en .bin) ; `npm run build:artifact` renomme les données en .wasm pour l'hébergement des artefacts claude.ai, qui refuse l'extension .bin. Le nom est injecté via la constante `DATA_EXT`.

## Déploiement

Chaque push sur `main` déclenche `.github/workflows/pages.yml` : `npm ci`, `npm run build`, publication de `dist/` sur GitHub Pages. Les chemins de la page sont relatifs (le site est servi sous `/Moisissure-cornel/`) : ne pas introduire de chemin absolu commençant par `/`.

## Vérifier un changement

- `npm run dev` puis ouvrir http://localhost:8000 dans un navigateur WebGPU.
- Headless : un canvas WebGPU n'est pas capturable (images noires ou vides). Utiliser le repli WebGL 2 :
  `npm run build && Q='?gl=1' python3 tools/screenshots.py /tmp/shot B:150 A:144 balade:110`
  (playwright + Chrome ; ~2 min par image en SwiftShader). Comparer aux rendus Cycles de référence.
- Les i/s s'affichent en haut à gauche ; viser 60 i/s sur un Mac M-series avec le duvet « moyen ».

## Fichiers

- `src/main.js` : scène, matériaux (surface, duvet, gouttes, vrilles, plafonnier), chargement, caméras, interface.
- `src/geo.js` : cotes de la boîte, intersection rayon/bloc, éclairement direct du plafonnier, patchs de radiosité, palette.
- `src/rad.worker.js` : facteurs de forme et résolution de la radiosité, sortie atlas half-float.
- `tools/blender/` : générateur des scènes Blender (Geometry Nodes, matériaux, caméras, rendus Cycles).
