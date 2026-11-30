"""
Moisissure x Cornell box — générateur de scène procédurale (Blender 5.2+).

Usage (terminal) :
    blender -b -P moisissure_build.py -- --mode A --out Moisissure_A_construit.blend
    blender -b -P moisissure_build.py -- --mode B --out Moisissure_B_envahit.blend
Ou dans Blender : onglet Scripting > ouvrir ce fichier > Run Script (construit la version B dans la scène courante
après l'avoir vidée ; changer MODE_DEFAULT ci-dessous).

Architecture (node group "Moisissure", modificateur sur l'objet "Substrat") :
  1. Substrat : boîte 555 mm + 2 blocs, remesh voxel connecté (la moisissure passe du sol aux blocs).
  2. Champ de croissance déterministe : 3 espèces (blanc / rouge / vert), Shortest Edge Paths depuis des
     graines (empties dans les collections Graines_*), coût d'arête = longueur x bruit / humidité.
     -> T (jour d'arrivée), age = Temps - T, g = maturité, species, inhib (lignes entre espèces), next.
  3. Couches : surface (A = faces supprimées là où age<0 ; B = murs Cornell conservés), relief,
     duvet (hair curves, distribution stable), gouttelettes d'exsudat, vrilles (B, Edge Paths to Curves),
     plafonnier colonisé (B).
  4. Shaders : colonie SSS + sheen + coat + anneaux, Principled Hair, exsudat, vrilles.
Tout est piloté par l'input "Temps (jours)" du modificateur, keyframé sur la timeline : scrubbable, sans bake.
"""
import bpy, bmesh, math, sys
from mathutils import Vector, Matrix

MODE_DEFAULT = "B"

# --------------------------------------------------------------------------------------------
# Dimensions Cornell (m) — X droite, Y profondeur (ouverture en Y=0), Z haut
W, D, H = 0.555, 0.555, 0.555
HX = W / 2
SLAB = 0.012
VOXEL = 0.003

C_WHITE = (0.73, 0.73, 0.70, 1)
C_RED = (0.63, 0.065, 0.05, 1)
C_GREEN = (0.14, 0.45, 0.091, 1)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opts = {"mode": MODE_DEFAULT, "out": None}
    i = 0
    while i < len(argv):
        if argv[i] == "--mode": opts["mode"] = argv[i + 1].upper(); i += 2
        elif argv[i] == "--out": opts["out"] = argv[i + 1]; i += 2
        else: i += 1
    return opts


def reset_scene():
    for ob in list(bpy.data.objects): bpy.data.objects.remove(ob, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.node_groups, bpy.data.cameras,
                 bpy.data.lights, bpy.data.curves, bpy.data.worlds):
        for d in list(coll): coll.remove(d)
    for c in list(bpy.data.collections): bpy.data.collections.remove(c)


# --------------------------------------------------------------------------------------------
# 1. SUBSTRAT
def add_box(bm, xmin, xmax, ymin, ymax, zmin, zmax, rot_z=0.0):
    res = bmesh.ops.create_cube(bm, size=1.0)
    verts = res["verts"]
    sx, sy, sz = xmax - xmin, ymax - ymin, zmax - zmin
    cx, cy, cz = (xmin + xmax) / 2, (ymin + ymax) / 2, (zmin + zmax) / 2
    M = Matrix.Translation((cx, cy, cz)) @ Matrix.Rotation(rot_z, 4, "Z") @ Matrix.Diagonal((sx, sy, sz, 1))
    bmesh.ops.transform(bm, matrix=M, verts=verts)


def build_substrate():
    bm = bmesh.new()
    s = SLAB
    add_box(bm, -HX - s, HX + s, 0, D + s, -s, 0)          # sol
    add_box(bm, -HX - s, HX + s, 0, D + s, H, H + s)        # plafond
    add_box(bm, -HX - s, HX + s, D, D + s, -s, H + s)       # fond
    add_box(bm, -HX - s, -HX, 0, D + s, -s, H + s)          # gauche (rouge)
    add_box(bm, HX, HX + s, 0, D + s, -s, H + s)            # droite (vert)
    # blocs Cornell (enfoncés de 2 mm dans le sol pour fusionner au remesh)
    b = 0.165
    add_box(bm, 0.095 - b / 2, 0.095 + b / 2, 0.175 - b / 2, 0.175 + b / 2, -0.002, 0.165, math.radians(-17))
    add_box(bm, -0.095 - b / 2, -0.095 + b / 2, 0.375 - b / 2, 0.375 + b / 2, -0.002, 0.330, math.radians(17))
    me = bpy.data.meshes.new("Substrat_src")
    bm.to_mesh(me); bm.free()
    src = bpy.data.objects.new("Substrat_src", me)
    bpy.context.scene.collection.objects.link(src)
    rm = src.modifiers.new("Remesh", "REMESH")
    rm.mode = "VOXEL"; rm.voxel_size = VOXEL; rm.adaptivity = 0.0
    dg = bpy.context.evaluated_depsgraph_get()
    me2 = bpy.data.meshes.new_from_object(src.evaluated_get(dg))
    bpy.data.objects.remove(src, do_unlink=True); bpy.data.meshes.remove(me)

    # ne garder que l'intérieur de la boîte
    bm = bmesh.new(); bm.from_mesh(me2)
    bm.normal_update()
    e = 0.004
    kill = []
    for f in bm.faces:
        c = f.calc_center_median(); n = f.normal
        inside = (-HX - e <= c.x <= HX + e) and (-0.001 <= c.y <= D + e) and (-e <= c.z <= H + e)
        front_rim = c.y < 0.006 and n.y < -0.5
        if not inside or front_rim: kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context="FACES")
    # triangulation à diagonales alternées : 8 directions de propagation au lieu de 4
    # (sur une grille de quads, Shortest Edge Paths donne des colonies en losange)
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="ALTERNATE")
    # garder le plus gros îlot connecté
    bm.verts.ensure_lookup_table()
    seen = set(); islands = []
    for v in bm.verts:
        if v.index in seen: continue
        stack = [v]; isl = []; seen.add(v.index)
        while stack:
            x = stack.pop(); isl.append(x)
            for ed in x.link_edges:
                o = ed.other_vert(x)
                if o.index not in seen: seen.add(o.index); stack.append(o)
        islands.append(isl)
    islands.sort(key=len, reverse=True)
    for isl in islands[1:]:
        bmesh.ops.delete(bm, geom=isl, context="VERTS")
    bm.to_mesh(me2); bm.free()
    me2.name = "Substrat"
    for p in me2.polygons: p.use_smooth = True

    # attribut "wall" : 0 blanc, 1 rouge (gauche), 2 vert (droite)
    att = me2.attributes.new("wall", "FLOAT", "POINT")
    for i, v in enumerate(me2.vertices):
        n = v.normal; co = v.co
        w = 0.0
        if co.x < -HX + 0.006 and n.x > 0.5: w = 1.0
        elif co.x > HX - 0.006 and n.x < -0.5: w = 2.0
        att.data[i].value = w
    ob = bpy.data.objects.new("Substrat", me2)
    bpy.context.scene.collection.objects.link(ob)
    print(f"[substrat] {len(me2.vertices)} sommets, {len(me2.polygons)} faces, îlots={len(islands)}")
    return ob


