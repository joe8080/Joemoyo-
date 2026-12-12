"""The rider's bicycle: worn orange frame, white mudguards, warm headlamp on a tilting bracket, red tail light."""
import bpy, bmesh, math
from mathutils import Vector, Matrix, Euler
from .common import *
from .materials import M

R_WHEEL = 0.34
WB = 1.05
STEER_LOC = Vector((0, 0.90, 0.70))
STEER_TILT = 0.321
LAMP_LOC = Vector((0, 0.955, 1.045))
GRIP_L = Vector((-0.25, 0.845, 1.012))
GRIP_R = Vector((0.25, 0.845, 1.012))
SADDLE = Vector((0, 0.20, 0.925))
PEDAL_R = Vector((0.13, 0.60, 0.30))
PEDAL_L = Vector((-0.13, 0.26, 0.30))
STEER_REST = Matrix.Translation(STEER_LOC) @ Matrix.Rotation(STEER_TILT, 4, 'X')
LAMP_REST = Matrix.Translation(LAMP_LOC)


def steer_matrix(steer):
    return Matrix.Translation(STEER_LOC) @ Matrix.Rotation(STEER_TILT, 4, 'X') @ Matrix.Rotation(steer, 4, 'Z')


def on_steer(p, steer):
    """Bike-root coordinates of a point that belongs to the steering assembly."""
    return steer_matrix(steer) @ (STEER_REST.inverted() @ Vector(p))


def lamp_frame(steer, tilt):
    """Bike-root matrix of the lamp (its +Y is the beam)."""
    return steer_matrix(steer) @ STEER_REST.inverted() @ LAMP_REST @ Matrix.Rotation(tilt, 4, 'X')


def root_matrix(pos, yaw, pitch=0.0, roll=0.0):
    return (Matrix.Translation(pos) @ Matrix.Rotation(yaw, 4, 'Z') @ Matrix.Rotation(pitch, 4, 'X')
            @ Matrix.Rotation(roll, 4, 'Y'))


def aim_lamp(Mroot, target, steer0=0.0):
    """Steer and tilt that put the beam centre on a world-space target."""
    target = Vector(target)
    steer, tilt = steer0, 0.0
    for _ in range(4):
        Ml = Mroot @ lamp_frame(steer, 0.0)
        local = Ml.inverted() @ target
        steer += math.atan2(-local.x, local.y) * 0.95
        Ml = Mroot @ lamp_frame(steer, 0.0)
        local = Ml.inverted() @ target
        tilt = math.atan2(local.z, math.hypot(local.x, local.y))
    return steer, tilt


