"""Builds The_Light_We_Carry.blend from nothing.  Usage:  python build.py <out.blend> [audio_dir]

Runs inside Blender (blender -b -P build.py -- out.blend) or with the bpy module (python build.py out.blend).
"""
import sys, os, time, shutil
import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from tlwc import common, materials, sets, bike, puppet, anim, stage  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
out = os.path.abspath(argv[0]) if argv else os.path.join(HERE, "..", "The_Light_We_Carry.blend")
audio_dir = os.path.abspath(argv[1]) if len(argv) > 1 else None
FONT = "/usr/share/fonts/opentype/inter/Inter-Light.otf"

t0 = time.time()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.save_as_mainfile(filepath=out)          # so that // relative paths resolve next to the .blend
sc = bpy.context.scene
sc.name = "FILM"
sc.unit_settings.system = 'METRIC'

materials.build_all()
S, B = {}, {}
sets.build(S)
bike.build(B)
pups = {"rider": puppet.Puppet("rider", puppet.STYLES["rider"], 1.0),
        "stranger": puppet.Puppet("stranger", puppet.STYLES["stranger"], 0.97),
        "neighbour": puppet.Puppet("neighbour", puppet.STYLES["neighbour"], 0.95)}
c_fb = common.coll("PUPPET_neighbour")
S["floor_bags"] = {sd: puppet.make_bag(f"neighbour_bag{sd}_on_floor", c_fb, sx) for sd, sx in (("L", -1), ("R", 1))}
track = anim.bake_all(S, B, pups)
cams = stage.build_cameras(sc, track)
stage.setup_render(sc)
stage.build_grade(sc)
# bundle the title font next to the project (it is also packed into the .blend)
font = FONT
if os.path.exists(FONT):
    fdir = os.path.join(os.path.dirname(out), "fonts")
    os.makedirs(fdir, exist_ok=True)
    font = os.path.join(fdir, os.path.basename(FONT))
    shutil.copyfile(FONT, font)
    lic = "/usr/share/doc/fonts-inter/copyright"
    if os.path.exists(lic):
        shutil.copyfile(lic, os.path.join(fdir, "Inter-LICENSE.txt"))
ed = stage.build_edit(sc, cams, audio_dir, font)
for f in bpy.data.fonts:
    if f.filepath and not f.filepath.startswith("<"):
        f.filepath = bpy.path.relpath(f.filepath)
if audio_dir:
    for s in bpy.data.sounds:
        s.filepath = bpy.path.relpath(s.filepath)
sc["about"] = "THE LIGHT WE CARRY - FILM holds the set, puppets, cameras (bound to markers) and the grade. EDIT holds the final cut."
bpy.ops.wm.save_as_mainfile(filepath=out)
print(f"BUILD OK {out} objects={len(bpy.data.objects)} in {time.time() - t0:.1f}s")
