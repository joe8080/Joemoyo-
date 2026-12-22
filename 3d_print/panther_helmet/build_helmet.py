#!/usr/bin/env python3
"""
NIGHTCLAW - an original panther-warrior helmet (adult, wearable), black shell + lime inlays.

Built with Blender's Python API (bpy). Everything is parametric: change SCALE to resize.

    pip install bpy numpy trimesh lxml networkx
    python3 build_helmet.py            # full build: .blend, 3MF kits, STLs, previews
    python3 build_helmet.py --quick    # fast low-res look check (previews only)

Coordinates (millimetres): +Y = face/front, +Z = up, origin = centre of head at eye level.
"""
import math
import os
import sys
import time
import zipfile

import bpy
import bmesh  # noqa: E402 (must follow bpy)
import numpy as np
from mathutils import Matrix, Vector

QUICK = "--quick" in sys.argv
NO_RENDER = "--no-render" in sys.argv
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "print_files")
PREV = os.path.join(HERE, "previews")

# ----------------------------------------------------------------------------- parameters
SCALE = 1.00            # 1.00 fits head circumference ~56-60 cm. 1.04 for 60-63 cm.
T_WALL = 4.0            # shell wall thickness
AX, AYF, AYB = 99.0, 116.0, 122.0   # outer half-width, front depth, back depth
AZT, AZB = 128.0, 215.0              # crown height above eye line, lower taper control
Z_RIM = -125.0                       # bottom opening plane

SN_H, SN_WA, SN_WE, SN_E = 19.0, 0.36, 0.27, -0.37   # muzzle: height, widths, elevation
INLAY_DEPTH = 1.8       # how deep lime parts sit in the black shell
INLAY_PROUD = 1.2       # how far lime parts stand above the surface
CLEAR = 0.25            # side clearance between inlay and channel
FLOOR_CLEAR = 0.15

FIN_W = 6.0             # crest blade thickness
FINS = [                # name, roll angle (deg), height, start/end pitch (deg)
    ("centre", 0.0, 6.5, 32.0, 160.0),
    ("left", 17.0, 4.5, 50.0, 131.0),
    ("right", -17.0, 4.5, 50.0, 131.0),
]
EYE_X, EYE_Z, EYE_W, EYE_HU, EYE_HL, EYE_TILT = 36.0, 2.0, 27.0, 7.5, 6.0, 19.0
EYE_FRAME = 4.0

Z_CUT, Y_CUT = 35.0, 10.0   # seam planes for the print kits
PIN_D = 2.2                 # holes for 1.75 mm filament off-cuts used as alignment pins
MAG_D, MAG_T = 6.3, 3.2     # pockets for 6 x 3 mm disc magnets (front/back clamshell seam)

SUB_OUT = 6 if QUICK else 8
SUB_IN = 5 if QUICK else 6


# ----------------------------------------------------------------------------- math helpers
def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def sstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def ang(d):
    return np.arctan2(d[:, 0], d[:, 1]), np.arcsin(np.clip(d[:, 2], -1, 1))


def seg_dist(a, e, A, B):
    pa = np.stack([a - A[0], e - A[1]], 1)
    ba = np.array([B[0] - A[0], B[1] - A[1]])
    h = np.clip((pa @ ba) / (ba @ ba), 0, 1)
    return np.linalg.norm(pa - h[:, None] * ba, axis=1)


def base_r(d):
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    ay = np.where(y >= 0, AYF, AYB)
    az = np.where(z >= 0, AZT, AZB)
    return 1.0 / np.sqrt((x / AX) ** 2 + (y / ay) ** 2 + (z / az) ** 2)


def ridge(dist, sd, h, w_lo, w_hi):
    """Hard-edged ridge: steep on the low side (sd < 0), long slope on the high side."""
    w = np.where(sd < 0, w_lo, w_hi)
    return h * (1 - sstep(dist / w))


def poly_dist(a, e, pts):
    """Distance to a polyline in (azimuth, elevation) + signed 'above the line' flag."""
    best, sd = np.full(len(a), 9.0), np.zeros(len(a))
    for A, B in zip(pts[:-1], pts[1:]):
        dd = seg_dist(a, e, A, B)
        t = np.clip((a - A[0]) / (B[0] - A[0] + 1e-9), 0, 1)
        side = e - (A[1] + t * (B[1] - A[1]))
        sd = np.where(dd < best, side, sd)
        best = np.minimum(best, dd)
    return best, sd


