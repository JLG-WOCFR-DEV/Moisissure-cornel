# Moisissure × Cornell

Une moisissure procédurale qui pousse dans une boîte de Cornell, rendue **en temps réel dans le navigateur** avec Three.js (WebGPURenderer + TSL). Le champ de croissance vient d'un graphe Geometry Nodes dans Blender ; tout le reste (couleur, relief, duvet, gouttes, vrilles, rebond de lumière) est recalculé dans la page.

Trois plans, repris des rendus Cycles :

| Plan | Ce qui se passe |
|---|---|
| **B · envahit** | une boîte de Cornell classique (mur rouge, mur vert) se fait envahir par 3 espèces en ~13 jours |
| **A · construit** | il n'y a pas de boîte : la moisissure part du coin du fond à gauche et dessine la pièce en la colonisant |
| **Balade** | caméra 32 mm qui entre dans la boîte, longe les vrilles du mur rouge, survole le petit bloc |

Démo en ligne : **https://&lt;compte&gt;.github.io/Moisissure-cornel/** (GitHub Pages, reconstruite à chaque push sur `main` par `.github/workflows/pages.yml`). Miroir : https://claude.ai/artifact/A41ibcizvMe326Y2nRppHX

## Lancer

```sh
npm install
npm run dev          # http://localhost:8000, rebuild à chaque modification
npm run build        # → dist/ (à servir en HTTP : python3 -m http.server -d dist)
```

Il faut un navigateur avec WebGPU (Chrome/Edge 113+, Safari 26+, Firefox récent). Sans WebGPU, Three.js bascule sur WebGL 2 et l'indique en haut à gauche. `dist/` ne s'ouvre pas en `file://` (les données sont chargées par `fetch`).

Contrôles : boutons des trois plans, lecture/pause, timeline. **Caméra libre** : bouton, glisser à la souris, ou ZQSD/flèches (touches physiques : WASD en QWERTY), E/A pour monter/descendre, Maj pour aller plus vite.

## Structure

```
public/index.html        page et interface (HTML/CSS, aucun framework)
public/data/             données exportées de Blender (voir « Formats »)
src/main.js              scène, matériaux TSL, chargement, animation, interface
src/geo.js               géométrie analytique de la boîte, éclairement direct, découpe en patchs, palette
src/rad.worker.js        radiosité (Web Worker)
build.mjs                esbuild : app en ESM, worker en IIFE, copie des données
tools/export_from_blender.py   .blend → public/data/
tools/blender/moisissure_build.py  génère les .blend (graphe Geometry Nodes complet, matériaux, caméras)
tools/blender/balade_camera.py     ajoute la caméra « balade »
tools/blender/render_queue.py      file de rendus Cycles (GPU)
tools/screenshots.py     captures headless pour vérifier le rendu
```

## Comment ça marche

### 1. Le champ de croissance (Blender, une fois pour toutes)

La croissance n'est **pas une simulation pas à pas**. Dans Blender, le substrat (boîte + 2 blocs, remesh voxel 3 mm, ~216 000 sommets, triangulé à diagonales alternées) reçoit pour chaque sommet un **temps d'arrivée `T`** en jours :

- `Shortest Edge Paths` depuis les graines de chaque espèce, avec un coût d'arête = longueur × bruit log-normal × aléa par arête (percolation de premier passage, ce qui arrondit les fronts) ÷ humidité ;
- humidité = concavité (laplacien de position projeté sur la normale) + sol, floutée ;
- 3 espèces : `T = min(T₀, T₁, T₂)`, espèce = argmin, inhibition = proximité entre le premier et le second temps d'arrivée (bandes vides entre colonies).

La version A n'a qu'une graine (le coin du fond à gauche) ; la couleur suit alors le mur support.

### 2. Le temps (navigateur)

`âge = uTime − T` et `maturité g = clamp(âge / 4 j)`. Tout le reste en dérive, dans les shaders :

- **surface** : déplacement le long de la normale (dôme × bruit × front), palette et anneaux de croissance portés du matériau Blender, sporanges (Worley), micro-relief par dérivées écran. En A, `Discard` là où `âge < 0`. La normale lissée combine `−∇T` (précalculé par sommet) et la pente du bruit de hauteur ;
- **duvet** : brins instanciés en rubans orientés vers la caméra, densité filtrée par une valeur aléatoire fixe par brin (pas de scintillement quand le temps avance), largeur bornée au pixel avec alpha compensé ;
- **gouttes** : icosphères instanciées sur les colonies mûres ;
- **vrilles** : tubes le long des chemins `Edge Paths to Curves` exportés, révélés par l'âge.