# --------------------------------------------------------------------------------------------
# Helpers node trees
class NT:
    def __init__(self, tree):
        self.t = tree; self.x = 0
        self.section = "main"; self.order = []; self.members = {}

    def sec(self, name):
        """Les nodes créés ensuite vont dans ce cadre (Frame) une fois la mise en page faite."""
        self.section = name
        if name not in self.order: self.order.append(name)

    def node(self, typ, ins=None, **props):
        n = self.t.nodes.new(typ)
        self.members.setdefault(self.section, []).append(n)
        for k, v in props.items(): setattr(n, k, v)
        if ins:
            for k, v in ins.items(): self.set(n, k, v)
        return n

    @staticmethod
    def sock(coll, key):
        if isinstance(key, int): return coll[key]
        for s in coll:
            if s.identifier == key: return s
        for s in coll:
            if s.name == key and s.enabled: return s
        for s in coll:
            if s.name == key: return s
        raise KeyError(key)

    def set(self, n, key, v):
        s = self.sock(n.inputs, key)
        if isinstance(v, bpy.types.NodeSocket): self.t.links.new(v, s)
        elif isinstance(v, bpy.types.Node): self.t.links.new(v.outputs[0], s)
        else: s.default_value = v

    def link(self, a, b): self.t.links.new(a, b)

    def rgb(self, label, color):
        """Node « RGB » nommé : c'est là qu'on change une couleur sans fouiller le graphe."""
        n = self.node("ShaderNodeRGB"); n.label = label; n.name = label
        n.outputs[0].default_value = color
        return n.outputs[0]

    # raccourcis math
    def m(self, op, a, b=None, c=None, clamp=False):
        n = self.node("ShaderNodeMath", operation=op, use_clamp=clamp)
        for i, v in enumerate((a, b, c)):
            if v is not None: self.set(n, i, v)
        return n.outputs[0]

    def v(self, op, a, b=None, scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        if a is not None: self.set(n, 0, a)
        if b is not None: self.set(n, 1, b)
        if scale is not None: self.set(n, 3, scale)
        return n.outputs[1] if op in ("DOT_PRODUCT", "LENGTH", "DISTANCE") else n.outputs[0]

    def mr(self, val, a, b, c=0.0, d=1.0, smooth=True, clamp=True):
        n = self.node("ShaderNodeMapRange", data_type="FLOAT", clamp=clamp,
                      interpolation_type="SMOOTHSTEP" if smooth else "LINEAR")
        for i, x in enumerate((val, a, b, c, d)): self.set(n, i, x)
        return n.outputs[0]

    def mix_col(self, f, a, b):
        n = self.node("ShaderNodeMix", data_type="RGBA")
        self.set(n, "Factor_Float", f); self.set(n, "A_Color", a); self.set(n, "B_Color", b)
        return self.sock(n.outputs, "Result_Color")


class GN(NT):
    def named(self, name, dtype="FLOAT"):
        return self.node("GeometryNodeInputNamedAttribute", data_type=dtype, ins={"Name": name}).outputs[0]

    def store(self, geo, name, val, dtype="FLOAT", domain="POINT", sel=None):
        n = self.node("GeometryNodeStoreNamedAttribute", data_type=dtype, domain=domain)
        self.set(n, "Geometry", geo); self.set(n, "Name", name); self.set(n, "Value", val)
        if sel is not None: self.set(n, "Selection", sel)
        return n.outputs[0]

    def cmp(self, op, a, b):
        n = self.node("FunctionNodeCompare", data_type="FLOAT", operation=op)
        self.set(n, "A", a); self.set(n, "B", b); return n.outputs[0]

    def switch(self, typ, cond, f, t):
        n = self.node("GeometryNodeSwitch", input_type=typ)
        for i, x in enumerate((cond, f, t)):
            if x is not None: self.set(n, i, x)
        return n.outputs[0]

    def boolop(self, op, a, b=None):
        n = self.node("FunctionNodeBooleanMath", operation=op)
        self.set(n, 0, a)
        if b is not None: self.set(n, 1, b)
        return n.outputs[0]

    def noise(self, vec, scale, detail=4.0, rough=0.55):
        n = self.node("ShaderNodeTexNoise", noise_dimensions="3D")
        self.set(n, "Vector", vec); self.set(n, "Scale", scale); self.set(n, "Detail", detail)
        self.set(n, "Roughness", rough)
        return n

    def rand(self, a=0.0, b=1.0, seed=0, dtype="FLOAT", ID=None):
        n = self.node("FunctionNodeRandomValue", data_type=dtype)
        if dtype == "BOOLEAN":
            self.set(n, "Probability", a)
        else:
            self.set(n, "Min", a); self.set(n, "Max", b)
        self.set(n, "Seed", seed)
        if ID is not None: self.set(n, "ID", ID)
        return n.outputs[0]


def _est_h(n):
    vis = [x for x in list(n.inputs) + list(n.outputs) if x.enabled and not x.hide]
    return 60 + 24 * len(vis) + (60 if n.bl_idname.startswith("ShaderNodeTex") else 0)


def layout_tree(nt, frames=True, col_w=300, gap=40):
    """Mise en page automatique : un cadre par section, colonnes = profondeur dans le graphe."""
    tree = nt.t
    y0 = 0.0
    for name in (nt.order or ["main"]):
        nodes = [n for n in nt.members.get(name, []) if n.name in tree.nodes]
        if not nodes: continue
        S = set(nodes); depth = {n: 0 for n in nodes}
        for _ in range(len(nodes)):
            ch = False
            for l in tree.links:
                a_, b_ = l.from_node, l.to_node
                if a_ in S and b_ in S and depth[b_] < depth[a_] + 1:
                    depth[b_] = depth[a_] + 1; ch = True
            if not ch: break
        cols = {}
        for n in nodes: cols.setdefault(depth[n], []).append(n)
        frame = None
        if frames:
            frame = tree.nodes.new("NodeFrame"); frame.label = name; frame.label_size = 32
            frame.shrink = True
            frame.use_custom_color = True; frame.color = (0.16, 0.17, 0.19)
        hmax = 0.0
        for d, col in cols.items():
            y = y0
            for n in col:
                if frame is not None: n.parent = frame
                loc = (d * col_w, y)
                if hasattr(n, "location_absolute"): n.location_absolute = loc
                else: n.location = loc
                y -= _est_h(n) + gap
            hmax = max(hmax, y0 - y)
        y0 -= hmax + 220


def iface(tree, name, stype, default=None, mn=None, mx=None, in_out="INPUT", desc=""):
    s = tree.interface.new_socket(name, in_out=in_out, socket_type=stype, description=desc)
    if default is not None: s.default_value = default
    if mn is not None: s.min_value = mn
    if mx is not None: s.max_value = mx
    return s


# --------------------------------------------------------------------------------------------
# 2-3. NODE GROUP
def build_node_group(mats, colls, light_obj):
    t = bpy.data.node_groups.new("Moisissure", "GeometryNodeTree")
    t.is_modifier = True
    P = {}
    iface(t, "Geometry", "NodeSocketGeometry")
    iface(t, "Geometry", "NodeSocketGeometry", in_out="OUTPUT")
    P["mode"] = iface(t, "Mode B : envahit", "NodeSocketBool", default=True,
                      desc="Décoché = version A (la moisissure construit la boîte)")
    P["time"] = iface(t, "Temps manuel (j)", "NodeSocketFloat", -1.0, -1.0, 200.0,
                      desc="-1 = suit la timeline (Jours par seconde). Sinon fige le temps à cette valeur")
    P["rate"] = iface(t, "Jours par seconde", "NodeSocketFloat", 1.3, 0.0, 100.0)
    P["c0"] = iface(t, "Graines blanc", "NodeSocketCollection")
    P["c1"] = iface(t, "Graines rouge", "NodeSocketCollection")
    P["c2"] = iface(t, "Graines vert", "NodeSocketCollection")
    P["sp0"] = iface(t, "Vitesse blanc (m/j)", "NodeSocketFloat", 0.042, 0.0001, 1.0)
    P["sp1"] = iface(t, "Vitesse rouge (m/j)", "NodeSocketFloat", 0.060, 0.0001, 1.0)
    P["sp2"] = iface(t, "Vitesse vert (m/j)", "NodeSocketFloat", 0.072, 0.0001, 1.0)
    P["d0"] = iface(t, "Retard blanc (j)", "NodeSocketFloat", 1.0, 0.0, 100.0)
    P["d1"] = iface(t, "Retard rouge (j)", "NodeSocketFloat", 0.0, 0.0, 100.0)
    P["d2"] = iface(t, "Retard vert (j)", "NodeSocketFloat", 0.0, 0.0, 100.0)
    P["wallsp"] = iface(t, "Couleur par mur", "NodeSocketBool", default=False,
                        desc="L'espèce (couleur) suit le mur support : rouge à gauche, vert à droite, blanc ailleurs")
    P["seedr"] = iface(t, "Rayon graine (m)", "NodeSocketFloat", 0.006, 0.001, 0.1)
    P["mat"] = iface(t, "Maturation (j)", "NodeSocketFloat", 4.0, 0.1, 50.0)
    P["namp"] = iface(t, "Bruit front", "NodeSocketFloat", 0.55, 0.0, 1.0)
    P["nsc"] = iface(t, "Échelle bruit front", "NodeSocketFloat", 9.0, 0.1, 200.0)
    P["hum"] = iface(t, "Force humidité", "NodeSocketFloat", 2.5, 0.0, 20.0)
    P["inhw"] = iface(t, "Largeur inhibition (j)", "NodeSocketFloat", 0.35, 0.0, 10.0)
    P["thick"] = iface(t, "Épaisseur colonie (m)", "NodeSocketFloat", 0.0045, 0.0, 0.05)
    P["fden"] = iface(t, "Duvet densité (/m²)", "NodeSocketFloat", 250000.0, 0.0, 1e7)
    P["flen"] = iface(t, "Duvet longueur (m)", "NodeSocketFloat", 0.006, 0.0, 0.05)
    P["frad"] = iface(t, "Duvet rayon (m)", "NodeSocketFloat", 0.00005, 0.0, 0.001)
    P["xden"] = iface(t, "Exsudat densité (/m²)", "NodeSocketFloat", 2500.0, 0.0, 1e6)
    P["tprob"] = iface(t, "Vrilles probabilité", "NodeSocketFloat", 0.0007, 0.0, 0.05)
    P["trad"] = iface(t, "Vrilles rayon (m)", "NodeSocketFloat", 0.0011, 0.0, 0.02)
    P["light"] = iface(t, "Plafonnier", "NodeSocketObject")
    P["src"] = iface(t, "Substrat", "NodeSocketObject",
                     desc="Maillage support (boîte remeshée). Peut être remplacé par n'importe quel maillage")

    g = GN(t)
    gins = {}

    def I(k):
        # un Group Input par cadre : le graphe reste lisible (pas de fils qui traversent tout)
        if g.section not in gins:
            gins[g.section] = g.node("NodeGroupInput")
        return g.sock(gins[g.section].outputs, P[k].identifier)

    POS = lambda: g.node("GeometryNodeInputPosition").outputs[0]
    NRMV = lambda: g.node("GeometryNodeInputNormal").outputs[0]
    AGE = lambda: g.named("age")
    G_ = lambda: g.named("g")
    INH = lambda: g.named("inhib")
    NRM = lambda: g.named("nrm", "FLOAT_VECTOR")
    LZ = lambda: g.named("lz")

    g.sec("1 · Substrat (objet source)")
    srcinfo = g.node("GeometryNodeObjectInfo", transform_space="RELATIVE"); g.set(srcinfo, "Object", I("src"))
    geo = g.sock(srcinfo.outputs, "Geometry")

    g.sec("2 · Humidité : coins concaves + sol")
    # ---- humidité : concavité (Laplacien de la position projeté sur la normale) + sol, - près du plafonnier
    blur_p = g.node("GeometryNodeBlurAttribute", data_type="FLOAT_VECTOR", ins={"Iterations": 6})
    g.set(blur_p, 0, POS())
    lap = g.v("SUBTRACT", blur_p.outputs[0], POS())
    concav = g.v("DOT_PRODUCT", lap, NRMV())
    concav01 = g.mr(concav, 0.0, 0.0012, 0.0, 1.0)
    floor = g.mr(g.node("ShaderNodeSeparateXYZ", ins={"Vector": NRMV()}).outputs[2], 0.6, 0.95, 0.0, 0.35)
    hraw = g.m("ADD", concav01, floor)
    blur_h = g.node("GeometryNodeBlurAttribute", data_type="FLOAT", ins={"Iterations": 40})
    g.set(blur_h, 0, hraw)
    hum = g.m("MULTIPLY", blur_h.outputs[0], 1.6, clamp=True)
    geo = g.store(geo, "humid", hum)
    geo = g.store(geo, "nrm", NRMV(), dtype="FLOAT_VECTOR")
    g.sec("3 · Zone du plafonnier")
    # zone du plafonnier : la moisissure y reste mince (B) ou laisse un trou (A)
    loi = g.node("GeometryNodeObjectInfo", transform_space="RELATIVE"); g.set(loi, "Object", I("light"))
    lprox = g.node("GeometryNodeProximity", target_element="FACES"); g.set(lprox, "Geometry", g.sock(loi.outputs, "Geometry"))
    lz = g.mr(g.sock(lprox.outputs, "Distance"), 0.003, 0.009, 1.0, 0.0)
    geo = g.store(geo, "lz", g.switch("FLOAT", g.sock(lprox.outputs, "Is Valid"), 0.0, lz))

    g.sec("4 · Coût des arêtes : bruit × humidité × aléa")
    # ---- coût d'arête
    ev = g.node("GeometryNodeInputMeshEdgeVertices")
    elen = g.v("DISTANCE", g.sock(ev.outputs, "Position 1"), g.sock(ev.outputs, "Position 2"))
    nz = g.noise(POS(), I("nsc"), 5.0, 0.6)
    nzc = g.m("SUBTRACT", nz.outputs[0], 0.5)
    mult = g.m("POWER", 4.0, g.m("MULTIPLY", g.m("MULTIPLY", nzc, 4.0), I("namp")))  # 4^(±2*amp) log-normal
    humf = g.m("MULTIPLY_ADD", g.named("humid"), I("hum"), 0.35)
    # poids i.i.d. par arête (percolation de premier passage) : arrondit le front et casse l'anisotropie
    ejit = g.rand(0.45, 1.55, seed=5)
    cost = g.m("DIVIDE", g.m("MULTIPLY", g.m("MULTIPLY", elen, mult), ejit), humf)

    g.sec("5 · Trois espèces : Shortest Edge Paths depuis les graines")
    # ---- 3 espèces
    Tk = []; Nk = []
    for k in range(3):
        ci = g.node("GeometryNodeCollectionInfo", transform_space="RELATIVE")
        g.set(ci, "Collection", I(f"c{k}")); g.set(ci, "Separate Children", True)
        pts = g.node("GeometryNodeInstancesToPoints"); g.set(pts, "Instances", ci.outputs[0])
        prox = g.node("GeometryNodeProximity", target_element="POINTS")
        g.set(prox, "Geometry", pts.outputs[0])
        dist = g.sock(prox.outputs, "Distance"); valid = g.sock(prox.outputs, "Is Valid")
        end = g.boolop("AND", g.cmp("LESS_THAN", dist, I("seedr")), valid)
        sep = g.node("GeometryNodeInputShortestEdgePaths")
        g.set(sep, "End Vertex", end); g.set(sep, "Edge Cost", cost)
        cap = g.node("GeometryNodeCaptureAttribute", domain="POINT")
        cap.capture_items.new("FLOAT", "cost"); cap.capture_items.new("BOOLEAN", "end")
        cap.capture_items.new("INT", "nxt")
        g.set(cap, "Geometry", geo)
        g.set(cap, "Value", g.sock(sep.outputs, "Total Cost"))
        g.set(cap, "Value_1", end)
        g.set(cap, "Value_2", g.sock(sep.outputs, "Next Vertex Index"))
        geo = cap.outputs[0]
        c_cost = g.sock(cap.outputs, "Attribute"); c_end = g.sock(cap.outputs, "Attribute_1")
        c_nxt = g.sock(cap.outputs, "Attribute_2")
        reach = g.boolop("OR", c_end, g.cmp("GREATER_THAN", c_cost, 0.0))
        Tval = g.m("ADD", I(f"d{k}"), g.m("DIVIDE", c_cost, I(f"sp{k}")))
        T = g.switch("FLOAT", reach, 1.0e6, Tval)
        geo = g.store(geo, f"T{k}", T)
        geo = g.store(geo, f"N{k}", c_nxt, dtype="INT")
        Tk.append(g.named(f"T{k}")); Nk.append(g.named(f"N{k}", "INT"))

    g.sec("6 · Temps d'arrivée T, espèce, inhibition")
    a, b, c = Tk
    mn01 = g.m("MINIMUM", a, b); mx01 = g.m("MAXIMUM", a, b)
    Tmin = g.m("MINIMUM", mn01, c)
    Tmed = g.m("MAXIMUM", mn01, g.m("MINIMUM", mx01, c))
    sp01 = g.switch("FLOAT", g.cmp("LESS_THAN", b, a), 0.0, 1.0)
    species = g.switch("FLOAT", g.cmp("LESS_THAN", c, mn01), sp01, 2.0)
    inhib = g.m("SUBTRACT", 1.0, g.mr(g.m("SUBTRACT", Tmed, Tmin), 0.0, I("inhw")))
    geo = g.store(geo, "T", Tmin)
    geo = g.store(geo, "species_win", species)
    geo = g.store(geo, "inhib", g.switch("FLOAT", I("wallsp"), inhib, 0.0))
    isw = g.node("GeometryNodeIndexSwitch", data_type="INT")
    isw.index_switch_items.new()
    g.set(isw, 0, g.node("FunctionNodeFloatToInt", rounding_mode="ROUND", ins={0: g.named("species_win")}).outputs[0])
    for k in range(3): g.set(isw, k + 1, Nk[k])
    geo = g.store(geo, "next", isw.outputs[0], dtype="INT")
    geo = g.store(geo, "species", g.switch("FLOAT", I("wallsp"), g.named("species_win"), g.named("wall")))

    g.sec("7 · Âge et maturité (temps de la timeline)")
    st = g.node("GeometryNodeInputSceneTime")
    tl = g.m("MAXIMUM", g.m("MULTIPLY", g.sock(st.outputs, "Seconds"), I("rate")), 0.0)
    time = g.switch("FLOAT", g.cmp("LESS_THAN", I("time"), 0.0), I("time"), tl)
    T = g.named("T")
    age = g.m("SUBTRACT", time, T)
    gm = g.mr(age, 0.0, I("mat"), 0.0, 1.0, smooth=False)
    geo = g.store(geo, "age", age)
    geo = g.store(geo, "g", gm)
    geo = g.store(geo, "mode", g.switch("FLOAT", I("mode"), 0.0, 1.0))
    geo = g.store(geo, "ringamt", g.switch("FLOAT", I("wallsp"), 1.0, 0.3))   # anneaux discrets si couleur par mur
    S1 = geo   # substrat avec tous les attributs, positions non déplacées

    g.sec("8 · Hauteur de colonie (champ partagé)")
    # ---- hauteur de colonie (champ partagé entre surface, duvet, gouttelettes)
    hn = g.noise(POS(), 70.0, 3.0, 0.5)
    hfront = g.mr(AGE(), 0.0, 1.5, 0.0, 1.0)
    hdome = g.m("MULTIPLY_ADD", G_(), 0.6, 0.4)
    hvar = g.m("MULTIPLY_ADD", hn.outputs[0], 1.2, 0.4)
    h = g.m("MULTIPLY", g.m("MULTIPLY", g.m("MULTIPLY", hfront, hdome), hvar),
            g.m("MULTIPLY", I("thick"), g.m("SUBTRACT", 1.0, g.m("MULTIPLY", INH(), 0.9))))
    h = g.m("MULTIPLY", g.m("MAXIMUM", h, 0.0), g.m("SUBTRACT", 1.0, g.m("MULTIPLY", LZ(), 0.92)))

    g.sec("9 · Surface : A supprime les faces, relief")
    # ---- SURFACE
    del_sel = g.boolop("AND", g.boolop("NOT", I("mode")),
                       g.boolop("OR", g.boolop("OR", g.cmp("LESS_THAN", AGE(), 0.0), g.cmp("GREATER_THAN", INH(), 0.92)),
                                g.cmp("GREATER_THAN", LZ(), 0.5)))
    dl = g.node("GeometryNodeDeleteGeometry", domain="FACE", mode="ALL")
    g.set(dl, "Geometry", S1); g.set(dl, "Selection", del_sel)
    sp_ = g.node("GeometryNodeSetPosition"); g.set(sp_, "Geometry", dl.outputs[0])
    g.set(sp_, "Offset", g.v("SCALE", NRMV(), scale=h))
    sm = g.node("GeometryNodeSetShadeSmooth"); g.set(sm, "Mesh", g.store(sp_.outputs[0], "is_sub", 1.0))
    surf = g.node("GeometryNodeSetMaterial", ins={"Geometry": sm.outputs[0]})
    surf.inputs["Material"].default_value = mats["sub"]

    g.sec("10 · Duvet : hair curves à distribution stable")
    # ---- DUVET (distribution sur S1 statique => stable dans le temps)
    dist = g.node("GeometryNodeDistributePointsOnFaces", distribute_method="RANDOM")
    g.set(dist, "Mesh", S1); g.set(dist, "Density", I("fden")); g.set(dist, "Seed", 3)
    r1 = g.rand(0.0, 1.0, seed=11)
    dens = g.m("MULTIPLY", g.mr(AGE(), 0.0, 0.35, 0.0, 1.0), g.m("SUBTRACT", 1.0, INH()))
    sp_n = g.named("species")
    fade = g.m("SUBTRACT", 1.0, g.m("MULTIPLY", G_(), 0.55))
    dens = g.m("MULTIPLY", g.m("MULTIPLY", dens, fade), g.m("SUBTRACT", 1.0, LZ()))
    keep = g.cmp("LESS_THAN", r1, dens)
    fpts = g.node("GeometryNodeDeleteGeometry", domain="POINT")
    g.set(fpts, "Geometry", dist.outputs[0]); g.set(fpts, "Selection", g.boolop("NOT", keep))
    fp = g.node("GeometryNodeSetPosition"); g.set(fp, "Geometry", fpts.outputs[0])
    g.set(fp, "Offset", g.v("SCALE", NRM(), scale=g.m("MULTIPLY", h, 0.92)))
    # longueur : espèce (blanc long, rouge moyen, vert ras/velouté) x croissance x aléa
    spl = g.node("GeometryNodeIndexSwitch", data_type="FLOAT"); spl.index_switch_items.new()
    g.set(spl, 0, g.node("FunctionNodeFloatToInt", rounding_mode="ROUND", ins={0: sp_n}).outputs[0])
    g.set(spl, 1, 1.0); g.set(spl, 2, 0.65); g.set(spl, 3, 0.35)
    L = g.m("MULTIPLY", g.m("MULTIPLY", I("flen"), spl.outputs[0]),
            g.m("MULTIPLY", g.rand(0.25, 1.0, seed=12), g.mr(AGE(), 0.0, 1.8, 0.08, 1.0)))
    tilt = g.rand((-0.75, -0.75, -0.75), (0.75, 0.75, 0.75), seed=13, dtype="FLOAT_VECTOR")
    dirv = g.v("NORMALIZE", g.v("ADD", NRM(), tilt))
    rot = g.node("FunctionNodeAlignRotationToVector", axis="Z"); g.set(rot, "Vector", dirv)
    line = g.node("GeometryNodeCurvePrimitiveLine"); g.set(line, "End", (0, 0, 1))
    rs = g.node("GeometryNodeResampleCurve"); g.set(rs, "Curve", line.outputs[0])
    g.set(rs, "Count", 5)
    iop = g.node("GeometryNodeInstanceOnPoints")
    g.set(iop, "Points", fp.outputs[0]); g.set(iop, "Instance", rs.outputs[0])
    g.set(iop, "Rotation", rot.outputs[0])
    g.set(iop, "Scale", g.node("ShaderNodeCombineXYZ", ins={"X": L, "Y": L, "Z": L}).outputs[0])
    fsto = g.store(iop.outputs[0], "flen", L, domain="INSTANCE")
    rl = g.node("GeometryNodeRealizeInstances"); g.set(rl, "Geometry", fsto)
    spar = g.node("GeometryNodeSplineParameter").outputs[0]
    bend = g.node("ShaderNodeTexNoise", noise_dimensions="3D")
    g.set(bend, "Vector", POS()); g.set(bend, "Scale", 900.0); g.set(bend, "Detail", 1.0)
    bvec = g.v("SUBTRACT", g.sock(bend.outputs, "Color"), (0.5, 0.5, 0.5))
    bamt = g.m("MULTIPLY", g.m("MULTIPLY", spar, spar), g.m("MULTIPLY", g.named("flen"), 1.2))
    bsp = g.node("GeometryNodeSetPosition"); g.set(bsp, "Geometry", rl.outputs[0])
    g.set(bsp, "Offset", g.v("SCALE", bvec, scale=bamt))
    crad = g.node("GeometryNodeSetCurveRadius"); g.set(crad, "Curve", bsp.outputs[0])
    g.set(crad, "Radius", g.m("MULTIPLY", I("frad"), g.m("SUBTRACT", 1.0, g.m("MULTIPLY", spar, 0.6))))
    fuzz = g.node("GeometryNodeSetMaterial", ins={"Geometry": crad.outputs[0]})
    fuzz.inputs["Material"].default_value = mats["hair"]

    g.sec("11 · Exsudat : gouttelettes")
    # ---- EXSUDAT (gouttelettes sur colonies mûres)
    xd = g.node("GeometryNodeDistributePointsOnFaces", distribute_method="RANDOM")
    g.set(xd, "Mesh", S1); g.set(xd, "Density", I("xden")); g.set(xd, "Seed", 21)
    xgrow = g.mr(G_(), 0.6, 1.0, 0.0, 1.0)
    xkeep = g.boolop("AND", g.boolop("AND", g.cmp("GREATER_THAN", xgrow, 0.02), g.cmp("LESS_THAN", INH(), 0.3)),
                     g.cmp("LESS_THAN", LZ(), 0.05))
    xdel = g.node("GeometryNodeDeleteGeometry", domain="POINT")
    g.set(xdel, "Geometry", xd.outputs[0]); g.set(xdel, "Selection", g.boolop("NOT", xkeep))
    xr = g.m("MULTIPLY", g.rand(0.00035, 0.0014, seed=22), xgrow)
    xr_c = g.node("GeometryNodeCaptureAttribute", domain="POINT"); xr_c.capture_items.new("FLOAT", "r")
    g.set(xr_c, "Geometry", xdel.outputs[0]); g.set(xr_c, "Value", xr)
    xrv = g.sock(xr_c.outputs, "Attribute")
    xp = g.node("GeometryNodeSetPosition"); g.set(xp, "Geometry", xr_c.outputs[0])
    g.set(xp, "Offset", g.v("SCALE", NRM(), scale=g.m("MULTIPLY_ADD", xrv, 0.55, h)))
    xrot = g.node("FunctionNodeAlignRotationToVector", axis="Z"); g.set(xrot, "Vector", NRM())
    ico = g.node("GeometryNodeMeshIcoSphere", ins={"Radius": 1.0, "Subdivisions": 3})
    xi = g.node("GeometryNodeInstanceOnPoints")
    g.set(xi, "Points", xp.outputs[0]); g.set(xi, "Instance", ico.outputs[0])
    g.set(xi, "Rotation", xrot.outputs[0])
    g.set(xi, "Scale", g.node("ShaderNodeCombineXYZ", ins={"X": xrv, "Y": xrv, "Z": g.m("MULTIPLY", xrv, 0.6)}).outputs[0])
    xm = g.node("GeometryNodeSetMaterial", ins={"Geometry": xi.outputs[0]})
    xm.inputs["Material"].default_value = mats["drop"]
    xsm = g.node("GeometryNodeSetShadeSmooth"); g.set(xsm, "Mesh", xm.outputs[0])

    g.sec("12 · Vrilles (B) : Edge Paths to Curves")
    # ---- VRILLES (B) : arbre des plus courts chemins -> courbes
    tstart = g.boolop("AND", g.rand(I("tprob"), seed=31, dtype="BOOLEAN"),
                      g.boolop("AND", g.cmp("LESS_THAN", g.named("inhib"), 0.2), g.cmp("LESS_THAN", g.named("lz"), 0.05)))
    ep = g.node("GeometryNodeEdgePathsToCurves")
    g.set(ep, "Mesh", S1); g.set(ep, "Start Vertices", tstart); g.set(ep, "Next Vertex Index", g.named("next", "INT"))
    trs = g.node("GeometryNodeResampleCurve"); g.set(trs, "Curve", ep.outputs[0])
    trs_mode = g.sock(trs.inputs, "Mode"); trs_mode.default_value = "Length"
    g.set(trs, "Length", 0.0025)
    tdel = g.node("GeometryNodeDeleteGeometry", domain="POINT")
    g.set(tdel, "Geometry", trs.outputs[0])
    g.set(tdel, "Selection", g.cmp("LESS_THAN", g.named("age"), 0.6))
    # ondulation organique dans le plan tangent, puis lissage
    wn = g.node("ShaderNodeTexNoise", noise_dimensions="3D")
    g.set(wn, "Vector", POS()); g.set(wn, "Scale", 45.0); g.set(wn, "Detail", 2.0)
    wv = g.v("SUBTRACT", g.sock(wn.outputs, "Color"), (0.5, 0.5, 0.5))
    tn = g.v("NORMALIZE", g.named("nrm", "FLOAT_VECTOR"))
    wt = g.v("SUBTRACT", wv, g.v("SCALE", tn, scale=g.v("DOT_PRODUCT", wv, tn)))
    twig = g.node("GeometryNodeSetPosition"); g.set(twig, "Geometry", tdel.outputs[0])
    g.set(twig, "Offset", g.v("SCALE", wt, scale=0.012))
    tbl = g.node("GeometryNodeBlurAttribute", data_type="FLOAT_VECTOR", ins={"Iterations": 8})
    g.set(tbl, 0, POS())
    tsp = g.node("GeometryNodeSetPosition"); g.set(tsp, "Geometry", twig.outputs[0])
    g.set(tsp, "Position", tbl.outputs[0])
    tlift = g.node("GeometryNodeSetPosition"); g.set(tlift, "Geometry", tsp.outputs[0])
    trad = g.m("MULTIPLY", I("trad"), g.mr(g.named("age"), 0.6, 8.0, 0.12, 1.0))
    g.set(tlift, "Offset", g.v("SCALE", g.v("NORMALIZE", g.named("nrm", "FLOAT_VECTOR")),
                               scale=g.m("ADD", g.m("MULTIPLY", h, 1.0), g.m("MULTIPLY", trad, 0.55))))
    trc = g.node("GeometryNodeSetCurveRadius"); g.set(trc, "Curve", tlift.outputs[0]); g.set(trc, "Radius", trad)
    prof = g.node("GeometryNodeCurvePrimitiveCircle", ins={"Resolution": 7, "Radius": 1.0})
    c2m = g.node("GeometryNodeCurveToMesh"); g.set(c2m, "Curve", trc.outputs[0]); g.set(c2m, "Profile Curve", prof.outputs[0])
    g.set(c2m, "Fill Caps", True)
    g.set(c2m, "Scale", g.node("GeometryNodeInputRadius").outputs[0])
    tm = g.node("GeometryNodeSetMaterial", ins={"Geometry": c2m.outputs[0]})
    tm.inputs["Material"].default_value = mats["tendril"]
    tsm = g.node("GeometryNodeSetShadeSmooth"); g.set(tsm, "Mesh", tm.outputs[0])
    tend = g.switch("GEOMETRY", I("mode"), None, tsm.outputs[0])

    g.sec("13 · Plafonnier colonisé (B)")
    # ---- PLAFONNIER (colonisé en B)
    oi = g.node("GeometryNodeObjectInfo", transform_space="RELATIVE"); g.set(oi, "Object", I("light"))
    sns = g.node("GeometryNodeSampleNearestSurface", data_type="FLOAT")
    g.set(sns, "Mesh", S1); g.set(sns, "Value", g.mr(g.named("age"), 1.0, 9.0, 0.0, 1.0))
    cover = g.switch("FLOAT", I("mode"), 0.0, g.sock(sns.outputs, "Value"))
    lg = g.store(g.sock(oi.outputs, "Geometry"), "cover", cover)
    lm = g.node("GeometryNodeSetMaterial", ins={"Geometry": lg}); lm.inputs["Material"].default_value = mats["light"]

    g.sec("14 · Sortie")
    gout = g.node("NodeGroupOutput")
    j = g.node("GeometryNodeJoinGeometry")
    for s in (surf.outputs[0], fuzz.outputs[0], xsm.outputs[0], tend, lm.outputs[0]):
        g.link(s, j.inputs[0])
    g.link(j.outputs[0], gout.inputs[0])
    for gi in gins.values():
        for so in gi.outputs:
            so.hide = not so.is_linked
    layout_tree(g)
    return t, P


# --------------------------------------------------------------------------------------------
# 4. SHADERS
def new_mat(name):
    m = bpy.data.materials.new(name)
    if m.node_tree is None: m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes): nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    return m, NT(nt), out


