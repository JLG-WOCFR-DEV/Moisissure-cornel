<!-- readme-explicatif-fr -->

# Moisissure Cornell · De Blender au navigateur

Observer la progression d’une moisissure procédurale dans une boîte de Cornell et explorer la scène en temps réel.

*Version documentée sur la branche `main`, révision `4daaf6a7`.*

![Boîte de Cornell et colonie dans le rendu temps réel du navigateur.](docs/readme/01-apercu.webp)

*Boîte de Cornell et colonie dans le rendu temps réel du navigateur.* [Source](https://github.com/JLG-WOCFR-DEV/Moisissure-cornel/blob/4daaf6a7719b52a06b607bc97d1c2bed119b4b6f/public/index.html)

## L’idée centrale

Blender génère le champ qui pilote la croissance. Le navigateur interprète ce champ, reconstruit l’apparence, puis assemble relief, fibres, gouttes et éclairage.

## Suivre le code

- [`tools/blender/moisissure_build.py`](https://github.com/JLG-WOCFR-DEV/Moisissure-cornel/blob/4daaf6a7719b52a06b607bc97d1c2bed119b4b6f/tools/blender/moisissure_build.py)
- [`tools/export_from_blender.py`](https://github.com/JLG-WOCFR-DEV/Moisissure-cornel/blob/4daaf6a7719b52a06b607bc97d1c2bed119b4b6f/tools/export_from_blender.py)
- [`src/main.js`](https://github.com/JLG-WOCFR-DEV/Moisissure-cornel/blob/4daaf6a7719b52a06b607bc97d1c2bed119b4b6f/src/main.js)
- [`src/rad.worker.js`](https://github.com/JLG-WOCFR-DEV/Moisissure-cornel/blob/4daaf6a7719b52a06b607bc97d1c2bed119b4b6f/src/rad.worker.js)

## Stack technique

Blender Geometry Nodes, Python pour l’export, Three.js WebGPU, TSL, JavaScript et Worker de radiosité.

## À quel moment Blender intervient-il ?

| Moment | Responsabilité |
| --- | --- |
| Construction du graphe | Les Geometry Nodes produisent le champ spatial et temporel de croissance. |
| Export | Le script Blender prépare les données qui peuvent être consommées dans le navigateur. |
| Lecture | Three.js et TSL reconstruisent l’apparence de la colonie à l’instant courant, avec des contributions de relief, duvet et gouttes. |
| Éclairage indirect | Le Worker de radiosité prépare les rebonds utilisés dans la scène web. |

L’intérêt de la boîte de Cornell est d’isoler une scène simple. La couleur des parois rend le rebond de lumière plus facilement perceptible dans les zones proches des murs et des objets.

## Essayer

Se placer sur un même plan, arrêter la lecture à deux moments et examiner les bords de la colonie. Changer ensuite de vue pour distinguer relief, textures et rebonds lumineux.

Installer les dépendances verrouillées et lancer le serveur de développement.

```sh
npm ci
npm run dev
```

## Pour aller plus loin

- [Guide d’origine](README-GUIDE.md)
- [Tutoriel Nodevember de yapitw, modèle éditorial](https://github.com/yapitw/nodevember/blob/main/2026/day02-furniture-v3-corner/tutorial/README.md)
