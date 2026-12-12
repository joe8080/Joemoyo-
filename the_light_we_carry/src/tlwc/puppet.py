"""Clay-and-felt puppets with a tiny analytic FK/IK rig. No faces: hats, hoods and helmets carry identity."""
import bpy, bmesh, math
from mathutils import Vector, Matrix, Euler
from .common import *
from .materials import M

GRIP_OFF = Vector((0.0, 0.030, -0.072))   # centre of a closed fist in hand space


def Rx(a): return Matrix.Rotation(a, 3, 'X')
def Ry(a): return Matrix.Rotation(a, 3, 'Y')
def Rz(a): return Matrix.Rotation(a, 3, 'Z')


def ik2(S, T, L1, L2, pole):
    """Two-bone IK. Returns (world 3x3 of the upper bone, bend angle about its local X)."""
    d = T - S
    D = max(min(d.length, L1 + L2 - 1e-4), abs(L1 - L2) + 1e-4)
    dn = d.normalized() if d.length > 1e-6 else Vector((0, 0, -1))
    p = pole - dn * pole.dot(dn)
    if p.length < 1e-6:
        p = dn.orthogonal()
    p.normalize()
    a = (L1 * L1 + D * D - L2 * L2) / (2 * D)
    h = math.sqrt(max(L1 * L1 - a * a, 0.0))
    E = S + dn * a + p * h
    u = (E - S).normalized()
    f = (S + dn * D - E).normalized()
    n = u.cross(f)
    if n.length < 1e-5:
        n = p.cross(dn)
    n.normalize()
    z = -u
    y = z.cross(n)
    R = Matrix((n, y, z)).transposed()
    th = math.acos(max(-1.0, min(1.0, u.dot(f))))
    return R, th


def hand_frame_overhand(bar_axis, finger_dir):
    """Hand gripping a horizontal bar from above: fingers reach over along finger_dir, palm down."""
    g = Vector(finger_dir).normalized()
    z = -g
    y = (Vector((0, 0, -1)) - z * Vector((0, 0, -1)).dot(z)).normalized()
    x = y.cross(z)
    return Matrix((x, y, z)).transposed()


def hand_frame_stick(stick_dir, finger_dir):
    """Hand closed round a stick: local X along the stick (thumb end), fingers wrap towards finger_dir."""
    x = Vector(stick_dir).normalized()
    g = Vector(finger_dir)
    g = (g - x * g.dot(x)).normalized()
    z = -g
    y = z.cross(x)
    return Matrix((x, y, z)).transposed()


def _hand_geo(side, thick, curl, thumb_curl):
    """bmesh of a mitten-fingered hand; identical topology for any curl so it can drive a shape key."""
    bm = bmesh.new()

    def cap(mat4, r, length, segs=8):
        r_ = bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=6, radius=1.0)
        for v in r_["verts"]:
            co = v.co
            z = co.z * r if co.z >= 0 else co.z * r - length
            v.co = mat4 @ Vector((co.x * r, co.y * r, z))
    # palm
    r_ = bmesh.ops.create_cube(bm, size=1.0)
    for v in r_["verts"]:
        v.co = Vector((v.co.x * 0.086 * thick, v.co.y * 0.032 * thick + 0.002, v.co.z * 0.092 - 0.046))
    # four fingers
    for k, x in enumerate((-0.0315, -0.0105, 0.0105, 0.0315)):
        m = Matrix.Translation((x * thick, 0.0, -0.088))
        ln = (0.036, 0.027, 0.022)
        if k in (0, 3):
            ln = (0.031, 0.023, 0.019)
        for j in range(3):
            m = m @ Matrix.Rotation(curl[j], 4, 'X')
            cap(m, 0.0105 * thick, ln[j])
            m = m @ Matrix.Translation((0, 0, -ln[j]))
    # thumb (on +X for the right hand)
    m = Matrix.Translation((side * 0.043 * thick, 0.006, -0.03)) @ Matrix.Rotation(side * math.radians(38), 4, 'Y') \
        @ Matrix.Rotation(thumb_curl * 0.6, 4, 'X')
    for j, ln in enumerate((0.034, 0.026)):
        cap(m, 0.0125 * thick, ln)
        m = m @ Matrix.Translation((0, 0, -ln)) @ Matrix.Rotation(thumb_curl, 4, 'X') @ Matrix.Rotation(-side * 0.5 * thumb_curl, 4, 'Y')
    return bm