def attr(s, name):
    return s.node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=name)


def build_materials():
    mats = {}
    # ---------- Substrat + colonie
    m, s, out = new_mat("Substrat_Moisissure")
    s.sec("PALETTE · modifiez ces couleurs")
    P_wall = [s.rgb("Mur blanc", C_WHITE), s.rgb("Mur rouge (gauche)", C_RED), s.rgb("Mur vert (droite)", C_GREEN)]
    P_stain = s.rgb("Tache devant le front", (0.55, 0.47, 0.30, 1))
    P_young = s.rgb("Mycélium jeune (front)", (0.86, 0.85, 0.80, 1))
    P_mid = [s.rgb("Espèce 0 · blanc · pigment", (0.84, 0.82, 0.74, 1)),
             s.rgb("Espèce 1 · rouge · pigment", (0.78, 0.24, 0.30, 1)),
             s.rgb("Espèce 2 · vert · pigment", (0.20, 0.50, 0.40, 1))]
    P_dark = [s.rgb("Espèce 0 · blanc · centre mûr", (0.62, 0.60, 0.54, 1)),
              s.rgb("Espèce 1 · rouge · centre mûr", (0.30, 0.015, 0.035, 1)),
              s.rgb("Espèce 2 · vert · centre mûr", (0.04, 0.15, 0.10, 1))]
    P_dots = s.rgb("Sporanges (points noirs)", (0.05, 0.045, 0.04, 1))
    P_ring = s.rgb("Anneaux clairs", (0.93, 0.92, 0.88, 1))
    s.sec("Calcul du shader (lit les attributs du node group)")
    age = attr(s, "age").outputs["Fac"]; g = attr(s, "g").outputs["Fac"]
    spc = attr(s, "species").outputs["Fac"]; wall = attr(s, "wall").outputs["Fac"]
    T = attr(s, "T").outputs["Fac"]; hum = attr(s, "humid").outputs["Fac"]
    inh = attr(s, "inhib").outputs["Fac"]; mode = attr(s, "mode").outputs["Fac"]

    def by_index(idx, c0, c1, c2):
        is1 = s.mr(idx, 0.5, 0.6, 0, 1, smooth=False)
        is2 = s.mr(idx, 1.5, 1.6, 0, 1, smooth=False)
        return s.mix_col(is2, s.mix_col(is1, c0, c1), c2)

    wallc = by_index(wall, *P_wall)
    stain = s.mr(age, -1.6, 0.0, 0.0, 0.38)
    stained = s.mix_col(stain, wallc, s.mix_col(0.55, wallc, P_stain))
    young = P_young
    sub = s.mix_col(mode, young, stained)  # A : le "substrat" est déjà du mycélium
    pig_mid = by_index(spc, *P_mid)
    pig_dark = by_index(spc, *P_dark)
    pig = s.mix_col(s.mr(g, 0.3, 1.0), pig_mid, pig_dark)
    tc0 = s.node("ShaderNodeTexCoord")
    # sporanges noirs (espèce blanche type Rhizopus/Mucor) : points sombres sur colonies mûres
    vsp = s.node("ShaderNodeTexVoronoi", feature="F1", voronoi_dimensions="3D")
    s.set(vsp, "Vector", tc0.outputs["Object"]); s.set(vsp, "Scale", 700.0); s.set(vsp, "Randomness", 1.0)
    dots = s.mr(vsp.outputs["Distance"], 0.12, 0.22, 1.0, 0.0)
    dots = s.m("MULTIPLY", s.m("MULTIPLY", dots, s.mr(g, 0.55, 1.0)), s.mr(spc, 0.5, 0.6, 1.0, 0.0, smooth=False))
    pig = s.mix_col(s.m("MULTIPLY", dots, 0.85), pig, P_dots)
    # anneaux de croissance : larges, distordus, discrets
    rn = s.node("ShaderNodeTexNoise", noise_dimensions="3D")
    s.set(rn, "Vector", tc0.outputs["Object"]); s.set(rn, "Scale", 40.0); s.set(rn, "Detail", 2.0)
    Td = s.m("MULTIPLY_ADD", rn.outputs["Fac"], 0.9, T)
    ring = s.m("MULTIPLY_ADD", s.m("SINE", s.m("MULTIPLY", Td, 2 * math.pi / 1.5)), 0.5, 0.5)
    ringf = s.m("MULTIPLY", s.m("MULTIPLY", s.m("POWER", ring, 3.0), s.mr(age, 0.8, 2.0, 0.0, 0.14)), attr(s, "ringamt").outputs["Fac"])
    colony = s.mix_col(s.mr(age, 0.25, 1.9), young, pig)
    colony = s.mix_col(ringf, colony, P_ring)
    cov = s.m("MULTIPLY", s.mr(age, 0.0, 0.18), s.m("SUBTRACT", 1.0, s.m("MULTIPLY", inh, 0.85)))
    base = s.mix_col(cov, sub, colony)
    # A : sur la frange pas encore couverte on garde le mycélium jeune (sub). B : mur taché.
    bsdf = s.node("ShaderNodeBsdfPrincipled", subsurface_method="RANDOM_WALK")
    s.set(bsdf, "Base Color", base)
    s.set(bsdf, "Roughness", s.m("ADD", 0.62, s.m("MULTIPLY", cov, -0.12)))
    s.set(bsdf, "Subsurface Weight", s.m("MULTIPLY", cov, 0.5))
    s.set(bsdf, "Subsurface Radius", (1.0, 0.55, 0.35))
    s.set(bsdf, "Subsurface Scale", 0.0005)
    sheen_sp = s.mr(spc, 1.5, 1.6, 0.45, 1.0, smooth=False)
    s.set(bsdf, "Sheen Weight", s.m("MULTIPLY", s.m("MULTIPLY", cov, s.mr(g, 0.25, 0.9)), sheen_sp))
    s.set(bsdf, "Sheen Roughness", 0.45)
    s.set(bsdf, "Sheen Tint", s.mix_col(0.5, pig, (1, 1, 1, 1)))
    s.set(bsdf, "Coat Weight", s.m("MULTIPLY", s.m("MULTIPLY", hum, cov), s.m("SUBTRACT", 1.0, s.m("MULTIPLY", g, 0.5))))
    s.set(bsdf, "Coat Roughness", 0.06)
    # micro-relief : grain de spores + fibres
    tc = s.node("ShaderNodeTexCoord")
    n1 = s.node("ShaderNodeTexNoise", noise_dimensions="3D")
    s.set(n1, "Vector", tc.outputs["Object"]); s.set(n1, "Scale", 1400.0); s.set(n1, "Detail", 3.0)
    vor = s.node("ShaderNodeTexVoronoi", feature="F1", voronoi_dimensions="3D")
    s.set(vor, "Vector", tc.outputs["Object"]); s.set(vor, "Scale", 2600.0)
    hgt = s.m("ADD", n1.outputs["Fac"], s.m("MULTIPLY", s.m("SUBTRACT", 1.0, vor.outputs["Distance"]), s.mr(g, 0.3, 1.0, 0.0, 0.8)))
    bump = s.node("ShaderNodeBump")
    s.set(bump, "Strength", s.m("MULTIPLY", cov, 0.55)); s.set(bump, "Distance", 0.0004); s.set(bump, "Height", hgt)
    s.set(bsdf, "Normal", bump.outputs["Normal"])
    s.link(bsdf.outputs[0], out.inputs["Surface"])
    layout_tree(s, frames=True)
    mats["sub"] = m

    # ---------- Mycélium (duvet)
    m, s, out = new_mat("Mycelium_Duvet")
    s.sec("PALETTE · modifiez ces couleurs")
    hc = [s.rgb("Duvet espèce 0 · blanc", (0.86, 0.85, 0.80, 1)), s.rgb("Duvet espèce 1 · rouge", (0.92, 0.72, 0.75, 1)),
          s.rgb("Duvet espèce 2 · vert", (0.82, 0.88, 0.84, 1))]
    s.sec("Calcul du shader")
    spc = attr(s, "species").outputs["Fac"]
    col = by_index_shader(s, spc, *hc)
    hb = s.node("ShaderNodeBsdfHairPrincipled", parametrization="COLOR", model="CHIANG")
    s.set(hb, "Color", col); s.set(hb, "Roughness", 0.55); s.set(hb, "Radial Roughness", 0.7)
    s.set(hb, "Random Roughness", 0.4); s.set(hb, "IOR", 1.4)
    tr = s.node("ShaderNodeBsdfTranslucent"); s.set(tr, "Color", col)
    mx = s.node("ShaderNodeMixShader"); s.set(mx, 0, 0.25)
    s.link(hb.outputs[0], mx.inputs[1]); s.link(tr.outputs[0], mx.inputs[2])
    s.link(mx.outputs[0], out.inputs["Surface"])
    layout_tree(s, frames=True)
    mats["hair"] = m

    # ---------- Exsudat
    m, s, out = new_mat("Exsudat")
    b = s.node("ShaderNodeBsdfPrincipled")
    s.set(b, "Base Color", s.rgb("Teinte des gouttes", (1.0, 0.86, 0.55, 1))); s.set(b, "Transmission Weight", 1.0)
    s.set(b, "Roughness", 0.015); s.set(b, "IOR", 1.34)
    s.link(b.outputs[0], out.inputs["Surface"])
    mats["drop"] = m

    # ---------- Vrilles (cordyceps-like)
    m, s, out = new_mat("Vrilles")
    s.sec("PALETTE · modifiez ces couleurs")
    v1 = s.rgb("Vrilles · foncé", (0.62, 0.50, 0.36, 1)); v2 = s.rgb("Vrilles · clair", (0.82, 0.74, 0.60, 1))
    s.sec("Calcul du shader")
    tc = s.node("ShaderNodeTexCoord")
    nz = s.node("ShaderNodeTexNoise", noise_dimensions="3D")
    s.set(nz, "Vector", tc.outputs["Object"]); s.set(nz, "Scale", 300.0); s.set(nz, "Detail", 6.0)
    colr = s.mix_col(nz.outputs["Fac"], v1, v2)
    b = s.node("ShaderNodeBsdfPrincipled", subsurface_method="RANDOM_WALK")
    s.set(b, "Base Color", colr); s.set(b, "Roughness", 0.42)
    s.set(b, "Subsurface Weight", 0.85); s.set(b, "Subsurface Radius", (1.0, 0.5, 0.25))
    s.set(b, "Subsurface Scale", 0.0025); s.set(b, "Coat Weight", 0.35); s.set(b, "Coat Roughness", 0.12)
    bump = s.node("ShaderNodeBump"); s.set(bump, "Strength", 0.4); s.set(bump, "Distance", 0.0003)
    s.set(bump, "Height", nz.outputs["Fac"]); s.set(b, "Normal", bump.outputs["Normal"])
    s.link(b.outputs[0], out.inputs["Surface"])
    layout_tree(s, frames=True)
    mats["tendril"] = m

    # ---------- Plafonnier
    m, s, out = new_mat("Plafonnier")
    cov = attr(s, "cover").outputs["Fac"]
    # la moisissure envahit le diffuseur : taches qui avancent avec "cover", lumière qui baisse sans s'éteindre
    tc = s.node("ShaderNodeTexCoord")
    nz = s.node("ShaderNodeTexNoise", noise_dimensions="3D")
    s.set(nz, "Vector", tc.outputs["Object"]); s.set(nz, "Scale", 60.0); s.set(nz, "Detail", 4.0)
    patch = s.mr(s.m("SUBTRACT", nz.outputs["Fac"], s.m("SUBTRACT", 1.0, cov)), 0.0, 0.08)
    em = s.node("ShaderNodeEmission"); s.set(em, "Color", s.rgb("Couleur de la lumière", (1.0, 0.80, 0.58, 1)))
    pw = s.node("ShaderNodeValue"); pw.label = "Puissance de la lumière"; pw.name = pw.label; pw.outputs[0].default_value = 34.0
    s.set(em, "Strength", s.m("MULTIPLY", pw.outputs[0], s.m("SUBTRACT", 1.0, s.m("MULTIPLY", patch, 0.5))))
    mold = s.node("ShaderNodeBsdfDiffuse"); s.set(mold, "Color", s.rgb("Moisissure sur la lampe", (0.55, 0.50, 0.40, 1)))
    mx = s.node("ShaderNodeMixShader"); s.set(mx, 0, s.m("MULTIPLY", patch, 0.6))
    s.link(em.outputs[0], mx.inputs[1]); s.link(mold.outputs[0], mx.inputs[2])
    s.link(mx.outputs[0], out.inputs["Surface"])
    layout_tree(s, frames=False)
    mats["light"] = m
    return mats


