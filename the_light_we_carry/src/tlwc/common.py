"""Shared helpers: collections, mesh primitives, keyframing on twos."""
import bpy, bmesh, math
from mathutils import Vector, Matrix, Euler
from bpy_extras import anim_utils

FPS = 24
NFRAMES = 2880
STEP = 2  # animation is held on twos (stop-motion idiom, halves unique renders)

# ---------------------------------------------------------------- collections
def coll(name, parent=None):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(c)
    return c


def _finish(name, bm, c, mat, smooth=False, loc=None, rot=None):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    c.objects.link(ob)
    if mat is not None:
        me.materials.append(mat)
    if loc is not None:
        ob.location = loc
    if rot is not None:
        ob.rotation_euler = rot
    return ob


def box(name, size, loc, c, mat, bevel=0.0, rot=None, segs=2):
    """Axis-aligned box of real dimensions (no object scale) centred on loc."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    ob = _finish(name, bm, c, mat, loc=loc, rot=rot)
    if bevel > 0:
        m = ob.modifiers.new("Bevel", 'BEVEL')
        m.width = bevel
        m.segments = segs
        m.limit_method = 'ANGLE'
    return ob


def box2(name, lo, hi, c, mat, bevel=0.0):
    """Box from min corner to max corner."""
    size = [hi[i] - lo[i] for i in range(3)]
    loc = [(hi[i] + lo[i]) / 2 for i in range(3)]
    return box(name, size, loc, c, mat, bevel)


def cyl(name, r, depth, loc, c, mat, axis='Z', verts=16, r2=None, smooth=True, cap=True):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=cap, cap_tris=False, segments=verts,
                          radius1=r, radius2=r if r2 is None else r2, depth=depth)
    if axis == 'X':
        bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, 'Y'))
    elif axis == 'Y':
        bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(-math.pi / 2, 3, 'X'))
    ob = _finish(name, bm, c, mat, loc=loc)
    if smooth:
        for p in ob.data.polygons:
            p.use_smooth = len(p.vertices) == 4
    return ob


def tube(name, p1, p2, r, c, mat, verts=10, r2=None):
    """Cylinder between two points (object placed at p1, mesh along local +Z)."""
    p1, p2 = Vector(p1), Vector(p2)
    d = p2 - p1
    L = d.length
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=verts,
                          radius1=r, radius2=r if r2 is None else r2, depth=L)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, L / 2))
    ob = _finish(name, bm, c, mat, loc=p1)
    ob.rotation_euler = d.to_track_quat('Z', 'Y').to_euler()
    for p in ob.data.polygons:
        p.use_smooth = len(p.vertices) == 4
    return ob


def sphere(name, r, loc, c, mat, segs=20, scale=None):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=max(8, segs // 2), radius=r)
    if scale:
        for v in bm.verts:
            v.co = Vector((v.co.x * scale[0], v.co.y * scale[1], v.co.z * scale[2]))
    return _finish(name, bm, c, mat, smooth=True, loc=loc)


def capsule(name, r_top, r_bot, length, c, mat, segs=14, flat=(1.0, 1.0)):
    """Limb hanging along -Z from the origin: top radius r_top at z=0, bottom r_bot at z=-length."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=10, radius=1.0)
    for v in bm.verts:
        if v.co.z >= 0:
            v.co = Vector((v.co.x * r_top * flat[0], v.co.y * r_top * flat[1], v.co.z * r_top))
        else:
            v.co = Vector((v.co.x * r_bot * flat[0], v.co.y * r_bot * flat[1], v.co.z * r_bot - length))
    return _finish(name, bm, c, mat, smooth=True)


