"""Ajoute à la scène ouverte la caméra « balade » (10 s) : caméra + cible animées, mise au point sur la cible.
Usage : ouvrez Moisissure_B_envahit.blend, onglet Scripting > Text > Open > ce fichier > ▶ Run Script.
(Le fichier Moisissure_B_balade.blend contient déjà le résultat.)
Pour changer le trajet : modifiez la liste KEYS (image, position caméra, point visé), en mètres.
"""
import bpy, os


# (frame, position caméra, point visé)  — repère : X droite, Y profondeur (ouverture en Y=0), Z haut, en mètres
KEYS = [
    (0,   (0.00, -0.55, 0.28), (0.00, 0.30, 0.25)),    # plan d'ensemble, devant la boîte
    (60,  (-0.05, 0.06, 0.17), (-0.2775, 0.12, 0.10)), # entrée, on vise le bas du mur rouge
    (110, (-0.19, 0.15, 0.085), (-0.2775, 0.20, 0.06)),# gros plan : vrilles et gouttes sur le mur rouge
    (150, (0.12, 0.02, 0.26), (0.09, 0.21, 0.15)),     # au-dessus du petit bloc, regard vers le fond
    (200, (0.14, 0.33, 0.34), (0.2775, 0.42, 0.43)),   # montée vers la colonie verte
    (240, (0.215, 0.395, 0.415), (0.2775, 0.43, 0.44)),# très près du centre mûr de la colonie
]
TIME_KEYS = [(0, 8.5), (240, 11.0)]   # la moisissure continue de pousser pendant le plan (jours)


def _mod_input(mod, prefix):
    ident = next(i.identifier for i in mod.node_group.interface.items_tree
                 if getattr(i, "in_out", None) == "INPUT" and i.name.startswith(prefix))
    return getattr(mod.properties.inputs, ident)


def setup_balade(sc, duvet=120000.0):
    coll = sc.collection
    tgt = bpy.data.objects.new("Balade_cible", None)
    tgt.empty_display_type = "SPHERE"; tgt.empty_display_size = 0.01
    coll.objects.link(tgt)
    cd = bpy.data.cameras.new("Cam_Balade")
    cd.lens = 32; cd.sensor_width = 36; cd.clip_start = 0.002; cd.clip_end = 10
    cd.dof.use_dof = True; cd.dof.focus_object = tgt; cd.dof.aperture_fstop = 7.0
    cam = bpy.data.objects.new("Cam_Balade", cd)
    coll.objects.link(cam)
    tr = cam.constraints.new("TRACK_TO"); tr.target = tgt
    tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"
    for f, p, t in KEYS:
        cam.location = p; cam.keyframe_insert("location", frame=f)
        tgt.location = t; tgt.keyframe_insert("location", frame=f)
    sc.camera = cam
    ob = next(o for o in sc.objects if o.type == "CURVES" and "Moisissure" in o.modifiers)
    mod = ob.modifiers["Moisissure"]
    tin = _mod_input(mod, "Temps manuel")
    for f, v in TIME_KEYS:
        tin.value = v; tin.keyframe_insert("value", frame=f)
    _mod_input(mod, "Duvet densité").value = duvet
    ob.update_tag()
    sc.frame_start, sc.frame_end, sc.frame_step = 0, 240, 1
    sc.render.fps = 24
    # pas de flou de bougé : il force plusieurs évaluations du node group par image (x20 sur le temps de rendu)
    sc.render.use_motion_blur = False
    return cam, tgt



if __name__ == "__main__":
    sc = bpy.context.scene
    setup_balade(sc)
    sc.render.filepath = "//renders/balade_jpg/f_"     # séquence JPEG : un plantage GPU ne perd que l'image en cours
    im = sc.render.image_settings
    if hasattr(im, "media_type"):
        im.media_type = "IMAGE"
    im.file_format = "JPEG"; im.quality = 94
    sc.render.use_overwrite = False                    # relancer le rendu reprend là où il s'est arrêté
    sc.cycles.samples = 48
    print("[balade] caméra ajoutée : Cam_Balade (active). Render > Render Animation pour lancer.")