def by_index_shader(s, idx, c0, c1, c2):
    is1 = s.mr(idx, 0.5, 0.6, 0, 1, smooth=False)
    is2 = s.mr(idx, 1.5, 1.6, 0, 1, smooth=False)
    return s.mix_col(is2, s.mix_col(is1, c0, c1), c2)


# --------------------------------------------------------------------------------------------
def make_seeds(mode="B"):
    root = bpy.context.scene.collection
    gr = bpy.data.collections.new("Graines"); root.children.link(gr)
    spec = {
        "Graines_Blanc": [(-0.24, 0.53, 0.0), (0.20, 0.07, 0.0), (0.06, D, 0.30), (0.24, 0.52, H), (-0.09, 0.37, 0.33)],
        "Graines_Rouge": [(-HX, 0.33, 0.37), (-HX, 0.10, 0.09)],
        "Graines_Vert": [(HX, 0.42, 0.43), (HX, 0.14, 0.18)],
    }
    if mode == "A":
        # version A : une seule origine, le coin du fond à gauche (sol / fond / mur gauche)
        spec = {"Graines_Blanc": [(-HX, D, 0.0)], "Graines_Rouge": [], "Graines_Vert": []}
    colls = []
    for name, pts in spec.items():
        c = bpy.data.collections.new(name); gr.children.link(c); colls.append(c)
        for i, p in enumerate(pts):
            e = bpy.data.objects.new(f"{name[8:]}_{i}", None)
            e.empty_display_type = "SPHERE"; e.empty_display_size = 0.01; e.location = p
            c.objects.link(e)
    return colls


