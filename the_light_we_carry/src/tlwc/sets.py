"""One detailed seafront street + entrance + lobby. Every shot is a new lens on this single set."""
import bpy, bmesh, math, random
import numpy as np
from mathutils import Vector, Matrix
from .common import *
from .materials import M

FACADE_Y = 4.0
FLOOR_Z = 1.08          # landing and lobby floor
HINGE = (-0.65, 4.05, FLOOR_Z)
DOOR_W, DOOR_H = 1.30, 2.35
STEP_RISE, STEP_RUN, STEP_Y0 = 0.16, 0.30, 1.0   # 5 treads then the landing at y=2.5


def step_height(y):
    """Walking-surface height in front of / on the stoop for |x| < 1.5."""
    if y < STEP_Y0:
        return 0.12
    k = int((y - STEP_Y0) / STEP_RUN) + 1
    return 0.12 + STEP_RISE * min(k, 6)


def multi_box(name, boxes, c, mat, bevel=0.0):
    bm = bmesh.new()
    for lo, hi in boxes:
        r = bmesh.ops.create_cube(bm, size=1.0)
        for v in r["verts"]:
            v.co = Vector(((lo[0] + hi[0]) / 2 + v.co.x * (hi[0] - lo[0]),
                           (lo[1] + hi[1]) / 2 + v.co.y * (hi[1] - lo[1]),
                           (lo[2] + hi[2]) / 2 + v.co.z * (hi[2] - lo[2])))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    c.objects.link(ob)
    me.materials.append(mat)
    if bevel:
        m = ob.modifiers.new("Bevel", 'BEVEL')
        m.width = bevel
        m.segments = 2
        m.limit_method = 'ANGLE'
    return ob


def window(c, name, x, zc, w, h, matname, y=FACADE_Y, sill=True):
    pane = plane(name + "_pane", w, h, (x, y - 0.012, zc), c, M[matname], rot=(math.pi / 2, 0, 0))
    t = 0.05
    fr = [((x - w / 2 - t, y - 0.06, zc - h / 2 - t), (x - w / 2, y, zc + h / 2 + t)),
          ((x + w / 2, y - 0.06, zc - h / 2 - t), (x + w / 2 + t, y, zc + h / 2 + t)),
          ((x - w / 2, y - 0.06, zc + h / 2), (x + w / 2, y, zc + h / 2 + t)),
          ((x - w / 2, y - 0.06, zc - h / 2 - t), (x + w / 2, y, zc - h / 2)),
          ((x - 0.02, y - 0.045, zc - h / 2), (x + 0.02, y - 0.005, zc + h / 2)),
          ((x - w / 2, y - 0.045, zc + h * 0.12), (x + w / 2, y - 0.005, zc + h * 0.12 + 0.035))]
    multi_box(name + "_frame", fr, c, M["paint_frame"], 0.006)
    if sill:
        box2(name + "_sill", (x - w / 2 - 0.12, y - 0.13, zc - h / 2 - 0.13), (x + w / 2 + 0.12, y + 0.01, zc - h / 2 - 0.05), c, M["stone"], 0.01)
        box2(name + "_lintel", (x - w / 2 - 0.14, y - 0.04, zc + h / 2 + 0.05), (x + w / 2 + 0.14, y + 0.01, zc + h / 2 + 0.27), c, M["stone"], 0.008)
    return pane


