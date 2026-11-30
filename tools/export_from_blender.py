"""Exporte depuis les .blend le champ de croissance, les vrilles et les 3 trajets caméra vers public/data/.

Usage (Blender en module Python, `pip install bpy==5.2.3`, ou `blender -b -P`) :
    python tools/export_from_blender.py <dossier_des_blend> public/data/
Le dossier doit contenir Moisissure_A_construit.blend, Moisissure_B_envahit.blend, Moisissure_B_balade.blend
(générés par tools/blender/moisissure_build.py + balade_camera.py).
"""
import bpy, numpy as np, json, sys, os
args = [a for a in sys.argv[sys.argv.index("--") + 1:]] if "--" in sys.argv else sys.argv[1:]
PK = os.path.join(os.path.abspath(args[0] if args else "."), "")
OUT = os.path.join(os.path.abspath(args[1] if len(args) > 1 else "public/data"), "")
os.makedirs(OUT, exist_ok=True)

def mod_of():
    mo = bpy.data.objects["Moisissure"]; return mo, mo.modifiers["Moisissure"]

def ident(mod, prefix):
    return next(i.identifier for i in mod.node_group.interface.items_tree
                if getattr(i, "in_out", None) == "INPUT" and i.name.startswith(prefix))

def setin(mo, mod, prefix, val):
    getattr(mod.properties.inputs, ident(mod, prefix)).value = val; mo.update_tag()

def getin(mod, prefix):
    return getattr(mod.properties.inputs, ident(mod, prefix)).value

def attr(me, name, n, kind="f"):
    a = me.attributes[name]
    if kind == "v":
        arr = np.zeros(n * 3, np.float32); a.data.foreach_get("vector", arr); return arr.reshape(-1, 3)
    arr = np.zeros(n, np.int32 if kind == "i" else np.float32); a.data.foreach_get("value", arr); return arr