Le scrub est donc gratuit : changer de jour ne coûte qu'un uniform.

### 3. La lumière

- **Direct** : facteur de forme du plafonnier (5×5 échantillons) calculé par sommet au chargement, avec ombres douces des deux blocs (intersection rayon/boîte orientée, analytique). L'occultation de chaque bloc est stockée à part : en A, elle n'apparaît que quand le bloc est construit.
- **Indirect** : radiosité sur ~1 800 patchs (5 murs + 10 faces de blocs), facteurs de forme précalculés avec visibilité, ouverture de la boîte comprise. Le worker relance 3 itérations de Jacobi à chaque avancée du temps, avec les albédos courants de la moisissure : le rebond coloré suit donc la colonisation, et en A la lumière fuit par les murs pas encore construits. Le résultat est écrit dans un atlas RGBA16F échantillonné par sommet.
- **Spéculaire** : reflet du plafonnier rectangulaire par point représentatif (pas de LTC), couche vernie sur les zones humides, sheen sur l'espèce verte.
- Tone mapping AgX, comme le rendu Blender.

### 4. Les caméras

`meta.json` contient, pour chaque plan, la matrice monde de la caméra Blender et le temps de la moisissure **pour chacune des 241 images** (24 i/s). L'app interpole entre images. Repère Blender conservé : Z en haut (`camera.up = (0, 0, 1)`).

## Formats

`public/data/meta.json` : `nv`, `nt` (sommets, triangles), `lo`/`hi` (boîte englobante pour la quantification), `TA_MAX`/`TB_MAX`, `lampT_B`, `tend_pts`, `tend_curves`, et `anims.{B,A,balade}` = `{ lens, sensor, fstop, frames: [[16 floats matrice colonne-major, temps_jours, distance_mise_au_point], …×241] }`.

`public/data/mesh.bin` (little-endian, à la suite) :

| Champ | Type | Taille | Décodage |
|---|---|---|---|
| position | uint16 | nv × 3 | `lo + q / 65535 × (hi − lo)` |
| T version A | uint16 | nv | `65535` = jamais atteint, sinon `q / 65534 × TA_MAX` |
| T version B | uint16 | nv | idem avec `TB_MAX` |
| espèce | uint8 | nv | 0 blanc, 1 rouge, 2 vert |
| mur | uint8 | nv | 0 blanc, 1 gauche (rouge), 2 droite (vert) |
| humidité | uint8 | nv | /255 |
| inhibition | uint8 | nv | /255 |
| zone plafonnier | uint8 | nv | /255 |
| indices | uint32 | nt × 3 | triangles |

`public/data/tendrils.bin` : positions uint16 (m × 3, même quantification), T uint16 (m, échelle `TB_MAX`), normales int8 (m × 3, /127), inhibition uint8 (m), zone plafonnier uint8 (m), longueurs des courbes uint16 (`tend_curves`).

## Régénérer les données

```sh
pip install bpy==5.2.3        # ou utiliser blender -b -P
python tools/blender/moisissure_build.py -- --mode A --out blend/Moisissure_A_construit.blend
python tools/blender/moisissure_build.py -- --mode B --out blend/Moisissure_B_envahit.blend
# version balade : ouvrir B, lancer tools/blender/balade_camera.py, enregistrer sous blend/Moisissure_B_balade.blend
python tools/export_from_blender.py blend/ public/data/
```

## Paramètres de débogage

- `?gl=1` force le repli WebGL 2.
- `?only=surface,lamp,hair,drops,tendrils` n'affiche que les couches listées.
- `window.__app` expose l'état (`st`), les uniforms (`U`), le renderer, la scène, la caméra et `shot(plan, image)` qui renvoie une capture PNG en data URL.

## Écarts connus avec Cycles

1. Pas de vrai SSS : le rouge est plus saturé et plus contrasté en gros plan.
2. Duvet moins fin qu'en Cycles (120 000 brins/m² par défaut contre 250 000 à 700 000).
3. Pas de profondeur de champ sur la balade.
4. Graines figées : le champ est exporté, pas recalculé dans le navigateur.

Pistes : Dijkstra dans un worker pour poser des graines au clic ; DOF ; SSS approximé (wrap + épaisseur) ; LOD du duvet selon la distance.