def _wheel(name, c, parent):
    e = empty(name, (0, 0, 0), c, size=0.2)
    parts = [torus(name + "_tyre", 0.318, 0.022, c, M["rubber"], major=48, minor=8),
             torus(name + "_rim", 0.293, 0.011, c, M["steel"], major=48, minor=6),
             cyl(name + "_hub", 0.022, 0.10, (0, 0, 0), c, M["steel"], 'X', 12)]
    bm = bmesh.new()
    n = 20
    for k in range(n):
        a = 2 * math.pi * k / n
        side = 0.035 if k % 2 == 0 else -0.035
        a2 = a + (0.35 if (k // 2) % 2 == 0 else -0.35)
        p1 = Vector((side, 0.022 * math.cos(a2), 0.022 * math.sin(a2)))
        p2 = Vector((0.0, 0.285 * math.cos(a), 0.285 * math.sin(a)))
        d = p2 - p1
        r = bmesh.ops.create_cone(bm, cap_ends=False, segments=5, radius1=0.0016, radius2=0.0016, depth=d.length)
        q = d.to_track_quat('Z', 'Y').to_matrix().to_4x4()
        bmesh.ops.transform(bm, matrix=Matrix.Translation((p1 + p2) / 2) @ q, verts=r["verts"])
    me = bpy.data.meshes.new(name + "_spokes")
    bm.to_mesh(me)
    bm.free()
    sp = bpy.data.objects.new(name + "_spokes", me)
    c.objects.link(sp)
    me.materials.append(M["chrome"])
    parts.append(sp)
    # spoke reflectors make the rotation readable in the dark
    for k, a in enumerate((0.4, 0.4 + math.pi)):
        parts.append(box(f"{name}_refl_{k}", (0.012, 0.075, 0.03), (0, 0.19 * math.cos(a), 0.19 * math.sin(a)), c, M["reflective"],
                         rot=(a, 0, 0)))
    for p in parts:
        p.parent = e
    e.parent = parent
    return e


def _arc_strip(name, c, mat, r, width, a0, a1, n=18, centre=(0, 0, 0)):
    bm = bmesh.new()
    prev = None
    for k in range(n + 1):
        a = a0 + (a1 - a0) * k / n
        y, z = centre[1] + r * math.cos(a), centre[2] + r * math.sin(a)
        v1 = bm.verts.new((-width / 2, y, z))
        v2 = bm.verts.new((width / 2, y, z))
        v3 = bm.verts.new((0, centre[1] + (r + 0.012) * math.cos(a), centre[2] + (r + 0.012) * math.sin(a)))
        if prev:
            bm.faces.new((prev[0], v1, v3, prev[2]))
            bm.faces.new((prev[2], v3, v2, prev[1]))
        prev = (v1, v2, v3)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    c.objects.link(ob)
    me.materials.append(mat)
    return ob


def build(B):
    c = coll("BIKE")
    root = empty("BIKE_root", (0, 0, 0), c, size=0.4)
    B["root"] = root
    fm = M["paint_bike"]
    BB, ST, HT, HB = Vector((0, 0.43, 0.29)), Vector((0, 0.27, 0.82)), Vector((0, 0.84, 0.88)), Vector((0, 0.90, 0.70))
    RA = Vector((0, 0, R_WHEEL))
    parts = [tube("bike_seat_tube", BB, ST, 0.018, c, fm), tube("bike_top_tube", ST + Vector((0, 0.01, -0.03)), HT + Vector((0, 0, -0.03)), 0.016, c, fm),
             tube("bike_down_tube", BB, HB + Vector((0, -0.01, 0.03)), 0.021, c, fm), tube("bike_head_tube", HB, HT, 0.024, c, fm),
             cyl("bike_bb", 0.03, 0.09, BB, c, fm, 'X', 12)]
    for sx in (-1, 1):
        parts.append(tube(f"bike_chainstay_{sx}", BB + Vector((sx * 0.03, 0, 0)), RA + Vector((sx * 0.065, 0, 0)), 0.011, c, fm, 8))
        parts.append(tube(f"bike_seatstay_{sx}", ST + Vector((sx * 0.02, 0, -0.04)), RA + Vector((sx * 0.065, 0, 0)), 0.009, c, fm, 8))
    parts.append(tube("bike_seatpost", ST, Vector((0, 0.245, 0.90)), 0.013, c, M["steel"], 8))
    sad = rbox("bike_saddle", (0.15, 0.27, 0.05), c, M["black"])
    sad.location = (0, 0.21, 0.915)
    parts.append(sad)
    parts.append(cyl("bike_chainring", 0.092, 0.006, BB + Vector((0.055, 0, 0)), c, M["steel"], 'X', 28))
    parts.append(cyl("bike_sprocket", 0.04, 0.006, RA + Vector((0.055, 0, 0)), c, M["steel"], 'X', 16))
    parts.append(tube("bike_chain_top", BB + Vector((0.055, 0, 0.09)), RA + Vector((0.055, 0, 0.04)), 0.004, c, M["steel"], 5))
    parts.append(tube("bike_chain_bot", BB + Vector((0.055, 0, -0.09)), RA + Vector((0.055, 0, -0.04)), 0.004, c, M["steel"], 5))
    parts.append(tube("bike_crank_r", BB + Vector((0.08, 0, 0)), Vector((0.08, 0.60, 0.29)), 0.009, c, M["steel"], 6))
    parts.append(tube("bike_crank_l", BB + Vector((-0.08, 0, 0)), Vector((-0.08, 0.26, 0.29)), 0.009, c, M["steel"], 6))
    parts.append(box("bike_pedal_r", (0.09, 0.075, 0.022), (0.13, 0.60, 0.29), c, M["rubber"], 0.004))
    parts.append(box("bike_pedal_l", (0.09, 0.075, 0.022), (-0.13, 0.26, 0.29), c, M["rubber"], 0.004))
    parts.append(_arc_strip("bike_mudguard_r", c, M["paint_white"], 0.365, 0.055, math.radians(10), math.radians(185), centre=(0, 0, R_WHEEL)))
    parts.append(box("bike_tail_light", (0.05, 0.022, 0.035), (0, -0.375, 0.39), c, M["bike_tail"], 0.004))
    parts.append(box("bike_rear_reflector", (0.07, 0.012, 0.03), (0, -0.37, 0.45), c, M["reflective"], 0.003))
    for p in parts:
        p.parent = root
    B["wheel_r"] = _wheel("BIKE_wheel_rear", c, root)
    B["wheel_r"].location = RA

    steer = empty("BIKE_steer", STEER_LOC, c, size=0.25)
    steer.parent = root
    steer.rotation_mode = 'ZYX'
    steer.rotation_euler = (STEER_TILT, 0, 0)
    B["steer"] = steer
    inv = STEER_REST.inverted()

    def sp(ob):
        ob.parent = steer
        ob.matrix_parent_inverse = inv
        return ob
    FA = Vector((0, WB, R_WHEEL))
    for sx in (-1, 1):
        sp(tube(f"bike_fork_{sx}", HB + Vector((sx * 0.05, 0.005, -0.02)), FA + Vector((sx * 0.06, 0, 0)), 0.011, c, fm, 8))
    sp(box("bike_fork_crown", (0.13, 0.04, 0.03), HB + Vector((0, 0.005, -0.02)), c, fm, 0.006))
    sp(tube("bike_stem", HT, Vector((0, 0.85, 1.0)), 0.014, c, M["steel"], 8))
    sp(tube("bike_bar", Vector((-0.27, 0.845, 1.012)), Vector((0.27, 0.845, 1.012)), 0.011, c, M["steel"], 10))
    for sx, nm in ((-1, "l"), (1, "r")):
        sp(tube(f"bike_grip_{nm}", Vector((sx * 0.17, 0.845, 1.012)), Vector((sx * 0.285, 0.845, 1.012)), 0.017, c, M["rubber"], 10))
        sp(tube(f"bike_lever_{nm}", Vector((sx * 0.16, 0.86, 1.0)), Vector((sx * 0.24, 0.90, 0.985)), 0.005, c, M["steel"], 5))
    bell = sp(sphere("bike_bell", 0.028, (-0.09, 0.845, 1.04), c, M["brass"], 14, scale=(1, 1, 0.7)))
    sp(_arc_strip("bike_mudguard_f", c, M["paint_white"], 0.365, 0.055, math.radians(-15), math.radians(120), centre=(0, WB, R_WHEEL)))
    sp(tube("bike_lamp_bracket", Vector((0, 0.86, 1.012)), Vector((0, 0.93, 1.03)), 0.006, c, M["steel"], 6))
    wf = _wheel("BIKE_wheel_front", c, steer)
    wf.matrix_parent_inverse = inv
    wf.location = FA
    B["wheel_f"] = wf

    lamp = empty("BIKE_lamp_pivot", LAMP_LOC, c, size=0.12)
    lamp.parent = steer
    lamp.matrix_parent_inverse = inv
    B["lamp"] = lamp
    lparts = [cyl("bike_lamp_body", 0.034, 0.105, (0, 0.02, 0), c, M["chrome"], 'Y', 20),
              cyl("bike_lamp_rim", 0.04, 0.02, (0, 0.075, 0), c, M["brass"], 'Y', 20),
              cyl("bike_lamp_lens", 0.031, 0.006, (0, 0.086, 0), c, M["bike_lens"], 'Y', 20)]
    for p in lparts:
        p.parent = lamp
    L = bpy.data.lights.new("bike_lamp_light", 'SPOT')
    L.energy = 1.0
    L.color = (1.0, 0.72, 0.42)
    L.spot_size = math.radians(40)
    L.spot_blend = 0.55
    L.shadow_soft_size = 0.02
    lo = bpy.data.objects.new("L_bike_lamp", L)
    coll("LIGHTS").objects.link(lo)
    lo.parent = lamp
    lo.location = (0, 0.10, 0)
    lo.rotation_euler = (math.pi / 2, 0, 0)
    B["light"] = lo
    # light leaking from the lamp's side windows: lets the rider's glove and the bars read at night
    G = bpy.data.lights.new("bike_lamp_glow", 'POINT')
    G.energy = 1.0
    G.color = (1.0, 0.76, 0.5)
    G.shadow_soft_size = 0.03
    go = bpy.data.objects.new("L_bike_lamp_glow", G)
    coll("LIGHTS").objects.link(go)
    go.parent = lamp
    go.location = (-0.30, 0.12, 0.22)
    B["glow"] = go
    return B