def fields(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    mo, mod = mod_of(); sc = bpy.context.scene
    setin(mo, mod, "Mode B", True); setin(mo, mod, "Temps manuel", 0.0)
    dg = bpy.context.evaluated_depsgraph_get(); dg.update()
    gs = mo.evaluated_get(dg).evaluated_geometry(); me = gs.mesh
    n = len(me.vertices)
    sub = attr(me, "is_sub", n) > 0.5
    pos = np.zeros(n * 3, np.float32); me.vertices.foreach_get("co", pos); pos = pos.reshape(-1, 3)
    nt = len(me.polygons)
    ltot = np.zeros(nt, np.int32); me.polygons.foreach_get("loop_total", ltot)
    lst = np.zeros(nt, np.int32); me.polygons.foreach_get("loop_start", lst)
    lv = np.zeros(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", lv)
    tri = lst[ltot == 3]
    idx = np.stack([lv[tri], lv[tri + 1], lv[tri + 2]], 1)
    idx = idx[sub[idx].all(axis=1)]
    ns = int(sub.sum()); print("n", n, "ns", ns, "first non-sub", np.flatnonzero(~sub)[:5], "tris", len(idx))
    used = np.zeros(n, bool); used[idx.ravel()] = True; print("sub unused", int((sub & ~used).sum()))
    remap = np.cumsum(sub) - 1
    idx = remap[idx]
    d = {k: attr(me, k, n)[sub] for k in ("T", "species", "humid", "inhib", "lz", "wall", "ringamt")}
    d["pos"] = pos[sub]; d["idx"] = idx
    print(path, ns, len(idx), {k: (float(v.min()), float(v.max())) for k, v in d.items() if k not in ("pos", "idx")})
    return d, mo, mod

def tendrils(mo, mod):
    t = mod.node_group
    c2m = next(n for n in t.nodes if n.bl_idname == "GeometryNodeCurveToMesh")
    trc = c2m.inputs["Curve"].links[0].from_node
    tlift = trc.inputs["Curve"].links[0].from_node
    tsp = tlift.inputs["Geometry"].links[0].from_node
    out = next(n for n in t.nodes if n.bl_idname == "NodeGroupOutput")
    for l in list(out.inputs[0].links): t.links.remove(l)
    t.links.new(tsp.outputs[0], out.inputs[0])
    setin(mo, mod, "Temps manuel", 1.0e5)
    dg = bpy.context.evaluated_depsgraph_get(); dg.update()
    obe = mo.evaluated_get(dg); gs = obe.evaluated_geometry(); cv = gs.curves
    npnt = len(cv.points); nc = len(cv.curves)
    p = np.zeros(npnt * 3, np.float32); cv.attributes["position"].data.foreach_get("vector", p)
    T = attr(cv, "T", npnt); nrm = attr(cv, "nrm", npnt, "v"); inh = attr(cv, "inhib", npnt); lz = attr(cv, "lz", npnt)
    sizes = np.array([c.points_length for c in cv.curves], np.int32)
    print("tendrils", nc, npnt, T.min(), T.max())
    return p.reshape(-1, 3), T, nrm, inh, lz, sizes

def cams(path, camname, tag):
    bpy.ops.wm.open_mainfile(filepath=path)
    mo, mod = mod_of(); sc = bpy.context.scene
    cam = bpy.data.objects[camname]; sc.camera = cam
    mod.show_viewport = False; mod.show_render = False   # pas besoin d'évaluer les nodes pour lire caméra et temps
    rate = getin(mod, "Jours par seconde"); frames = []
    for f in range(0, 241):
        sc.frame_set(f); dg = bpy.context.evaluated_depsgraph_get()
        ce = cam.evaluated_get(dg); M = ce.matrix_world
        tm = getin(mod, "Temps manuel")
        time = tm if tm >= 0 else max(f / sc.render.fps * rate, 0.0)
        foc = 0.0
        if ce.data.dof.use_dof:
            fo = ce.data.dof.focus_object
            foc = (fo.evaluated_get(dg).matrix_world.translation - M.translation).length if fo else ce.data.dof.focus_distance
        frames.append([x for r in M.transposed() for x in r] + [time, foc])
    cd = cam.data
    print(tag, cd.lens, cd.sensor_width, frames[0][16], frames[-1][16])
    return {"lens": cd.lens, "sensor": cd.sensor_width, "fstop": cd.dof.aperture_fstop if cd.dof.use_dof else 0, "frames": frames}

A, moA, modA = fields(PK + "Moisissure_A_construit.blend")
B, moB, modB = fields(PK + "Moisissure_B_envahit.blend")
assert A["pos"].shape == B["pos"].shape and np.abs(A["pos"] - B["pos"]).max() < 1e-6 and (A["idx"] == B["idx"]).all()
tp, tT, tn, ti, tl, tsz = tendrils(moB, modB)

pos = B["pos"]; lo = pos.min(0); hi = pos.max(0)
q = np.round((pos - lo) / (hi - lo) * 65535).astype(np.uint16)
def qT(T, mx):
    return np.where(T > 1e5, 65535, np.clip(np.round(T / mx * 65534), 0, 65534)).astype(np.uint16)
TA_MAX = float(A["T"][A["T"] < 1e5].max()) * 1.001; TB_MAX = float(B["T"][B["T"] < 1e5].max()) * 1.001
u8 = lambda a, s=255.0: np.clip(np.round(a * s), 0, 255).astype(np.uint8)
n = len(pos)
blob = [q.tobytes(), qT(A["T"], TA_MAX).tobytes(), qT(B["T"], TB_MAX).tobytes(),
        u8(B["species"], 1).tobytes(), u8(B["wall"], 1).tobytes(), u8(B["humid"]).tobytes(),
        u8(B["inhib"]).tobytes(), u8(B["lz"]).tobytes(), B["idx"].astype(np.uint32).tobytes()]
open(OUT + "mesh.bin", "wb").write(b"".join(blob))
tq = np.round((tp - lo) / (hi - lo) * 65535).clip(0, 65535).astype(np.uint16)
tblob = [tq.tobytes(), qT(tT, TB_MAX).tobytes(), np.round(tn / np.linalg.norm(tn, axis=1, keepdims=True).clip(1e-6) * 127).astype(np.int8).tobytes(),
         u8(ti).tobytes(), u8(tl).tobytes(), tsz.astype(np.uint16).tobytes()]
open(OUT + "tendrils.bin", "wb").write(b"".join(tblob))
lzm = B["lz"] > 0.5
meta = {"nv": n, "nt": int(len(B["idx"])), "lo": lo.tolist(), "hi": hi.tolist(), "TA_MAX": TA_MAX, "TB_MAX": TB_MAX,
        "lampT_B": float(B["T"][lzm].mean()), "lampT_A": float(A["T"][A["lz"] > 0.5].mean()),
        "tend_pts": int(len(tp)), "tend_curves": int(len(tsz)),
        "humidA_eq_B": float(np.abs(A["humid"] - B["humid"]).max()), "wallA_eq": float(np.abs(A["wall"] - B["wall"]).max()),
        "anims": {"B": cams(PK + "Moisissure_B_envahit.blend", "Cam_Cornell", "B"),
                  "A": cams(PK + "Moisissure_A_construit.blend", "Cam_Cornell", "A"),
                  "balade": cams(PK + "Moisissure_B_balade.blend", "Cam_Balade", "balade")}}
for a in meta["anims"].values():
    a["frames"] = [[round(x, 6) for x in fr] for fr in a["frames"]]
json.dump(meta, open(OUT + "meta.json", "w"), separators=(",", ":"))
print({k: v for k, v in meta.items() if k != "anims"})