BROW = [(0.06, 0.095), (0.86, 0.345), (1.33, 0.56)]
JAW = [(0.28, -0.86), (0.95, -0.70), (1.36, -0.42)]


def smooth_r(d):
    """Large forms - the inner wall follows these so the wall stays thin and even."""
    al, ep = ang(d)
    a = np.abs(al)
    muzzle = SN_H * np.exp(-(((al / SN_WA) ** 2 + ((ep - SN_E) / SN_WE) ** 2)) ** 2.0)
    bridge = 9.0 * np.exp(-(al / 0.17) ** 2) * sstep((ep + 0.45) / 0.15) * sstep((0.40 - ep) / 0.30)
    chin = 6.0 * np.exp(-((al / 0.30) ** 2 + ((ep + 0.70) / 0.14) ** 2))
    socket = -4.5 * np.exp(-(((a - 0.37) / 0.30) ** 2 + ((ep - 0.01) / 0.13) ** 2))
    hollow = -3.2 * np.exp(-(((a - 0.82) / 0.30) ** 2 + ((ep + 0.42) / 0.20) ** 2))
    temple = -2.5 * np.exp(-(((a - 1.15) / 0.32) ** 2 + ((ep - 0.30) / 0.26) ** 2))
    return base_r(d) + muzzle + bridge + chin + socket + hollow + temple


def detail_r(d):
    """Hard-surface character: brow visor, cheekbones, jaw guard, panel lines (outside only)."""
    al, ep = ang(d)
    a = np.abs(al)
    bd, bs = poly_dist(a, ep, BROW)
    brow = ridge(bd, bs, 7.0, 0.045, 0.14) * sstep((1.5 - a) / 0.25)
    cd, cs = poly_dist(a, ep, [CHEEK_A, CHEEK_B])
    cheek = ridge(cd, cs, 4.0, 0.05, 0.10)
    jd, js = poly_dist(a, ep, JAW)
    jaw = ridge(jd, -js, 3.5, 0.045, 0.11)
    u = (ep - (SN_E - 0.02)) / 0.12
    nose = 2.2 * sstep((0.10 * u - a) / 0.02 + 0.5) * sstep(u / 0.12) * sstep((1 - u) / 0.12)
    g1 = seg_dist(a, ep, (0.0, SN_E - 0.025), (0.0, SN_E - 0.12))
    g2 = seg_dist(a, ep, (0.0, SN_E - 0.12), (0.20, SN_E - 0.18))
    mouth = -1.6 * np.exp(-(np.minimum(g1, g2) / 0.015) ** 2)
    # panel lines: clamshell seam, two neck plates at the back, rim band
    rs = base_r(d)
    seam = -1.1 * np.exp(-((rs * d[:, 1] - Y_CUT) / 1.3) ** 2)
    back = sstep((a - 1.45) / 0.1)
    plates = -1.2 * back * (np.exp(-((ep + 0.30) / 0.012) ** 2) + np.exp(-((ep + 0.60) / 0.012) ** 2))
    band = 1.8 * sstep((Z_RIM + 9.0 - rs * d[:, 2]) / 1.5)
    return brow + cheek + jaw + nose + mouth + seam + plates + band


def outer_r(d):
    return smooth_r(d) + detail_r(d)


def radial_cos(rf, d, h=2e-3):
    up = np.where(np.abs(d[:, 2:3]) < 0.9, np.array([[0, 0, 1.0]]), np.array([[1.0, 0, 0]]))
    t1 = unit(np.cross(up, d))
    t2 = np.cross(d, t1)
    r0 = rf(d)
    g1 = (rf(unit(d + h * t1)) - rf(unit(d - h * t1))) / (2 * h)
    g2 = (rf(unit(d + h * t2)) - rf(unit(d - h * t2))) / (2 * h)
    return r0 / np.sqrt(r0 ** 2 + g1 ** 2 + g2 ** 2)


def inner_r(d):
    return smooth_r(d) - T_WALL / np.maximum(radial_cos(smooth_r, d), 0.55)


CHEEK_A, CHEEK_B = (0.52, -0.15), (1.22, -0.02)   # lime cheek blade path (azimuth, elevation)
CHEEK_W, CHEEK_H = 5.0, 2.2


def dir_ae(al, ep):
    return np.array([math.sin(al) * math.cos(ep), math.cos(al) * math.cos(ep), math.sin(ep)])