def build(S):
    cs = coll("SET")
    c_street = coll("SET_street", cs)
    c_main = coll("SET_building_main", cs)
    c_door = coll("SET_door", cs)
    c_lobby = coll("SET_lobby", cs)
    c_nb = coll("SET_neighbours", cs)
    c_sea = coll("SET_seafront", cs)
    c_lights = coll("LIGHTS")
    rnd = random.Random(7)

    # ------------------------------------------------------------ ground planes
    box2("road", (-60, -7, -0.3), (60, 0, 0), c_street, M["asphalt"])
    box2("kerb_n", (-60, 0, -0.3), (60, 0.16, 0.12), c_street, M["stone_dark"], 0.012)
    box2("pavement_n", (-60, 0.16, -0.3), (60, FACADE_Y, 0.12), c_street, M["paving"])
    box2("kerb_s", (-60, -7.16, -0.3), (60, -7, 0.12), c_street, M["stone_dark"], 0.012)
    box2("pavement_s", (-60, -9.0, -0.3), (60, -7.16, 0.12), c_street, M["paving"])
    box2("drain", (-6.6, -0.42, -0.05), (-6.1, -0.06, 0.004), c_street, M["paint_iron"])
    cyl("manhole", 0.33, 0.02, (-1.2, -3.6, -0.005), c_street, M["paint_iron"], verts=28)

    # ------------------------------------------------------------------ stoop
    for k in range(1, 6):
        y0 = STEP_Y0 + STEP_RUN * (k - 1)
        box2(f"step_{k}", (-1.5, y0 - 0.025, 0.12), (1.5, 2.5, 0.12 + STEP_RISE * k), c_main, M["stone"], 0.012)
    box2("landing", (-1.5, 2.475, 0.12), (1.5, FACADE_Y, FLOOR_Z), c_main, M["stone"], 0.012)
    for sx in (-1.4, 1.4):
        tube(f"rail_post_a_{sx}", (sx, 1.1, 0.28), (sx, 1.1, 1.20), 0.018, c_main, M["paint_iron"])
        tube(f"rail_post_b_{sx}", (sx, 2.6, FLOOR_Z), (sx, 2.6, 2.0), 0.018, c_main, M["paint_iron"])
        tube(f"rail_post_c_{sx}", (sx, 3.85, FLOOR_Z), (sx, 3.85, 2.0), 0.018, c_main, M["paint_iron"])
        tube(f"rail_slope_{sx}", (sx, 0.98, 1.14), (sx, 2.6, 2.0), 0.024, c_main, M["brass"], 14)
        tube(f"rail_flat_{sx}", (sx, 2.6, 2.0), (sx, 3.98, 2.0), 0.024, c_main, M["brass"], 14)
        sphere(f"rail_knob_{sx}", 0.04, (sx, 0.98, 1.14), c_main, M["brass"])
        for yy in (1.5, 2.05):
            zz = step_height(yy) + 0.0
            tube(f"rail_bal_{sx}_{yy}", (sx, yy, zz), (sx, yy, 1.14 + (yy - 0.98) * (0.86 / 1.62)), 0.01, c_main, M["paint_iron"], 8)

    # ------------------------------------------------- main building (brick, No. 7)
    top = 10.4
    box2("main_facade_w", (-6, FACADE_Y, 0), (-0.71, 4.35, top), c_main, M["brick_main"])
    box2("main_facade_e", (0.71, FACADE_Y, 0), (6, 4.35, top), c_main, M["brick_main"])
    box2("main_facade_over_door", (-0.71, FACADE_Y, 3.95), (0.71, 4.35, top), c_main, M["brick_main"])
    box2("main_plinth", (-6, 4.35, 0), (6, 14, FLOOR_Z - 0.01), c_main, M["concrete"])
    box2("door_sill", (-0.71, FACADE_Y, 0.5), (0.71, 4.37, FLOOR_Z), c_main, M["stone"])
    box2("sill_strip", (-0.66, 4.02, FLOOR_Z), (0.66, 4.09, FLOOR_Z + 0.012), c_main, M["brass"], 0.003)
    box2("main_upper", (-6, 4.35, 4.1), (6, 14, top), c_main, M["brick_main"])
    box2("main_fill_w", (-6, 4.35, FLOOR_Z), (-3.2, 14, 4.1), c_main, M["brick_main"])
    box2("main_fill_e", (3.2, 4.35, FLOOR_Z), (6, 14, 4.1), c_main, M["brick_main"])
    box2("main_fill_n", (-3.2, 10.2, FLOOR_Z), (3.2, 14, 4.1), c_main, M["brick_main"])
    box2("cornice", (-6.1, FACADE_Y - 0.22, top - 0.3), (6.1, 4.35, top + 0.1), c_main, M["stone"], 0.03)
    box2("string_course", (-6.02, FACADE_Y - 0.07, 4.12), (6.02, 4.1, 4.28), c_main, M["stone"], 0.01)
    box2("plinth_band", (-6.02, FACADE_Y - 0.05, 0.12), (-1.5, 4.1, 0.95), c_main, M["stone_dark"], 0.01)
    box2("plinth_band_e", (1.5, FACADE_Y - 0.05, 0.12), (6.02, 4.1, 0.95), c_main, M["stone_dark"], 0.01)
    # door surround: stone architrave and keystone
    multi_box("door_architrave", [((-0.95, FACADE_Y - 0.08, FLOOR_Z), (-0.71, 4.05, 4.0)),
                                  ((0.71, FACADE_Y - 0.08, FLOOR_Z), (0.95, 4.05, 4.0)),
                                  ((-1.05, FACADE_Y - 0.12, 3.95), (1.05, 4.05, 4.25))], c_main, M["stone"], 0.012)
    # jambs, head, transom
    multi_box("door_frame", [((-0.71, 4.0, FLOOR_Z), (-0.65, 4.14, 3.95)), ((0.65, 4.0, FLOOR_Z), (0.71, 4.14, 3.95)),
                             ((-0.65, 4.0, FLOOR_Z + DOOR_H + 0.005), (0.65, 4.14, FLOOR_Z + DOOR_H + 0.07)),
                             ((-0.65, 4.0, 3.89), (0.65, 4.14, 3.95)),
                             ((-0.015, 4.03, FLOOR_Z + DOOR_H + 0.07), (0.015, 4.08, 3.89))], c_door, M["paint_frame"], 0.006)
    box2("transom_glass", (-0.65, 4.05, FLOOR_Z + DOOR_H + 0.07), (0.65, 4.058, 3.89), c_door, M["glass_wire"])
    box2("number_plate", (1.03, FACADE_Y - 0.03, 2.55), (1.25, FACADE_Y + 0.01, 2.72), c_main, M["brass"], 0.004)
    box2("bell_plate", (1.06, FACADE_Y - 0.025, 2.18), (1.20, FACADE_Y + 0.01, 2.42), c_main, M["brass"], 0.004)
    for k in range(3):
        cyl(f"bell_btn_{k}", 0.012, 0.012, (1.13, FACADE_Y - 0.03, 2.24 + 0.06 * k), c_main, M["black"], 'Y', 10)

    # windows of the main building (mixed warm tones; a few rooms dark)
    wm = ["win_a", "win_b", "win_c", "win_a", "win_tv", "win_b", "win_a", "win_c", "win_b", "win_a", "win_b", "win_a", "win_c", "win_a"]
    k = 0
    S["windows"] = []
    for zc in (5.6, 8.6):
        for x in (-4.6, -2.3, 0.0, 2.3, 4.6):
            S["windows"].append(window(c_main, f"mw_{k}", x, zc, 1.1, 1.7, wm[k % len(wm)]))
            k += 1
    for x in (-4.4, -2.5, 2.5, 4.4):
        S["windows"].append(window(c_main, f"mw_{k}", x, 2.85, 1.0, 1.45, wm[k % len(wm)]))
        k += 1
    tube("downpipe_w", (-5.9, FACADE_Y - 0.08, 0.2), (-5.9, FACADE_Y - 0.08, top - 0.3), 0.05, c_main, M["paint_iron"], 12)
    tube("downpipe_e", (5.9, FACADE_Y - 0.08, 0.2), (5.9, FACADE_Y - 0.08, top - 0.3), 0.05, c_main, M["paint_iron"], 12)

    # ----------------------------------------------------------------- door leaf
    door = empty("DOOR_pivot", HINGE, c_door, size=0.3)
    S["door"] = door

    def dpart(ob):
        ob.parent = door
        return ob
    dpart(multi_box("door_leaf", [((0, -0.03, 0), (0.15, 0.03, DOOR_H)), ((1.15, -0.03, 0), (DOOR_W, 0.03, DOOR_H)),
                                  ((0.15, -0.03, 0), (1.15, 0.03, 0.30)), ((0.15, -0.03, 1.10), (1.15, 0.03, 1.26)),
                                  ((0.15, -0.03, 2.20), (1.15, 0.03, DOOR_H)), ((0.635, -0.026, 1.26), (0.665, 0.026, 2.20))],
                    c_door, M["paint_door"], 0.008))
    dpart(multi_box("door_panels", [((0.15, -0.012, 0.30), (0.62, 0.012, 1.10)), ((0.68, -0.012, 0.30), (1.15, 0.012, 1.10)),
                                    ((0.62, -0.02, 0.30), (0.68, 0.02, 1.10))], c_door, M["paint_door"], 0.006))
    dpart(box2("door_glass", (0.15, -0.004, 1.26), (1.15, 0.004, 2.20), c_door, M["glass_wire"]))
    dpart(box2("door_kick_plate", (0.04, -0.036, 0.03), (1.26, -0.03, 0.27), c_door, M["brass"], 0.002))
    dpart(box2("door_letter_plate", (0.52, -0.037, 0.86), (0.80, -0.03, 0.94), c_door, M["brass"], 0.003))
    # horizontal brass pull bar outside, push bar inside (the match-cut prop)
    for side, nm in ((-1, "pull"), (1, "push")):
        yb = side * 0.085
        dpart(tube(f"door_{nm}_bar", (0.22, yb, 1.05), (1.16, yb, 1.05), 0.017, c_door, M["brass"], 16))
        for xb in (0.27, 1.11):
            dpart(tube(f"door_{nm}_standoff_{xb}", (xb, side * 0.03, 1.05), (xb, yb, 1.05), 0.011, c_door, M["brass"], 10))
            dpart(cyl(f"door_{nm}_rose_{xb}", 0.026, 0.006, (xb, side * 0.033, 1.05), c_door, M["brass"], 'Y', 14))
    for hz in (0.25, 1.2, 2.1):
        dpart(cyl(f"door_hinge_{hz}", 0.014, 0.11, (-0.012, -0.03, hz), c_door, M["brass"], 'Z', 10))

    # ------------------------------------------------------------------- lobby
    box2("lobby_floor", (-3.2, 4.35, FLOOR_Z - 0.02), (3.2, 10.2, FLOOR_Z), c_lobby, M["tiles"])
    box2("lobby_threshold_floor", (-0.65, 4.09, FLOOR_Z - 0.02), (0.65, 4.37, FLOOR_Z + 0.001), c_lobby, M["tiles"])
    box2("lobby_wall_w", (-3.2, 4.35, FLOOR_Z), (-3.0, 10.2, 3.95), c_lobby, M["paint_wall_in"])
    box2("lobby_wall_e", (3.0, 4.35, FLOOR_Z), (3.2, 10.2, 3.95), c_lobby, M["paint_wall_in"])
    box2("lobby_wall_n", (-3.2, 10.0, FLOOR_Z), (3.2, 10.2, 3.95), c_lobby, M["paint_wall_in"])
    box2("lobby_ceiling", (-3.2, 4.35, 3.95), (3.2, 10.2, 4.1), c_lobby, M["paint_wall_in"])
    # inner face of the facade wall (painted), split around the doorway
    multi_box("lobby_wall_s", [((-3.0, 4.345, FLOOR_Z), (-0.71, 4.36, 3.95)), ((0.71, 4.345, FLOOR_Z), (3.0, 4.36, 3.95))], c_lobby, M["paint_wall_in"])
    multi_box("lobby_dado", [((-2.995, 4.36, FLOOR_Z), (-2.97, 10.0, 2.25)), ((2.97, 4.36, FLOOR_Z), (2.995, 10.0, 2.25)),
                             ((-3.0, 4.36, FLOOR_Z), (-0.71, 4.385, 2.25)), ((0.71, 4.36, FLOOR_Z), (3.0, 4.385, 2.25)),
                             ((-3.0, 9.975, FLOOR_Z), (3.0, 10.0, 2.25))], c_lobby, M["paint_dado"], 0.006)
    multi_box("lobby_dado_rail", [((-2.97, 4.36, 2.25), (-2.93, 10.0, 2.31)), ((2.93, 4.36, 2.25), (2.97, 10.0, 2.31)),
                                  ((-3.0, 9.94, 2.25), (3.0, 9.98, 2.31))], c_lobby, M["wood"], 0.008)
    box2("door_mat", (-0.62, 4.42, FLOOR_Z), (0.62, 5.15, FLOOR_Z + 0.012), c_lobby, M["rubber"], 0.004)
    # brass mailboxes on the west wall
    mb = []
    for r in range(2):
        for q in range(4):
            mb.append(((-2.965, 5.0 + q * 0.42, 2.45 + r * 0.34), (-2.90, 5.38 + q * 0.42, 2.75 + r * 0.34)))
    multi_box("mailboxes", mb, c_lobby, M["brass"], 0.006)
    box2("notice_board", (-2.965, 7.2, 2.5), (-2.94, 8.4, 3.3), c_lobby, M["paper"], 0.004)
    # cast-iron radiator on the east wall (the bike ends up leaning here)
    rad = [((2.80, 5.3 + q * 0.11, FLOOR_Z + 0.12), (2.90, 5.38 + q * 0.11, FLOOR_Z + 0.82)) for q in range(13)]
    multi_box("radiator", rad, c_lobby, M["paint_white"], 0.012)
    # interior stair, north-east corner
    for q in range(9):
        box2(f"in_step_{q}", (1.5, 7.4 + q * 0.29, FLOOR_Z), (2.97, 10.0, FLOOR_Z + 0.17 * (q + 1)), c_lobby, M["wood"], 0.008)
    tube("in_newel", (1.5, 7.38, FLOOR_Z), (1.5, 7.38, FLOOR_Z + 1.25), 0.05, c_lobby, M["wood"], 8)
    tube("in_banister", (1.5, 7.38, FLOOR_Z + 1.2), (1.5, 10.0, FLOOR_Z + 2.7), 0.035, c_lobby, M["wood"], 10)
    # practicals
    cyl("pendant_cord", 0.006, 0.55, (0, 6.9, 3.68), c_lobby, M["black"], 'Z', 6)
    sphere("pendant_bulb", 0.11, (0, 6.9, 3.34), c_lobby, M["pendant"])
    box2("emerg_case", (-0.20, 4.36, 3.56), (0.20, 4.43, 3.74), c_lobby, M["paint_white"], 0.008)
    box2("emerg_lens", (-0.17, 4.43, 3.585), (0.17, 4.445, 3.715), c_lobby, M["emerg_lens"])
    box2("emerg2_case", (2.93, 8.6, 3.3), (2.99, 9.0, 3.48), c_lobby, M["paint_white"], 0.008)
    box2("emerg2_lens", (2.915, 8.63, 3.325), (2.93, 8.97, 3.455), c_lobby, M["emerg_lens"])

    # ----------------------------------------------------- neighbour buildings
    box2("west_bldg", (-18, FACADE_Y, 0), (-6, 14, 8.8), c_nb, M["paint_stucco"])
    box2("west_parapet", (-18.05, FACADE_Y - 0.12, 8.6), (-6, 4.3, 8.95), c_nb, M["stone"], 0.02)
    # corner shop
    box2("shop_fascia", (-15.7, FACADE_Y - 0.14, 3.05), (-9.3, 4.05, 3.65), c_nb, M["paint_shop"], 0.01)
    box2("shop_stall_riser", (-15.6, FACADE_Y - 0.06, 0.12), (-11.0, 4.05, 0.65), c_nb, M["paint_shop"], 0.01)
    S["windows"].append(plane("shop_pane", 4.5, 2.35, (-13.3, FACADE_Y - 0.03, 1.85), c_nb, M["win_shop"], rot=(math.pi / 2, 0, 0)))
    multi_box("shop_mullions", [((-15.6, FACADE_Y - 0.07, 0.65), (-15.52, 4.0, 3.05)), ((-13.34, FACADE_Y - 0.07, 0.65), (-13.26, 4.0, 3.05)),
                                ((-11.08, FACADE_Y - 0.07, 0.65), (-11.0, 4.0, 3.05)), ((-15.6, FACADE_Y - 0.07, 2.55), (-11.0, 4.0, 2.61))],
              c_nb, M["paint_frame"], 0.006)
    box2("shop_door", (-10.7, FACADE_Y - 0.03, 0.12), (-9.6, 4.02, 3.0), c_nb, M["paint_shop"], 0.01)
    S["windows"].append(plane("shop_sign", 5.6, 0.34, (-12.5, FACADE_Y - 0.15, 3.35), c_nb, M["win_c"], rot=(math.pi / 2, 0, 0)))
    k = 0
    wm2 = ["win_b", "win_a", "win_c", "win_tv", "win_a", "win_b", "win_c", "win_a", "win_b", "win_a"]
    for zc in (5.0, 7.35):
        for x in (-16.6, -14.2, -11.8, -9.4, -7.3):
            S["windows"].append(window(c_nb, f"ww_{k}", x, zc, 1.0, 1.5, wm2[k % len(wm2)]))
            k += 1
    box2("east_bldg", (6, FACADE_Y, 0), (18, 14, 11.6), c_nb, M["brick_east"])
    box2("east_cornice", (6, FACADE_Y - 0.15, 11.4), (18.05, 4.3, 11.75), c_nb, M["stone_dark"], 0.02)
    box2("east_garage", (13.0, FACADE_Y - 0.03, 0.12), (16.4, 4.02, 3.0), c_nb, M["paint_iron"], 0.01)
    k = 0
    for zc in (2.6, 5.5, 8.4):
        for x in (7.4, 9.7, 12.0, 14.3, 16.6):
            if zc < 3 and x > 12.5:
                continue
            S["windows"].append(window(c_nb, f"ew_{k}", x, zc, 1.05, 1.6, wm[(k + 3) % len(wm)]))
            k += 1
    # distant blocks to close the street
    for nm, x0, x1, h in (("far_w", -44, -18, 10.5), ("far_e", 18, 44, 9.5)):
        box2(nm, (x0, FACADE_Y + 0.4, 0), (x1, 16, h), c_nb, M["stone_dark"])
        for q in range(9):
            xx = x0 + 2 + q * (x1 - x0 - 4) / 8
            for zc in (2.6, 5.4, 8.0):
                if rnd.random() < 0.6:
                    S["windows"].append(plane(f"{nm}_w_{q}_{zc}", 1.0, 1.5, (xx, FACADE_Y + 0.38, zc), c_nb,
                                              M[rnd.choice(["win_a", "win_b", "win_c"])], rot=(math.pi / 2, 0, 0)))

    # ------------------------------------------------------------ street lamps
    S["street_lights"] = []
    for nm, x, y, dy in (("lamp_w", -12.6, 0.55, -1), ("lamp_e", 8.2, 0.55, -1), ("lamp_s", -2.6, -7.6, 1)):
        tube(nm + "_post", (x, y, 0.12), (x, y, 4.7), 0.06, c_street, M["paint_iron"], 12, r2=0.04)
        cyl(nm + "_base", 0.11, 0.5, (x, y, 0.37), c_street, M["paint_iron"], 'Z', 12)
        tube(nm + "_arm", (x, y, 4.6), (x, y + dy * 0.9, 4.85), 0.03, c_street, M["paint_iron"], 8)
        box2(nm + "_hood", (x - 0.18, y + dy * 0.9 - 0.18, 4.8), (x + 0.18, y + dy * 0.9 + 0.18, 4.9), c_street, M["paint_iron"], 0.02)
        box2(nm + "_lantern", (x - 0.13, y + dy * 0.9 - 0.13, 4.62), (x + 0.13, y + dy * 0.9 + 0.13, 4.8), c_street, M["lamp_head"])
        L = bpy.data.lights.new(nm + "_light", 'POINT')
        L.color = (1.0, 0.56, 0.22)
        L.energy = 1.0
        L.shadow_soft_size = 0.15
        lo = bpy.data.objects.new("L_" + nm, L)
        lo.location = (x, y + dy * 0.9, 4.5)
        c_lights.objects.link(lo)
        S["street_lights"].append(lo)
    cyl("bin", 0.24, 0.85, (-11.9, 0.75, 0.55), c_street, M["paint_iron"], 'Z', 16)

    # ---------------------------------------------------------------- seafront
    box2("sea_wall", (-60, -9.45, -2.5), (60, -9.0, 0.72), c_sea, M["concrete"], 0.02)
    tube("sea_rail_top", (-40, -9.22, 1.52), (40, -9.22, 1.52), 0.028, c_sea, M["paint_iron"], 10)
    tube("sea_rail_mid", (-40, -9.22, 1.12), (40, -9.22, 1.12), 0.02, c_sea, M["paint_iron"], 8)
    posts = [((x - 0.03, -9.25, 0.72), (x + 0.03, -9.19, 1.5)) for x in np.arange(-40, 40.1, 2.0)]
    multi_box("sea_rail_posts", posts, c_sea, M["paint_iron"], 0.006)
    ring = torus("life_ring", 0.27, 0.06, c_sea, M.get("lifering") or M["hivis"], loc=(-7.0, -9.14, 1.15), axis='Z')
    ring.rotation_euler = (math.pi / 2, 0, 0)
    multi_box("bench", [((1.0, -8.75, 0.52), (2.9, -8.3, 0.58)), ((1.0, -8.8, 0.58), (2.9, -8.74, 1.0)),
                        ((1.1, -8.7, 0.12), (1.18, -8.35, 0.52)), ((2.72, -8.7, 0.12), (2.8, -8.35, 0.52))], c_sea, M["wood"], 0.01)
    sea = plane("sea", 400, 300, (0, -159.5, -1.7), c_sea, None)
    sm = bpy.data.materials.new("sea")
    nt = sm.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.004, 0.008, 0.012, 1)
    b.inputs["Roughness"].default_value = 0.12
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 0.35
    nz.inputs["Detail"].default_value = 5
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.8
    bp.inputs["Distance"].default_value = 0.6
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    nt.links.new(geo.outputs["Position"], nz.inputs["Vector"])
    nt.links.new(nz.outputs["Fac"], bp.inputs["Height"])
    nt.links.new(bp.outputs[0], b.inputs["Normal"])
    sea.data.materials.append(sm)
    S["beacon"] = sphere("harbour_beacon", 0.45, (-48, -150, 2.2), c_sea, M["beacon"], 10)

    # ------------------------------------------------------------------ lights
    def light(name, typ, loc, energy, color, **kw):
        L = bpy.data.lights.new(name, typ)
        L.energy = energy
        L.color = color
        for k_, v in kw.items():
            setattr(L, k_, v)
        o = bpy.data.objects.new(name, L)
        o.location = loc
        c_lights.objects.link(o)
        return o
    S["pendant_light"] = light("L_pendant", 'POINT', (0, 6.9, 3.2), 1.0, (1.0, 0.78, 0.5), shadow_soft_size=0.12)
    S["emerg_light"] = light("L_emergency", 'POINT', (0, 5.10, 3.50), 1.0, (1.0, 0.60, 0.27), shadow_soft_size=0.10)
    # warm light that the lobby throws out through the door glass onto the landing
    S["door_spill"] = light("L_door_spill", 'AREA', (0.0, 3.92, FLOOR_Z + 1.85), 1.0, (1.0, 0.62, 0.30), shape='RECTANGLE', size=1.0, size_y=1.5)
    S["door_spill"].rotation_euler = (math.radians(-62), 0, 0)
    S["door_spill"].visible_glossy = False          # a fill, not a mirror image in the wet road
    S["door_spill"].visible_camera = False
    S["door_spill"].data.spread = math.radians(120)
    S["emerg_light2"] = light("L_emergency_stair", 'POINT', (2.75, 8.8, 3.35), 1.0, (1.0, 0.60, 0.27), shadow_soft_size=0.10)
    moon = light("L_moon_overcast", 'SUN', (-10, -20, 30), 1.0, (0.50, 0.66, 1.0), angle=math.radians(28))
    moon.rotation_euler = (math.radians(38), math.radians(-12), math.radians(-28))
    S["moon"] = moon
    lt = light("L_lightning", 'SUN', (-30, -40, 30), 0.0, (0.75, 0.85, 1.0), angle=math.radians(6))
    lt.rotation_euler = (math.radians(62), 0, math.radians(-40))
    S["lightning"] = lt

    # ------------------------------------------------------------------- world
    w = bpy.data.worlds.new("StormNight")
    bpy.context.scene.world = w
    nt = w.node_tree
    bg = nt.nodes["Background"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sp = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sp.inputs[0])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.10, 0.16, 0.25, 1)   # horizon haze (helps silhouettes)
    ramp.color_ramp.elements[1].position = 0.55
    ramp.color_ramp.elements[1].color = (0.024, 0.04, 0.07, 1)
    ab = nt.nodes.new("ShaderNodeMath")
    ab.operation = 'ABSOLUTE'
    nt.links.new(sp.outputs[2], ab.inputs[0])
    nt.links.new(ab.outputs[0], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 1.0
    S["world_bg"] = bg

    # -------------------------------------------------------------------- rain
    build_rain(S)
    # wake source for the hero puddle
    S["wake"] = empty("WAKE_source", (-10.4, -2.1, 0), c_street, size=0.2)
    M["asphalt"].node_tree.nodes["WAKE_COORD"].object = S["wake"]
    return S


RAIN_H = 18.0
RAIN_PERIOD = 48          # frames; the fall loops seamlessly every 2 seconds


def build_rain(S):
    c = coll("RAIN")
    rnd = np.random.default_rng(11)
    n = 30000
    # streaks live south of the facade only (never inside the lobby)
    x = rnd.uniform(-19, 12, n)
    y = rnd.uniform(-9.5, 3.9, n)
    z = rnd.uniform(0, RAIN_H, n)
    ln = rnd.uniform(0.22, 0.42, n)
    wd = rnd.uniform(0.0012, 0.0026, n)
    ang = rnd.uniform(0, math.pi, n)
    verts = np.zeros((n, 4, 3), dtype=np.float32)
    dx, dy = np.cos(ang) * wd, np.sin(ang) * wd
    verts[:, 0] = np.stack([x - dx, y - dy, z], 1)
    verts[:, 1] = np.stack([x + dx, y + dy, z], 1)
    verts[:, 2] = np.stack([x + dx, y + dy, z + ln], 1)
    verts[:, 3] = np.stack([x - dx, y - dy, z + ln], 1)
    faces = (np.arange(n * 4).reshape(n, 4)).tolist()
    me = bpy.data.meshes.new("rain_streaks")
    me.from_pydata(verts.reshape(-1, 3).tolist(), [], faces)
    me.materials.append(bpy.data.materials["rain"])
    root = empty("RAIN_wind_tilt", (0, 0, 0), c, size=1.0)
    root.rotation_euler = (0, math.radians(13), 0)      # onshore wind pushes the rain along the street
    S["rain"] = []
    for k in range(2):
        ob = bpy.data.objects.new(f"RAIN_tile_{k}", me)
        c.objects.link(ob)
        ob.parent = root
        ob.visible_shadow = False
        ob.visible_diffuse = False
        ob.visible_glossy = True
        S["rain"].append(ob)
    S["rain_root"] = root