def make_light():
    me = bpy.data.meshes.new("Plafonnier")
    lw, ld = 0.13, 0.105
    z = H - 0.0006
    me.from_pydata([(-lw / 2, 0.28 - ld / 2, z), (lw / 2, 0.28 - ld / 2, z), (lw / 2, 0.28 + ld / 2, z), (-lw / 2, 0.28 + ld / 2, z)],
                   [], [(3, 2, 1, 0)])  # normale vers le bas
    ob = bpy.data.objects.new("Plafonnier", me)
    bpy.context.scene.collection.objects.link(ob)
    ob.hide_render = True; ob.display_type = "WIRE"
    return ob


def make_cameras():
    sc = bpy.context.scene
    cd = bpy.data.cameras.new("Cam_Cornell"); cd.lens = 50; cd.sensor_width = 36; cd.sensor_fit = "HORIZONTAL"
    cam = bpy.data.objects.new("Cam_Cornell", cd); sc.collection.objects.link(cam)
    cam.location = (0, -0.80, H / 2); cam.rotation_euler = (math.radians(90), 0, 0)
    # léger travelling avant sur la durée du plan (courbe de Bézier par défaut = ease in/out)
    cam.keyframe_insert("location", index=1, frame=0)
    cam.location.y = -0.66
    cam.keyframe_insert("location", index=1, frame=240)
    cam.location.y = -0.80
    md = bpy.data.cameras.new("Cam_Macro"); md.lens = 60; md.sensor_width = 36
    md.dof.use_dof = True; md.dof.aperture_fstop = 22.0
    mac = bpy.data.objects.new("Cam_Macro", md); sc.collection.objects.link(mac)
    target = Vector((-0.262, 0.135, 0.045))
    mac.location = Vector((-0.150, 0.010, 0.085))
    d = target - mac.location
    mac.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    md.dof.focus_distance = d.length
    sc.camera = cam
    return cam, mac


