"""Render a few frames straight from the delivered EDIT scene (live scene strips + titles), to compare with the master.

  python verify_edit.py <The_Light_We_Carry.blend> <out_dir> <frame,frame,...>
"""
import sys, os, time
import bpy
blend, out, frames = sys.argv[1], os.path.abspath(sys.argv[2]), [int(x) for x in sys.argv[3].split(",")]
os.makedirs(out, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=blend)
ed = bpy.data.scenes["EDIT"]
if bpy.context.window:
    bpy.context.window.scene = ed
r = ed.render
if hasattr(r.image_settings, "media_type"):
    r.image_settings.media_type = 'IMAGE'
r.image_settings.file_format = 'PNG'
r.image_settings.color_mode = 'RGB'
for f in frames:
    ed.frame_set(f)
    r.filepath = os.path.join(out, f"edit_{f:04d}.png")
    t = time.time()
    bpy.ops.render.render(write_still=True, scene="EDIT")
    print(f"EDIT FRAME {f} {time.time() - t:.1f}s", flush=True)
