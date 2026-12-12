"""Assemble the master picture and sound from the project's own Video Sequencer.

  python assemble_master.py <The_Light_We_Carry.blend> <sequence_dir> <out_dir> [--res 1920x1080] [--frames a:b]

Opens the packaged project, and in the EDIT scene swaps the live 3D scene strips for the already-rendered image
sequence (same pictures, far quicker), leaving the title, credits, fade and the three sound strips exactly as
they are in the delivered edit.  Writes graded final frames (PNG) and the sequencer's own audio mixdown (WAV)
to <out_dir>; ffmpeg then muxes those two into the MP4.  Nothing is saved back into the .blend.
"""
import sys, os
import bpy

a = sys.argv[1:]
blend, seq, out = a[0], os.path.abspath(a[1]), os.path.abspath(a[2])
opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
os.makedirs(os.path.join(out, "frames"), exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=blend)
ed = bpy.data.scenes["EDIT"]
if bpy.context.window:
    bpy.context.window.scene = ed
se = ed.sequence_editor
for s in list(se.strips):
    if s.type == 'SCENE':
        se.strips.remove(s)
files = sorted(f for f in os.listdir(seq) if f.startswith("frame_") and f.endswith(".png"))
assert len(files) == 2880, f"expected 2880 frames in {seq}, found {len(files)}"
st = se.strips.new_image("PICTURE_rendered_sequence", os.path.join(seq, files[0]), channel=1, frame_start=1)
for f in files[1:]:
    st.elements.append(f)
st.colorspace_settings.name = 'sRGB'
st.blend_type = 'REPLACE'
if opt("--res"):
    w, h = opt("--res").split("x")
    ed.render.resolution_x, ed.render.resolution_y = int(w), int(h)
    st.transform.scale_x = st.transform.scale_y = 1.0
    for t in se.strips:                      # text sizes are in pixels of the full-size frame
        if t.type == 'TEXT':
            t.font_size = t.font_size * int(w) / 1920.0
r = ed.render
r.use_sequencer, r.use_compositing = True, False
r.dither_intensity = 0.0            # the source frames are already dithered 8-bit; keep held frames bit-identical
if hasattr(r.image_settings, "media_type"):
    r.image_settings.media_type = 'IMAGE'
r.image_settings.file_format = 'PNG'
r.image_settings.color_mode = 'RGB'
r.image_settings.color_depth = '8'
r.image_settings.compression = 15
r.filepath = os.path.join(out, "frames", "final_")
if opt("--frames"):
    f0, f1 = [int(x) for x in opt("--frames").split(":")]
    ed.frame_start, ed.frame_end = f0, f1
print("STRIPS", [(s.name, s.type, s.channel, s.frame_final_start, s.frame_final_duration) for s in se.strips], flush=True)
ctx = {"scene": ed}
with bpy.context.temp_override(**ctx):
    if "--no-audio" not in a:
        bpy.ops.sound.mixdown(filepath=os.path.join(out, "sequencer_mix.wav"), container='WAV', codec='PCM', format='S24', mixrate=48000, check_existing=False)
        print("MIXDOWN OK", flush=True)
    bpy.ops.render.render(animation=True, scene="EDIT")
print("ASSEMBLE OK", out)
