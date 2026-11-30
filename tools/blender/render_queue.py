"""File de rendus GPU (Metal) enchaînés : vidéo B, vidéo A, plan macro B.
Ouvrez un des .blend du dossier, puis dans l'onglet Scripting > Text > Open, ouvrez ce fichier et cliquez sur ▶ (Run Script).
Chaque job ajoute (append) la scène depuis le .blend, sans toucher au fichier ouvert.
Annuler un rendu (Échap dans la fenêtre de rendu) arrête la file.
"""
import bpy, os

# Dossier des .blend : par défaut celui du fichier ouvert. Sinon, écrivez le chemin à la main.
ROOT = os.path.dirname(bpy.data.filepath) or os.path.expanduser("~/Moisissure")
JOBS = [
    dict(src="Moisissure_B_envahit.blend", scene="File_B", kind="video", camera="Cam_Cornell",
         res=1080, samples=64, out="renders/B_envahit_"),
    dict(src="Moisissure_A_construit.blend", scene="File_A", kind="video", camera="Cam_Cornell",
         res=1080, samples=64, out="renders/A_construit_"),
    dict(src="Moisissure_B_envahit.blend", scene="File_B", kind="still", camera="Cam_Macro",
         res=1440, samples=256, frame=130, duvet=700000.0, out="renders/B_macro_f130.png"),
    dict(src="Moisissure_A_construit.blend", scene="File_A", kind="still", camera="Cam_Macro",
         res=1440, samples=256, frame=60, duvet=700000.0, out="renders/A_macro_f060.png"),
]
FPS = 24


def gpu():
    """Active le premier GPU disponible : Metal (Mac), OptiX/CUDA (NVIDIA), HIP (AMD), oneAPI (Intel)."""
    cp = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
        try:
            cp.compute_device_type = kind
        except TypeError:
            continue
        try:
            cp.refresh_devices()
        except AttributeError:
            cp.get_devices()
        devs = [d for d in cp.devices if d.type == kind]
        if devs:
            for d in cp.devices:
                d.use = d.type == kind
            print("[render_queue] GPU :", kind, [d.name for d in devs])
            return True
    print("[render_queue] aucun GPU trouvé : rendu sur le CPU (beaucoup plus lent)")
    return False


def get_scene(src, name):
    path = os.path.join(ROOT, src)
    # Blender refuse d'ajouter depuis le fichier ouvert : on prend alors sa scène directement
    if bpy.data.filepath and os.path.exists(path) and os.path.samefile(path, bpy.data.filepath):
        return bpy.data.scenes.get("Scene") or bpy.context.scene
    sc = bpy.data.scenes.get(name)
    if sc is None:
        with bpy.data.libraries.load(os.path.join(ROOT, src), link=False) as (data_from, data_to):
            data_to.scenes = ["Scene"]
        sc = data_to.scenes[0]
        sc.name = name
    return sc


def set_input(sc, prefix, value):
    ob = next(o for o in sc.objects if o.type == "CURVES" and "Moisissure" in o.modifiers)
    mod = ob.modifiers["Moisissure"]
    ident = next(i.identifier for i in mod.node_group.interface.items_tree
                 if getattr(i, "in_out", None) == "INPUT" and i.name.startswith(prefix))
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props.inputs, ident):
        getattr(props.inputs, ident).value = value
    else:
        mod[ident] = value
    ob.update_tag()


def configure(job):
    sc = get_scene(job["src"], job["scene"])
    # les noms reçoivent un suffixe .001 quand deux scènes ajoutées partagent des noms d'objets
    sc.camera = next(o for o in sc.objects if o.type == "CAMERA" and o.name.split(".")[0] == job["camera"])
    sc.cycles.device = "GPU" if HAS_GPU else "CPU"
    sc.cycles.samples = job["samples"]
    sc.cycles.use_denoising = True
    sc.render.resolution_x = sc.render.resolution_y = job["res"]
    sc.render.resolution_percentage = 100
    im = sc.render.image_settings
    out = os.path.join(ROOT, job["out"])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    sc.render.filepath = out
    if job["kind"] == "video":
        sc.frame_start, sc.frame_end, sc.frame_step = 0, 240, 1
        sc.render.fps = FPS
        if hasattr(im, "media_type"):
            im.media_type = "VIDEO"
        im.file_format = "FFMPEG"
        ff = sc.render.ffmpeg
        ff.format = "MPEG4"; ff.codec = "H264"
        ff.constant_rate_factor = "HIGH"; ff.ffmpeg_preset = "REALTIME"
    else:
        if hasattr(im, "media_type"):
            im.media_type = "IMAGE"
        im.file_format = "PNG"
        sc.frame_set(job["frame"])
        if "duvet" in job:
            set_input(sc, "Duvet densité", job["duvet"])
    return sc


def launch(job):
    sc = configure(job)
    win = bpy.context.window_manager.windows[0]
    win.scene = sc
    with bpy.context.temp_override(window=win):
        bpy.ops.render.render("INVOKE_DEFAULT", animation=(job["kind"] == "video"),
                              write_still=(job["kind"] == "still"))
    print(f"[render_queue] lancé : {job['scene']} {job['kind']} -> {job['out']}")


_queue = list(JOBS)


def _next():
    if _queue:
        launch(_queue.pop(0))
    else:
        _cleanup()
        print("[render_queue] terminé")
    return None  # timer one-shot


def _on_complete(*_):
    bpy.app.timers.register(_next, first_interval=3.0)


def _on_cancel(*_):
    _queue.clear(); _cleanup()
    print("[render_queue] annulé")


def _cleanup():
    for lst, fn in ((bpy.app.handlers.render_complete, "_on_complete"), (bpy.app.handlers.render_cancel, "_on_cancel")):
        for h in list(lst):
            if getattr(h, "__name__", "") == fn:
                lst.remove(h)


_cleanup()
HAS_GPU = gpu()
bpy.app.handlers.render_complete.append(_on_complete)
bpy.app.handlers.render_cancel.append(_on_cancel)
_next()