def cheek_frame(s):
    """Great-circle frame of a cheek blade: plane normal n, start dir e1, in-plane perp e2, arc angle."""
    d1, d2 = dir_ae(s * CHEEK_A[0], CHEEK_A[1]), dir_ae(s * CHEEK_B[0], CHEEK_B[1])
    n = unit(np.cross(d1, d2))
    e2 = unit(d2 - (d2 @ d1) * d1)
    return n, d1, e2, math.acos(float(d1 @ d2))


def cheek_bumps(d):
    p = d * outer_r(d)[:, None]
    out = np.zeros(len(d))
    for s in (-1, 1):
        n, e1, e2, th = cheek_frame(s)
        t = np.arctan2(d @ e2, d @ e1) / th
        win = sstep(t / 0.3) * sstep((1 - t) / 0.3)
        out += CHEEK_H * win * np.exp(-((p @ n) / (CHEEK_W * 0.57)) ** 4)
    return out


def cheek_slab(s, w, grow=0.0):
    n, e1, e2, th = cheek_frame(s)
    pts = []
    for k in (-w / 2, w / 2):
        pts.append(k * n)
        for t in np.linspace(-grow, th + grow, 24):
            pts.append(k * n + 300 * (math.cos(t) * e1 + math.sin(t) * e2))
    return hull_obj("cheekslab", pts)


def fin_plane(roll_deg):
    """Blade plane: passes through the crown at this roll angle, square to the surface."""
    if roll_deg == 0:
        return np.array([1.0, 0, 0]), 0.0
    s = 1.0 if roll_deg > 0 else -1.0
    phi = math.radians(abs(roll_deg))
    tau = math.atan(math.tan(phi) * (AZT / AX) ** 2)
    dP = np.array([[math.sin(phi), 0.0, math.cos(phi)]])
    P = base_r(dP)[0] * dP[0]
    n = np.array([math.cos(tau), 0.0, -math.sin(tau)])
    c = float(n @ P)
    return np.array([s * n[0], 0.0, n[2]]), c


def fin_bumps(d):
    p = d * outer_r(d)[:, None]
    psi = np.degrees(np.arctan2(d[:, 2], d[:, 1]))
    out = np.zeros(len(d))
    for _, roll, h, p0, p1 in FINS:
        n, c = fin_plane(roll)
        dist = p @ n - c
        win = sstep((psi - p0) / 22.0) * sstep((p1 - psi) / 22.0)
        out += h * win * np.exp(-(dist / (FIN_W * 0.57)) ** 4)
    return out


def raised_r(d):
    return outer_r(d) + INLAY_PROUD + fin_bumps(d) + cheek_bumps(d)


def floor_r(d):
    return outer_r(d) - INLAY_DEPTH


def floor2_r(d):
    return outer_r(d) - INLAY_DEPTH + FLOOR_CLEAR


# ----------------------------------------------------------------------------- blender helpers
def link(ob):
    bpy.context.scene.collection.objects.link(ob)
    return ob


def kill(*obs):
    for ob in obs:
        me = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if me.users == 0:
            bpy.data.meshes.remove(me)