def setup_render(mode):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    cy = sc.cycles
    cy.samples = 64; cy.use_denoising = True; cy.denoiser = "OPENIMAGEDENOISE"
    cy.max_bounces = 12; cy.diffuse_bounces = 6; cy.glossy_bounces = 6
    cy.transmission_bounces = 12; cy.transparent_max_bounces = 64; cy.volume_bounces = 2
    cy.caustics_reflective = False; cy.caustics_refractive = False
    sc.render.resolution_x = 1080; sc.render.resolution_y = 1080
    sc.render.fps = 24; sc.frame_start = 0; sc.frame_end = 240
    sc.view_settings.view_transform = "AgX"; sc.view_settings.look = "AgX - Base Contrast"
    # sortie prête à l'emploi : Render > Render Animation écrit une vidéo à côté du .blend
    sc.cycles.device = "GPU"   # retombe sur le CPU si aucun GPU n'est activé dans les Préférences
    sc.render.filepath = "//renders/" + ("A_construit_" if mode == "A" else "B_envahit_")
    im = sc.render.image_settings
    if hasattr(im, "media_type"):
        im.media_type = "VIDEO"
    im.file_format = "FFMPEG"
    ff = sc.render.ffmpeg
    ff.format = "MPEG4"; ff.codec = "H264"; ff.constant_rate_factor = "HIGH"; ff.ffmpeg_preset = "GOOD"
    w = bpy.data.worlds.new("Monde"); sc.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if mode == "A":
        bg.inputs["Color"].default_value = (0.030, 0.038, 0.050, 1); bg.inputs["Strength"].default_value = 1.0
    else:
        bg.inputs["Color"].default_value = (0, 0, 0, 1); bg.inputs["Strength"].default_value = 0.0