def rbox(name, size, c, mat, sub=2, offset=(0, 0, 0)):
    """Soft pillow-like box (subdivision surface) for puppet parts."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * size[0] + offset[0], v.co.y * size[1] + offset[1], v.co.z * size[2] + offset[2]))
    ob = _finish(name, bm, c, mat, smooth=True)
    m = ob.modifiers.new("Subsurf", 'SUBSURF')
    m.levels = sub
    m.render_levels = sub
    return ob


def torus(name, R, r, c, mat, loc=(0, 0, 0), major=40, minor=10, axis='X'):
    bm = bmesh.new()
    verts = []
    for i in range(major):
        a = 2 * math.pi * i / major
        ring = []
        for j in range(minor):
            b = 2 * math.pi * j / minor
            x = (R + r * math.cos(b)) * math.cos(a)
            y = (R + r * math.cos(b)) * math.sin(a)
            z = r * math.sin(b)
            co = (z, x, y) if axis == 'X' else (x, y, z)
            ring.append(bm.verts.new(co))
        verts.append(ring)
    for i in range(major):
        for j in range(minor):
            bm.faces.new((verts[i][j], verts[(i + 1) % major][j],
                          verts[(i + 1) % major][(j + 1) % minor], verts[i][(j + 1) % minor]))
    return _finish(name, bm, c, mat, smooth=True, loc=loc)


def plane(name, sx, sy, loc, c, mat, rot=None, sub=0):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=max(1, sub), y_segments=max(1, sub), size=0.5)
    for v in bm.verts:
        v.co = Vector((v.co.x * sx, v.co.y * sy, 0))
    return _finish(name, bm, c, mat, loc=loc, rot=rot)


def empty(name, loc, c, parent=None, size=0.1):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = size
    e.location = loc
    c.objects.link(e)
    if parent is not None:
        e.parent = parent
    return e


def set_parent(child, par):
    """Parent keeping the child's current transform as local (child coords are given in parent space)."""
    child.parent = par
    return child


# ------------------------------------------------------------------ keyframes
_slots = {}


def _channelbag(idblock):
    ad = idblock.animation_data or idblock.animation_data_create()
    if ad.action is None:
        act = bpy.data.actions.new(idblock.name + "_Action")
        ad.action = act
        slot = act.slots.new(id_type=idblock.id_type, name=idblock.name)
        ad.action_slot = slot
    return anim_utils.action_ensure_channelbag_for_slot(ad.action, ad.action_slot)


def set_fcurve(idblock, path, index, frames, values, interp=0):
    """Write a whole F-curve at once. interp 0 = CONSTANT (held on twos), 2 = BEZIER."""
    cb = _channelbag(idblock)
    fc = cb.fcurves.find(path, index=index)
    if fc is None:
        fc = cb.fcurves.new(path, index=index)
    else:
        fc.keyframe_points.clear()
    # drop redundant consecutive keys (keeps the file light and editable)
    fr, va = [frames[0]], [values[0]]
    for f, v in zip(frames[1:], values[1:]):
        if abs(v - va[-1]) > 1e-6:
            fr.append(f)
            va.append(v)
    n = len(fr)
    fc.keyframe_points.add(n)
    co = [0.0] * (2 * n)
    co[0::2] = fr
    co[1::2] = va
    fc.keyframe_points.foreach_set("co", co)
    fc.keyframe_points.foreach_set("interpolation", [interp] * n)
    fc.update()
    return fc


def sample_frames():
    """Frames on which unique poses live: 1, 3, 5, ..."""
    return list(range(1, NFRAMES + 1, STEP))


def key_scalar(idblock, path, fn, index=-1):
    """fn(i) with i = 0-based frame index, sampled on twos."""
    fr = sample_frames()
    set_fcurve(idblock, path, index if index >= 0 else 0, fr, [float(fn(f - 1)) for f in fr])


def key_vec(idblock, path, fn, n=3):
    fr = sample_frames()
    vals = [fn(f - 1) for f in fr]
    for k in range(n):
        set_fcurve(idblock, path, k, fr, [float(v[k]) for v in vals])


# --------------------------------------------------------------------- easing
def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def lerp(a, b, t):
    return a + (b - a) * t


def K(t, keys, ease=True):
    """Piecewise interpolation through [(t0, v0), (t1, v1), ...]; v scalar or tuple."""
    if t <= keys[0][0]:
        return keys[0][1]
    if t >= keys[-1][0]:
        return keys[-1][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            s = (t - t0) / (t1 - t0) if t1 > t0 else 1.0
            if ease:
                s = smooth(s)
            if isinstance(v0, (tuple, list, Vector)):
                return tuple(lerp(a, b, s) for a, b in zip(v0, v1))
            return lerp(v0, v1, s)
    return keys[-1][1]


def look_rot(src, dst, roll=0.0):
    d = Vector(dst) - Vector(src)
    q = d.to_track_quat('-Z', 'Y')
    e = q.to_euler()
    if roll:
        e.rotate_axis('Z', roll)
    return e