def eval_mesh(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return bpy.data.meshes.new_from_object(ob.evaluated_get(dg))


def radial_obj(name, rf, sub, decimate=None):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=sub, radius=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    n = len(me.vertices)
    co = np.empty(n * 3)
    me.vertices.foreach_get("co", co)
    d = unit(co.reshape(-1, 3))
    me.vertices.foreach_set("co", (d * rf(d)[:, None]).ravel())
    me.update()
    ob = link(bpy.data.objects.new(name, me))
    if decimate:
        m = ob.modifiers.new("d", "DECIMATE")
        m.ratio = decimate
        me2 = eval_mesh(ob)
        ob.modifiers.remove(m)
        ob.data = me2
        bpy.data.meshes.remove(me)
    return ob


def hull_obj(name, pts):
    bm = bmesh.new()
    for p in pts:
        bm.verts.new(tuple(float(c) for c in p))
    bmesh.ops.convex_hull(bm, input=bm.verts)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return link(bpy.data.objects.new(name, me))


def box_obj(name, centre, axes, half):
    c = np.asarray(centre, float)
    pts = []
    for i in (-1, 1):
        for j in (-1, 1):
            for k in (-1, 1):
                pts.append(c + i * half[0] * np.asarray(axes[0]) + j * half[1] * np.asarray(axes[1])
                           + k * half[2] * np.asarray(axes[2]))
    return hull_obj(name, pts)


def aabb_obj(name, lo, hi):
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    return box_obj(name, (lo + hi) / 2, np.eye(3), (hi - lo) / 2)


def boolean(a, b, op, name=None, keep_a=False, keep_b=False):
    res = None
    for solver in ("MANIFOLD", "EXACT"):
        m = a.modifiers.new("b", "BOOLEAN")
        m.operation = op
        m.object = b
        try:
            m.solver = solver
        except TypeError:
            a.modifiers.remove(m)
            continue
        me = eval_mesh(a)
        a.modifiers.remove(m)
        if len(me.polygons) > 0 and is_manifold(me):
            res = me
            break
        bpy.data.meshes.remove(me)
    if res is None:
        raise RuntimeError(f"boolean {op} failed: {a.name} / {b.name}")
    ob = link(bpy.data.objects.new(name or a.name, res))
    res.name = ob.name
    if not keep_a:
        kill(a)
    if not keep_b:
        kill(b)
    return ob


def is_manifold(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    ok = all(len(e.link_faces) == 2 for e in bm.edges)
    bm.free()
    return ok


def copy_obj(ob, name):
    return link(bpy.data.objects.new(name, ob.data.copy()))


def mirror_x(ob, name):
    c = copy_obj(ob, name)
    bm = bmesh.new()
    bm.from_mesh(c.data)
    for v in bm.verts:
        v.co.x = -v.co.x
    bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bm.to_mesh(c.data)
    bm.free()
    return c


def transform(ob, M):
    ob.data.transform(Matrix(M.tolist()) if isinstance(M, np.ndarray) else M)
    ob.data.update()


def np_mesh(ob):
    me = ob.data
    me.calc_loop_triangles()
    v = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", v)
    t = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("vertices", t)
    return v.reshape(-1, 3), t.reshape(-1, 3)


# ----------------------------------------------------------------------------- part builders
def wedge(p0, p1, grow=0.0):
    """Pie slice around the X axis between two pitch angles (front=0, top=90, back=180)."""
    pts = []
    for x in (-300, 300):
        pts.append((x, 0, 0))
        for a in np.linspace(math.radians(p0 - grow), math.radians(p1 + grow), 40):
            pts.append((x, 300 * math.cos(a), 300 * math.sin(a)))
    return hull_obj("wedge", pts)


def fin_slab(roll, p0, p1, w, grow=0.0):
    n, c = fin_plane(roll)
    ey = np.array([0, 1.0, 0])
    e3 = np.cross(n, ey)
    slab = box_obj("slab", n * c, (n, ey, e3), (w / 2, 300, 300))
    return boolean(slab, wedge(p0, p1, grow), "INTERSECT", "slabwedge")


def eye_frame_axes(s):
    a = unit(np.array([s * EYE_X, 113.0, EYE_Z]))
    u = unit(np.cross(a, [0, 0, 1.0]))
    v = np.cross(u, a)
    return a, u, v


def eye_prism(s, grow, name):
    a, u, v = eye_frame_axes(s)
    w, hu, hl = EYE_W + grow, EYE_HU + grow, EYE_HL + grow
    t = math.radians(EYE_TILT)
    pts = []
    for p in np.linspace(-w, w, 33):
        f = max(1 - (p / w) ** 2, 0.0) ** 0.8
        for q in (hu * f * (1 + 0.22 * p / w), -hl * f * (1 - 0.15 * p / w)):
            pp = p * math.cos(t) - q * math.sin(t)
            qq = p * math.sin(t) + q * math.cos(t)
            for rho in (40.0, 240.0):
                pts.append(rho * a + s * pp * u + qq * v)
    return hull_obj(name, pts)


EAR = dict(W=25.0, T=7.5, H=40.0, sink=15.0, roll=39.0, y=-27.0, tilt=30.0, pitch=24.0, yaw=-25.0)


def ear_blob(name, sx, sy, sz, off=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=1.0)
    for vtx in bm.verts:
        x, y, z = vtx.co.x * sx + off[0], vtx.co.y * sy + off[1], vtx.co.z * sz + off[2]
        t = min(max((z / EAR["H"] + 1) / 2, 0.0), 1.0)
        vtx.co = (x * (1 - 0.86 * t ** 1.4), y * (1 - 0.5 * t), z)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return link(bpy.data.objects.new(name, me))


def ear_matrix():
    E = EAR
    R = (Matrix.Rotation(math.radians(E["tilt"]), 4, "Y") @ Matrix.Rotation(math.radians(E["pitch"]), 4, "X")
         @ Matrix.Rotation(math.radians(E["yaw"]), 4, "Z"))
    d = unit(np.array([[math.sin(math.radians(E["roll"])), E["y"] / 125.0, math.cos(math.radians(E["roll"]))]]))
    surf = outer_r(d)[0] * d[0]
    up = np.array(R @ Vector((0, 0, 1)))
    pos = surf + (E["H"] - E["sink"]) * up
    return Matrix.Translation(Vector(pos.tolist())) @ R, R


def build_ears():
    """Returns (black ears L+R, lime liners L, R, liner front directions)."""
    M, R = ear_matrix()
    body = ear_blob("ear", EAR["W"], EAR["T"], EAR["H"])
    cup_big = ear_blob("cupB", 15.5, 8.5, 24.0, (0, 6.0, 1.0))
    cup_small = ear_blob("cupS", 15.5 * 0.80, 8.5 * 0.84, 24.0 * 0.86, (0, 6.0, 1.0))
    liner = boolean(body, cup_big, "INTERSECT", "liner", keep_a=True, keep_b=True)
    liner = boolean(liner, cup_small, "DIFFERENCE", "liner")
    black = boolean(body, cup_big, "DIFFERENCE", "ear_black")
    for ob in (black, liner):
        transform(ob, M)
    front = np.array(R @ Vector((0, 1, 0)))
    return black, mirror_x(black, "ear_black_R"), liner, mirror_x(liner, "liner_R"), front


def vent_boxes():
    obs = []
    for s in (-1, 1):
        for i, (ep, fan) in enumerate(((-0.30, -9), (-0.37, 0), (-0.44, 9))):
            al = s * 0.40
            d = np.array([[math.sin(al) * math.cos(ep), math.cos(al) * math.cos(ep), math.sin(ep)]])
            r = outer_r(d)[0]
            rh = d[0]
            t = unit(np.cross([0, 0, 1.0], rh))
            sv = np.cross(rh, t)
            f = math.radians(fan) * s
            t2 = t * math.cos(f) + sv * math.sin(f)
            s2 = -t * math.sin(f) + sv * math.cos(f)
            obs.append(box_obj(f"vent{s}{i}", rh * r, (rh, t2, s2), (30, 10 - 1.2 * i, 1.6)))
    return obs


def find_inner(c0, a, b, theta):
    """Point on the inner wall inside a seam plane, at in-plane angle theta."""
    dirv = math.sin(theta) * np.asarray(a, float) + math.cos(theta) * np.asarray(b, float)
    lo, hi = 20.0, 260.0
    for _ in range(50):
        mid = (lo + hi) / 2
        p = np.asarray(c0, float) + mid * dirv
        if np.linalg.norm(p) < inner_r(unit(p[None, :]))[0]:
            lo = mid
        else:
            hi = mid
    return np.asarray(c0, float) + lo * dirv, dirv


def _sym(pairs):
    return [(sg * dg, kind) for sg in (1, -1) for dg, kind in pairs]


SEAMS = {   # in-plane angles (deg) of alignment pins / magnets on each seam
    "Z": dict(c0=(0, 0, Z_CUT), a=(1, 0, 0), b=(0, 1, 0), n=(0, 0, 1), feats=_sym([(48, "pin"), (128, "pin")])),
    "Y": dict(c0=(0, Y_CUT, 0), a=(1, 0, 0), b=(0, 0, 1), n=(0, 1, 0),
              feats=_sym([(32, "magnet"), (66, "pin"), (98, "magnet"), (121, "pin"), (143, "magnet")])),
    "X": dict(c0=(0, 0, 0), a=(0, 0, 1), b=(0, 1, 0), n=(1, 0, 0),
              feats=[(dg, "pin") for dg in (6, 52, 126, 152, 189, 214, -42)]),
}


def cyl(q, n, m, third, radius, half):
    pts = []
    for e in (-half, half):
        for k in range(24):
            an = 2 * math.pi * k / 24
            pts.append(q + e * n + radius * (math.cos(an) * m + math.sin(an) * third))
    return hull_obj("cyl", pts)


def pin_features(seams):
    bosses, holes = [], []
    for key in seams:
        S = SEAMS[key]
        n = np.asarray(S["n"], float)
        for dg, kind in S["feats"]:
            p, dirv = find_inner(S["c0"], S["a"], S["b"], math.radians(dg))
            m = -dirv
            third = np.cross(n, m)
            if kind == "magnet":
                bosses.append(box_obj("boss", p + m * 4.2, (n, m, third), (6.0, 5.4, 5.3)))
                holes.append(cyl(p + m * 5.1, n, m, third, MAG_D / 2, MAG_T))
            else:
                bosses.append(box_obj("boss", p + m * 2.9, (n, m, third), (8.0, 4.1, 4.5)))
                holes.append(cyl(p + m * 3.4, n, m, third, PIN_D / 2, 7.0))
    return bosses, holes


# ----------------------------------------------------------------------------- build
def build():
    t0 = time.time()
    log = lambda s: print(f"[{time.time() - t0:6.1f}s] {s}", flush=True)
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.scale_length = 0.001
    sc.unit_settings.length_unit = "MILLIMETERS"

    outer = radial_obj("outer", outer_r, SUB_OUT, decimate=None if QUICK else 0.42)
    inner = radial_obj("inner", inner_r, SUB_IN)
    floor = radial_obj("floor", floor_r, SUB_IN)
    floor2 = radial_obj("floor2", floor2_r, SUB_IN)
    raised = radial_obj("raised", raised_r, SUB_OUT)
    log(f"radial surfaces: outer {len(outer.data.polygons)} faces")

    lime = {}
    ear_l, ear_r, liner_l, liner_r, ear_front = build_ears()
    shell = boolean(outer, ear_l, "UNION", "shell", keep_a=True)
    shell = boolean(shell, ear_r, "UNION", "shell")
    for nm, ln in (("ear_liner_L", liner_l), ("ear_liner_R", liner_r)):
        lime[nm] = boolean(ln, outer, "DIFFERENCE", "LIME_" + nm, keep_b=True)
    kill(outer)
    shell = boolean(shell, inner, "DIFFERENCE", "shell")
    shell = boolean(shell, aabb_obj("bottom", (-400, -400, -500), (400, 400, Z_RIM)), "DIFFERENCE", "shell")
    log("hollow shell + ears")

    # crest blades
    for nm, roll, h, p0, p1 in FINS:
        cut = boolean(fin_slab(roll, p0, p1, FIN_W + 2 * CLEAR, grow=0.25), floor, "DIFFERENCE", "cut", keep_b=True)
        shell = boolean(shell, cut, "DIFFERENCE", "shell")
        part = boolean(fin_slab(roll, p0, p1, FIN_W), raised, "INTERSECT", "fin", keep_b=True)
        lime["crest_" + nm] = boolean(part, floor2, "DIFFERENCE", "LIME_crest_" + nm, keep_b=True)
    for s, side in ((1, "L"), (-1, "R")):
        cut = boolean(cheek_slab(s, CHEEK_W + 2 * CLEAR, grow=0.004), floor, "DIFFERENCE", "cut", keep_b=True)
        shell = boolean(shell, cut, "DIFFERENCE", "shell")
        part = boolean(cheek_slab(s, CHEEK_W), raised, "INTERSECT", "blade", keep_b=True)
        lime["cheek_blade_" + side] = boolean(part, floor2, "DIFFERENCE", "LIME_cheek_blade_" + side, keep_b=True)
    log("crest + cheek blades")

    # eyes: through-holes + lime frames
    for s, side in ((1, "L"), (-1, "R")):
        cut = boolean(eye_prism(s, EYE_FRAME + CLEAR, "ec"), floor, "DIFFERENCE", "cut", keep_b=True)
        shell = boolean(shell, cut, "DIFFERENCE", "shell")
        shell = boolean(shell, eye_prism(s, 0.0, "eh"), "DIFFERENCE", "shell")
        ring = boolean(eye_prism(s, EYE_FRAME, "ef"), eye_prism(s, 0.0, "eh"), "DIFFERENCE", "ring")
        ring = boolean(ring, raised, "INTERSECT", "ring", keep_b=True)
        lime["eye_frame_" + side] = boolean(ring, floor2, "DIFFERENCE", "LIME_eye_frame_" + side, keep_b=True)
    for v in vent_boxes():
        shell = boolean(shell, v, "DIFFERENCE", "shell")
    kill(floor, floor2, raised)
    shell.name = shell.data.name = "BLACK_shell"
    log(f"shell done: {len(shell.data.polygons)} faces")
    return shell, lime, ear_front, log


def make_kit(shell, seams, log):
    bosses, holes = pin_features(seams)
    s = copy_obj(shell, "kitshell")
    for b in bosses:
        s = boolean(s, b, "UNION", "kitshell")
    for h in holes:
        s = boolean(s, h, "DIFFERENCE", "kitshell")
    B = 400.0
    zs = [("top", Z_CUT, B), ("low", -B, Z_CUT)]
    ys = [("front", Y_CUT, B), ("back", -B, Y_CUT)]
    xs = [("L", 0.0, B), ("R", -B, 0.0)] if "X" in seams else [("", -B, B)]
    pieces = {}
    for zn, z0, z1 in zs:
        for yn, y0, y1 in ys:
            for xn, x0, x1 in xs:
                nm = "_".join(x for x in (zn, yn, xn) if x)
                box = aabb_obj("box", (x0, y0, z0), (x1, y1, z1))
                pieces[nm] = boolean(s, box, "INTERSECT", "BLACK_" + nm, keep_a=True)
    kill(s)
    log(f"kit {''.join(seams)}: {len(pieces)} shell pieces, {len(bosses)} pins/magnets")
    return pieces


# ----------------------------------------------------------------------------- export
def rot_to_z(v):
    v = Vector(np.asarray(v, float).tolist()).normalized()
    return v.rotation_difference(Vector((0, 0, 1))).to_matrix().to_4x4()


def laid_out(items, gap=12.0, row=520.0):
    """items: list of (name, obj, rotation matrix or None). Returns [(name, verts, tris)] on z=0."""
    out, x, y, rowh = [], 0.0, 0.0, 0.0
    for name, ob, R in items:
        v, t = np_mesh(ob)
        if R is not None:
            v = v @ np.array(R.to_3x3()).T
        lo, hi = v.min(0), v.max(0)
        if x + (hi[0] - lo[0]) > row and x > 0:
            x, y, rowh = 0.0, y + rowh + gap, 0.0
        v = v - lo + np.array([x, y, 0.0])
        x += hi[0] - lo[0] + gap
        rowh = max(rowh, hi[1] - lo[1])
        out.append((name, v * SCALE, t))
    return out


def write_3mf(path, meshes):
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n<resources>\n']
    for i, (name, v, t) in enumerate(meshes, 1):
        parts.append(f'<object id="{i}" name="{name}" type="model"><mesh><vertices>\n')
        parts.append("".join(f'<vertex x="{a:.4f}" y="{b:.4f}" z="{c:.4f}"/>\n' for a, b, c in v))
        parts.append("</vertices><triangles>\n")
        parts.append("".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in t))
        parts.append("</triangles></mesh></object>\n")
    parts.append("</resources>\n<build>\n")
    parts.extend(f'<item objectid="{i}"/>\n' for i in range(1, len(meshes) + 1))
    parts.append("</build>\n</model>\n")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", "".join(parts))


def write_stl(path, v, t):
    tri = v[t]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, tri
    with open(path, "wb") as f:
        f.write(b"NIGHTCLAW panther helmet".ljust(80, b" "))
        f.write(np.uint32(len(t)).tobytes())
        f.write(rec.tobytes())


def lime_print_items(lime, ear_front):
    """Lime parts turned to their print orientation. Crest blades are split at the clamshell seam."""
    items, temp = [], []
    for nm, ob in lime.items():
        if nm.startswith("crest_"):
            roll = dict((f[0], f[1]) for f in FINS)[nm[6:]]
            R = rot_to_z(fin_plane(roll)[0])
            for tag, lo, hi in (("front", Y_CUT + 0.15, 400.0), ("back", -400.0, Y_CUT - 0.15)):
                half = boolean(ob, aabb_obj("b", (-200, lo, -50), (200, hi, 400)), "INTERSECT",
                               f"LIME_{nm}_{tag}", keep_a=True)
                items.append((half.name, half, R))
                temp.append(half)
            continue
        elif nm.startswith("cheek_blade"):
            R = rot_to_z(cheek_frame(1 if nm.endswith("L") else -1)[0])
        elif nm.startswith("eye_frame"):
            R = rot_to_z(eye_frame_axes(1 if nm.endswith("L") else -1)[0])
        else:
            f = ear_front.copy()
            if nm.endswith("R"):
                f[0] = -f[0]
            R = rot_to_z(f)
        items.append((ob.name, ob, R))
    return items, temp


# ----------------------------------------------------------------------------- render
def material(name, rgb, rough, emit=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    if emit:
        b.inputs["Emission Color"].default_value = (*rgb, 1)
        b.inputs["Emission Strength"].default_value = emit
    m.diffuse_color = (*rgb, 1)
    return m


def render_views(shell, lime):
    sc = bpy.context.scene
    black = material("Black PLA", (0.010, 0.010, 0.012), 0.30)
    lime_m = material("Lime PLA", (0.36, 1.0, 0.02), 0.4, emit=0.9)
    for ob, mat in [(shell, black)] + [(o, lime_m) for o in lime.values()]:
        ob.data.materials.clear()
        ob.data.materials.append(mat)
        for p in ob.data.polygons:
            p.use_smooth = True
        ob.data.set_sharp_from_angle(angle=math.radians(32))
    bpy.ops.mesh.primitive_plane_add(size=6000, location=(0, 0, Z_RIM))
    floor = bpy.context.active_object
    floor.data.materials.append(material("floor", (0.05, 0.05, 0.055), 0.35))
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.10, 0.11, 0.12, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = 0.9
    sc.world = w
    for loc, energy, size in (((-460, 480, 380), 1.6e7, 700), ((560, 300, 200), 9e6, 700), ((250, -600, 450), 1.4e7, 500), ((0, 250, 800), 6e6, 900)):
        ld = bpy.data.lights.new("L", "AREA")
        ld.energy, ld.size = energy, size
        lo = link(bpy.data.objects.new("L", ld))
        lo.location = loc
        lo.rotation_euler = (Vector((0, 0, 20)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    cd = bpy.data.cameras.new("cam")
    cd.lens, cd.clip_start, cd.clip_end = 75, 10, 20000
    cam = link(bpy.data.objects.new("cam", cd))
    sc.camera = cam
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 24 if QUICK else 64
    try:
        sc.cycles.use_denoising = True
    except Exception:
        pass
    sc.render.resolution_x = sc.render.resolution_y = 800 if QUICK else 1200
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "Standard"
    os.makedirs(PREV, exist_ok=True)
    views = {"front_three_quarter": (38, 12), "front": (0, 5), "side": (90, 6), "back_three_quarter": (148, 28), "top": (20, 72)}
    for name, (az, el) in views.items():
        a, e = math.radians(az), math.radians(el)
        pos = Vector((math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e))) * 1050
        tgt = Vector((0, 5, 5))
        cam.location = pos + tgt
        cam.rotation_euler = (tgt - cam.location).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = os.path.join(PREV, name + ("_quick" if QUICK else "") + ".png")
        bpy.ops.render.render(write_still=True)
    return floor


# ----------------------------------------------------------------------------- main
def main():
    shell, lime, ear_front, log = build()
    os.makedirs(OUT, exist_ok=True)
    if not QUICK:
        os.makedirs(os.path.join(OUT, "stl_kit256"), exist_ok=True)
        # assembled, as worn (shell + lime in place) - for viewing / big multi-colour printers
        asm = [(shell.name, np_mesh(shell))] + [(o.name, np_mesh(o)) for o in lime.values()]
        zmin = min(v[:, 2].min() for _, (v, t) in asm)
        write_3mf(os.path.join(OUT, "NightClaw_assembled_2colour.3mf"),
                  [(n, (v - [0, 0, zmin]) * SCALE, t) for n, (v, t) in asm])
        kits = {"kit256_A1_P1_X1": ("Z", "Y"), "kit180_A1mini": ("Z", "Y", "X")}
        for kname, seams in kits.items():
            pieces = make_kit(shell, seams, log)
            items = [(o.name, o, None) for o in pieces.values()]
            lime_items, temp = lime_print_items(lime, ear_front)
            items += lime_items
            meshes = laid_out(items)
            write_3mf(os.path.join(OUT, f"NightClaw_{kname}.3mf"), meshes)
            if kname.startswith("kit256"):
                for n, v, t in meshes:
                    write_stl(os.path.join(OUT, "stl_kit256", n + ".stl"), v, t)
                col = bpy.data.collections.new("Print kit 256mm bed")
                bpy.context.scene.collection.children.link(col)
                for i, o in enumerate(pieces.values()):
                    bpy.context.scene.collection.objects.unlink(o)
                    col.objects.link(o)
                col.hide_render = col.hide_viewport = True
            else:
                kill(*pieces.values())
            kill(*temp)
        log("exports written")
    if not NO_RENDER:
        render_views(shell, lime)
        log("previews rendered")
    if not QUICK:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "NightClaw_panther_helmet.blend"), compress=True)
        log("blend saved")


if __name__ == "__main__":
    main()
