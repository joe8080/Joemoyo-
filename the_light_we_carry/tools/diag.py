"""Diagnostic still: python diag.py <blend> <out.png> <frame> [--cam x,y,z,tx,ty,tz,lens] [--lit W] [--pct 50] [--spp 8] [--norain]

Renders one frame, optionally from an ad-hoc camera and with a work light at the camera, to check poses and contact."""
import sys, bpy
from mathutils import Vector
a = sys.argv[1:]
blend, out, frame = a[0], a[1], int(a[2])
opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
bpy.ops.wm.open_mainfile(filepath=blend)
sc = bpy.data.scenes["FILM"]
sc.frame_set(frame)
sc.render.resolution_percentage = int(opt("--pct", 50))
sc.cycles.samples = int(opt("--spp", 8))
if "--norain" in a:
    for o in bpy.data.objects:
        if o.name.startswith("RAIN_tile"):
            o.hide_render = True
cam = sc.camera
for m in sorted(sc.timeline_markers, key=lambda m: m.frame):
    if m.frame <= frame and m.camera:
        cam = m.camera
if opt("--cam"):
    v = [float(x) for x in opt("--cam").split(",")]
    cd = bpy.data.cameras.new("diag")
    cd.lens = v[6]
    cd.clip_start = 0.02
    cam = bpy.data.objects.new("diag", cd)
    sc.collection.objects.link(cam)
    cam.location = v[:3]
    d = Vector(v[3:6]) - Vector(v[:3])
    cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    for m in list(sc.timeline_markers):
        sc.timeline_markers.remove(m)
sc.camera = cam
if opt("--lit"):
    L = bpy.data.lights.new("diag", 'POINT')
    L.energy = float(opt("--lit"))
    L.shadow_soft_size = 0.3
    lo = bpy.data.objects.new("diag_light", L)
    sc.collection.objects.link(lo)
    lo.parent = cam
    lo.location = (0.15, 0.25, 0.0)
sc.render.filepath = out
bpy.ops.render.render(write_still=True, scene="FILM")
print("WROTE", out)