def mod_input(mod, ident):
    """Blender >= 5.2 : mod.properties.inputs.<id>.value ; avant : mod[id]."""
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props.inputs, ident):
        return getattr(props.inputs, ident)
    return None


def mod_set(mod, ident, val):
    it = mod_input(mod, ident)
    if it is not None: it.value = val
    else: mod[ident] = val
    ob = mod.id_data
    if ob is not None: ob.update_tag()   # sinon l'évaluation garde l'ancienne valeur


def mod_key(mod, ident, val, frame):
    it = mod_input(mod, ident)
    if it is not None:
        it.value = val; it.keyframe_insert("value", frame=frame)
    else:
        mod[ident] = val; mod.keyframe_insert(data_path=f'["{ident}"]', frame=frame)


def build(mode="B"):
    reset_scene()
    sub = build_substrate()
    colls = make_seeds(mode)
    light = make_light()
    mats = build_materials()
    tree, P = build_node_group(mats, colls, light)
    # Le substrat (maillage) reste rendable mais invisible à tous les rayons : il n'est que la source.
    # Tout le rendu sort de l'objet Hair Curves "Moisissure" (les courbes GN d'un objet maillage ne sortent
    # pas au rendu dans certaines configurations ; un objet Curves rend maillages + courbes + instances).
    sub.display_type = "WIRE"
    for attr_ in ("visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission",
                  "visible_volume_scatter", "visible_shadow"):
        setattr(sub, attr_, False)
    hc = bpy.data.hair_curves.new("Moisissure")
    # emplacements de matériaux : purement pratiques, pour éditer les shaders dans l'onglet Shading
    for _m in (mats["sub"], mats["hair"], mats["drop"], mats["tendril"], mats["light"]):
        hc.materials.append(_m)
    mo = bpy.data.objects.new("Moisissure", hc)
    bpy.context.scene.collection.objects.link(mo)
    mod = mo.modifiers.new("Moisissure", "NODES"); mod.node_group = tree
    mod_set(mod, P["mode"].identifier, mode == "B")
    for k, c in enumerate(colls): mod_set(mod, P[f"c{k}"].identifier, c)
    mod_set(mod, P["light"].identifier, light)
    mod_set(mod, P["src"].identifier, sub)
    if mode == "A":
        mod_set(mod, P["wallsp"].identifier, True)
        mod_set(mod, P["seedr"].identifier, 0.014)
        mod_set(mod, P["d0"].identifier, 0.0)     # départ immédiat depuis le coin
        mod_set(mod, P["rate"].identifier, 2.8)   # ~27 jours pour couvrir toute la boîte en 10 s
        mod_set(mod, P["namp"].identifier, 0.4)   # front plus régulier : moins de grands trous
    make_cameras()
    setup_render(mode)
    # animation du temps
    sc = bpy.context.scene
    sc.frame_set(150 if mode == "A" else 110)
    return mo, mod, P


if __name__ == "__main__":
    o = parse_args()
    build(o["mode"])
    if o["out"]:
        bpy.ops.wm.save_as_mainfile(filepath=o["out"], compress=True)
        print("[ok] sauvé", o["out"])