def frustum(name, top, bot, z_top, z_bot, c, mat, segs=28, rings=5):
    """Elliptical tapered shell (jacket hem, coat skirt). top/bot = (rx, ry); smooth sides, flat caps."""
    bm = bmesh.new()
    R = []
    for k in range(rings + 1):
        u = k / rings
        rx, ry = top[0] + (bot[0] - top[0]) * u, top[1] + (bot[1] - top[1]) * u
        z = z_top + (z_bot - z_top) * u
        R.append([bm.verts.new((rx * math.cos(2 * math.pi * j / segs), ry * math.sin(2 * math.pi * j / segs), z)) for j in range(segs)])
    for k in range(rings):
        for j in range(segs):
            f = bm.faces.new((R[k][j], R[k + 1][j], R[k + 1][(j + 1) % segs], R[k][(j + 1) % segs]))
            f.smooth = True
    for cap in (bm.faces.new(R[0]), bm.faces.new(list(reversed(R[-1])))):
        for e in cap.edges:
            e.smooth = False
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    c.objects.link(ob)
    me.materials.append(mat)
    return ob


def hood_shell(name, r, c, mat):
    """A raincoat hood: a sphere with the front cut away so the (featureless) face shows, and a little peak at the back."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=28, v_segments=18, radius=1.0)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.y > 0.50 + 0.22 * v.co.z], context='VERTS')
    for v in bm.verts:
        back = max(0.0, -v.co.y) * max(0.0, v.co.z + 0.2)
        v.co = Vector((v.co.x * r, v.co.y * r * 1.10 - back * r * 0.22, v.co.z * r * 1.12 + back * r * 0.10))
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    c.objects.link(ob)
    me.materials.append(mat)
    sol = ob.modifiers.new("thickness", 'SOLIDIFY')
    sol.thickness = 0.012
    sol.offset = 1.0
    return ob


def make_hand(name, c, mat, side, thick=1.0):
    relaxed = (math.radians(18), math.radians(24), math.radians(18))
    gripped = (math.radians(72), math.radians(88), math.radians(62))
    bm = _hand_geo(side, thick, relaxed, 0.35)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    c.objects.link(ob)
    me.materials.append(mat)
    ob.shape_key_add(name="relaxed")
    sk = ob.shape_key_add(name="grip")
    bm2 = _hand_geo(side, thick, gripped, 1.0)
    bm2.verts.ensure_lookup_table()
    for i, v in enumerate(bm2.verts):
        sk.data[i].co = v.co
    bm2.free()
    return ob


class Puppet:
    def __init__(self, name, style, scale=1.0):
        self.name = name
        self.s = s = scale
        self.c = c = coll("PUPPET_" + name, coll("PUPPETS"))
        st = style
        self.L1, self.L2, self.ankle_h = 0.42 * s, 0.42 * s, 0.08 * s
        self.A1, self.A2 = 0.28 * s, 0.25 * s
        self.hip_off = {'L': Vector((-0.09 * s, 0, -0.06 * s)), 'R': Vector((0.09 * s, 0, -0.06 * s))}
        self.spine_off = Vector((0, 0, 0.08 * s))
        self.sh_off = {'L': Vector((-0.20 * s, 0, 0.36 * s)), 'R': Vector((0.20 * s, 0, 0.36 * s))}
        self.neck_off = Vector((0, 0, 0.43 * s))
        self.stand = (0.92 + 0.06) * s          # root height standing straight
        J = self.J = {}

        def joint(nm, loc, parent):
            J[nm] = empty(f"{name}_{nm}", loc, c, parent=parent, size=0.06)
            return J[nm]
        root = joint("root", (0, 0, self.stand), None)
        spine = joint("spine", self.spine_off, root)
        head = joint("head", self.neck_off, spine)
        joint("skirt", (0, 0, -0.06 * s), root)      # coat hem swings forward with a lifted knee
        for sd in ('L', 'R'):
            hip = joint("hip" + sd, self.hip_off[sd], root)
            knee = joint("knee" + sd, (0, 0, -self.L1), hip)
            joint("ankle" + sd, (0, 0, -self.L2), knee)
            sh = joint("sh" + sd, self.sh_off[sd], spine)
            el = joint("el" + sd, (0, 0, -self.A1), sh)
            joint("wr" + sd, (0, 0, -self.A2), el)

        def part(ob, jn, loc=(0, 0, 0)):
            ob.parent = J[jn]
            ob.location = loc
            return ob
        # body
        part(rbox(f"{name}_pelvis", (0.31 * s, 0.20 * s, 0.22 * s), c, M[st["legs"]]), "root")
        part(rbox(f"{name}_torso", (0.40 * s, 0.24 * s, 0.50 * s), c, M[st["torso"]], offset=(0, 0, 0.215 * s)), "spine")
        part(cyl(f"{name}_neck", 0.045 * s, 0.09 * s, (0, 0, 0), c, M[st["head"]], 'Z', 10), "head", (0, 0, 0.02 * s))
        part(sphere(f"{name}_head", 0.108 * s, (0, 0, 0), c, M[st["head"]], 20, scale=(0.92, 1.0, 1.1)), "head", (0, 0.012 * s, 0.135 * s))
        for sd, sx in (('L', -1), ('R', 1)):
            part(capsule(f"{name}_thigh{sd}", 0.086 * s, 0.070 * s, self.L1, c, M[st["legs"]]), "hip" + sd)
            part(capsule(f"{name}_shin{sd}", 0.068 * s, 0.058 * s, self.L2, c, M[st["legs"]]), "knee" + sd)
            part(rbox(f"{name}_foot{sd}", (0.10 * s, 0.27 * s, 0.085 * s), c, M[st["shoes"]], offset=(0, 0.07 * s, -0.0375 * s)), "ankle" + sd)
            part(capsule(f"{name}_uparm{sd}", 0.064 * s, 0.054 * s, self.A1, c, M[st["arms"]]), "sh" + sd)
            part(capsule(f"{name}_forearm{sd}", 0.054 * s, 0.044 * s, self.A2, c, M[st["arms"]]), "el" + sd)
            h = make_hand(f"{name}_hand{sd}", c, M[st["hands"]], sx, st.get("hand_thick", 1.0))
            h.scale = (s, s, s)
            part(h, "wr" + sd)
            setattr(self, "hand" + sd, h)
            if st.get("cuff"):
                part(cyl(f"{name}_cuff{sd}", 0.053 * s, 0.045 * s, (0, 0, 0), c, M[st["cuff"]], 'Z', 12), "el" + sd, (0, 0, -self.A2 + 0.02))
            if st.get("ankle_band"):
                part(cyl(f"{name}_ankleband{sd}", 0.066 * s, 0.035 * s, (0, 0, 0), c, M[st["ankle_band"]], 'Z', 12), "knee" + sd, (0, 0, -self.L2 + 0.09))
            if st.get("arm_band"):
                part(cyl(f"{name}_armband{sd}", 0.064 * s, 0.03 * s, (0, 0, 0), c, M[st["arm_band"]], 'Z', 12), "sh" + sd, (0, 0, -0.14 * s))
        hem = st["hem"]                                   # (rx, ry) at the hem, hem height below the hip joint
        part(frustum(f"{name}_coat_hem", (0.150 * s, 0.085 * s), (hem[0] * s, hem[1] * s), 0.34 * s, -hem[2] * s, c, M[st["torso"]]), "skirt")
        self._extras(st, part)

    def _extras(self, st, part):
        n, c, s = self.name, self.c, self.s
        kind = st["kind"]
        if kind == "rider":
            for k, z in enumerate((0.13, 0.27)):
                part(rbox(f"{n}_band{k}", (0.415 * s, 0.255 * s, 0.04 * s), c, M["reflective"], sub=2, offset=(0, 0, z * s)), "spine")
            part(sphere(f"{n}_helmet", 0.128 * s, (0, 0, 0), c, M["helmet"], 20, scale=(0.95, 1.12, 0.78)), "head", (0, 0.0, 0.185 * s))
            part(box(f"{n}_helmet_peak", (0.16 * s, 0.07 * s, 0.012 * s), (0, 0, 0), c, M["helmet"], 0.004), "head", (0, 0.135 * s, 0.155 * s))
            part(box(f"{n}_helmet_strip", (0.03 * s, 0.10 * s, 0.02 * s), (0, 0, 0), c, M["reflective"], 0.004), "head", (0, -0.115 * s, 0.215 * s))
            # insulated cube bag: the delivery-rider silhouette
            part(box(f"{n}_bag", (0.42 * s, 0.30 * s, 0.44 * s), (0, 0, 0), c, M["bag"], 0.025), "spine", (0, -0.275 * s, 0.24 * s))
            part(box(f"{n}_bag_stripe", (0.425 * s, 0.305 * s, 0.05 * s), (0, 0, 0), c, M["reflective"], 0.006), "spine", (0, -0.275 * s, 0.30 * s))
            part(box(f"{n}_bag_lid", (0.43 * s, 0.31 * s, 0.03 * s), (0, 0, 0), c, M["black"], 0.008), "spine", (0, -0.275 * s, 0.465 * s))
            for sx in (-1, 1):
                part(box(f"{n}_strap{sx}", (0.045 * s, 0.26 * s, 0.03 * s), (0, 0, 0), c, M["black"], 0.006), "spine", (sx * 0.12 * s, -0.02 * s, 0.455 * s))
        elif kind == "stranger":
            for sx in (-1, 1):                                # lapels and a row of buttons: reads as an overcoat
                lp = box(f"{n}_lapel{sx}", (0.07 * s, 0.02 * s, 0.24 * s), (0, 0, 0), c, M["coat_dark"], 0.006)
                part(lp, "spine", (sx * 0.055 * s, 0.118 * s, 0.33 * s))
                lp.rotation_euler = (0.0, sx * 0.30, 0.0)
            for k in range(3):
                part(cyl(f"{n}_button{k}", 0.014 * s, 0.012 * s, (0, 0, 0), c, M["brass"], 'Y', 10), "spine", (0.03 * s, 0.128 * s, (0.02 + 0.09 * k) * s))
            sc = torus(f"{n}_scarf", 0.075 * s, 0.038 * s, c, M["scarf"], major=20, minor=8, axis='Z')
            part(sc, "head", (0, 0.005, 0.0))
            part(rbox(f"{n}_scarf_end", (0.085 * s, 0.035 * s, 0.26 * s), c, M["scarf"]), "spine", (0.07 * s, 0.125 * s, 0.33 * s))
            part(cyl(f"{n}_hat_brim", 0.155 * s, 0.014 * s, (0, 0, 0), c, M["hat"], 'Z', 24), "head", (0, 0.015 * s, 0.205 * s))
            part(cyl(f"{n}_hat_crown", 0.108 * s, 0.085 * s, (0, 0, 0), c, M["hat"], 'Z', 24, r2=0.095 * s), "head", (0, 0.012 * s, 0.25 * s))
            # walking stick lives in the right fist, shaft along the hand's X axis
            g = GRIP_OFF * s
            cane = tube(f"{n}_cane", (0.05, g.y, g.z), (-0.84, g.y, g.z), 0.011, c, M["wood"], 10)
            cane.parent = self.J["wrR"]
            f = tube(f"{n}_cane_ferrule", (-0.80, g.y, g.z), (-0.845, g.y, g.z), 0.0125, c, M["brass"], 10)
            f.parent = self.J["wrR"]
            k = sphere(f"{n}_cane_knob", 0.024, (0.06, g.y, g.z), c, M["brass"], 12)
            k.parent = self.J["wrR"]
            self.cane_len = 0.845
        elif kind == "neighbour":
            part(hood_shell(f"{n}_hood", 0.142 * s, c, M["raincoat"]), "head", (0, -0.014 * s, 0.14 * s))
            part(box(f"{n}_coat_placket", (0.035 * s, 0.012 * s, 0.56 * s), (0, 0, 0), c, M["raincoat_dark"], 0.004), "spine", (0, 0.124 * s, 0.14 * s))
            self.bags = {}
            for sd, sx in (('L', -1), ('R', 1)):
                self.bags[sd] = make_bag(f"{n}_bag{sd}", c, sx)
                self.bags[sd].parent = self.J["wr" + sd]
                self.bags[sd].location = GRIP_OFF * s

    # ------------------------------------------------------------------ posing
    def solve(self, P):
        """Pose spec -> {joint: (location or None, Euler)} plus useful world matrices in self.last."""
        s = self.s
        root = Vector(P["root"])
        Rr = Rz(P.get("yaw", 0.0)) @ Rx(-P.get("lean", 0.0)) @ Ry(P.get("roll", 0.0))
        out = {"root": (root, Rr.to_euler())}
        fwd = Rr @ Vector((0, 1, 0))
        lift = 0.0
        for sd in ('L', 'R'):
            H = root + Rr @ self.hip_off[sd]
            sole = Vector(P["foot" + sd])
            A = sole + Vector((0, 0, self.ankle_h))
            Rh, th = ik2(H, A, self.L1, self.L2, fwd + Vector((0, 0, 0.15)))
            out["hip" + sd] = (None, (Rr.inverted() @ Rh).to_euler())
            d = Rr.inverted() @ (Rh @ Vector((0, 0, -1)))
            lift = max(lift, math.atan2(d.y, -d.z))
            out["knee" + sd] = (None, Euler((th, 0, 0)))
            Rshin = Rh @ Rx(th)
            Rfoot = Rz(P.get("fyaw" + sd, P.get("yaw", 0.0))) @ Rx(-P.get("fpitch" + sd, 0.0))
            out["ankle" + sd] = (None, (Rshin.inverted() @ Rfoot).to_euler())
        out["skirt"] = (None, Euler((0.55 * max(0.0, lift - 0.15), 0, 0)))
        bend, twist, side = P.get("spine", (0.0, 0.0, 0.0))
        Rs_l = Rz(twist) @ Rx(-bend) @ Ry(side)
        Rs = Rr @ Rs_l
        sp = root + Rr @ self.spine_off
        out["spine"] = (None, Rs_l.to_euler())
        hp, hy, ht = P.get("head", (0.0, 0.0, 0.0))
        out["head"] = (None, (Rz(hy) @ Rx(-hp) @ Ry(ht)).to_euler())
        self.last = {"Rs": Rs, "sp": sp, "Rr": Rr, "root": root}
        for sd, sx in (('L', -1), ('R', 1)):
            S = sp + Rs @ self.sh_off[sd]
            arm = P.get("arm" + sd, {"fk": (0.0, 0.08, 0.15, 0.0)})
            wrist_local = None
            if "fk" in arm:
                sw, ab, el, tw = arm["fk"]
                Rsh_l = Ry(sx * ab) @ Rx(sw) @ Rz(tw)
                Rsh = Rs @ Rsh_l
                th = el
                Rhand_l = arm.get("wrist", Rz(sx * math.radians(80)))
            else:
                if "grip" in arm:
                    G, Rhand = arm["grip"]
                    W = Vector(G) - Rhand @ (GRIP_OFF * s)
                else:
                    W, Rhand = Vector(arm["ik"]), arm.get("R")
                pole = Rs @ Vector(arm.get("pole", (sx * 0.5, -1.0, -0.4)))
                Rsh, th = ik2(S, W, self.A1, self.A2, pole)
                Rsh_l = Rs.inverted() @ Rsh
                Rfore = Rsh @ Rx(th)
                Rhand_l = (Rfore.inverted() @ Rhand) if Rhand is not None else Rz(sx * math.radians(80))
            out["sh" + sd] = (None, Rsh_l.to_euler())
            out["el" + sd] = (None, Euler((th, 0, 0)))
            out["wr" + sd] = (None, Rhand_l.to_euler())
            Rfore = Rsh @ Rx(th)
            wpos = S + Rsh @ Vector((0, 0, -self.A1)) + Rfore @ Vector((0, 0, -self.A2))
            self.last["wr" + sd] = (wpos, Rfore @ Rhand_l)
        out["_grip"] = (P.get("gripL", 0.0), P.get("gripR", 0.0))
        return out

    def bake(self, pose_fn):
        frames = sample_frames()
        acc = {}
        grips = ([], [])
        for f in frames:
            out = self.solve(pose_fn(f - 1))
            for jn, (loc, eul) in out.items():
                if jn == "_grip":
                    grips[0].append(loc)
                    grips[1].append(eul)
                    continue
                a = acc.setdefault(jn, ([], [], [], [], [], []))
                a[0].append(eul.x)
                a[1].append(eul.y)
                a[2].append(eul.z)
                if loc is not None:
                    a[3].append(loc.x)
                    a[4].append(loc.y)
                    a[5].append(loc.z)
        for jn, a in acc.items():
            ob = self.J[jn]
            for k in range(3):
                set_fcurve(ob, "rotation_euler", k, frames, a[k])
            if a[3]:
                for k in range(3):
                    set_fcurve(ob, "location", k, frames, a[3 + k])
        for hand, g in ((self.handL, grips[0]), (self.handR, grips[1])):
            set_fcurve(hand.data.shape_keys, 'key_blocks["grip"].value', 0, frames, g)


def make_bag(name, c, sx):
    """Paper carrier bag hanging from a fist: origin at the handle."""
    e = empty(name, (0, 0, 0), c, size=0.1)
    b = box(name + "_body", (0.16, 0.30, 0.36), (0, 0, -0.34), c, M["paper"], 0.012)
    b.parent = e
    for k, y in enumerate((-0.07, 0.07)):
        t = tube(f"{name}_handle{k}", (0.0, y, -0.16), (0.0, y * 0.25, 0.0), 0.004, c, M["paper"], 5)
        t.parent = e
    lo = cyl(name + "_loaf", 0.035, 0.34, (0.0, -0.06, -0.12), c, M["wood"], 'Z', 10)
    lo.rotation_euler = (0.12, 0.1 * sx, 0)
    lo.parent = e
    g = sphere(name + "_greens", 0.07, (0.0, 0.07, -0.15), c, M["raincoat"] if False else M["hivis"], 10, scale=(0.8, 1.1, 0.9))
    g.parent = e
    return e


STYLES = {
    "rider": dict(kind="rider", hem=(0.215, 0.142, 0.10), torso="hivis", arms="hivis", legs="trouser", shoes="boot", hands="glove", head="skin",
                  hand_thick=1.3, cuff="reflective", ankle_band="reflective", arm_band="reflective"),
    "stranger": dict(kind="stranger", hem=(0.255, 0.205, 0.26), torso="coat", arms="coat", legs="trouser", shoes="shoe_old", hands="skin", head="skin"),
    "neighbour": dict(kind="neighbour", hem=(0.265, 0.205, 0.24), torso="raincoat", arms="raincoat", legs="jeans", shoes="welly", hands="skin", head="skin"),
}
