"""Resumable frame renderer.  python render_frames.py <blend> <outdir> <pct> <samples> <frames> [--threads N] [--prefix tlwc_]

<frames> is a comma list of frames or a:b[:step] ranges (1-based, inclusive).  Existing files are skipped, so the
job can be stopped and restarted at any time.  Frames are written to a temp name and renamed when complete.
"""
import sys, os, time
import bpy

a = sys.argv[1:]
blend, outdir, pct, samples, spec = a[0], a[1], int(a[2]), int(a[3]), a[4]
threads = int(a[a.index("--threads") + 1]) if "--threads" in a else 0
prefix = a[a.index("--prefix") + 1] if "--prefix" in a else "tlwc_"
frames = []
for part in spec.split(","):
    if ":" in part:
        b = [int(x) for x in part.split(":")]
        frames += list(range(b[0], b[1] + 1, b[2] if len(b) > 2 else 1))
    else:
        frames.append(int(part))
os.makedirs(outdir, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=blend)
sc = bpy.data.scenes["FILM"]
if bpy.context.window:
    bpy.context.window.scene = sc
sc.render.resolution_percentage = pct
sc.cycles.samples = samples
if threads:
    sc.render.threads_mode = 'FIXED'
    sc.render.threads = threads
if "--quality" in a:
    sc.cycles.denoising_quality = a[a.index("--quality") + 1]
if "--res" in a:
    w, h = a[a.index("--res") + 1].split("x")
    sc.render.resolution_x, sc.render.resolution_y = int(w), int(h)
t_all = time.time()
done = 0
for f in frames:
    final = os.path.join(outdir, f"{prefix}{f:04d}.png")
    if os.path.exists(final):
        continue
    tmp = os.path.join(outdir, f".tmp_{os.getpid()}_{f:04d}.png")
    sc.frame_set(f)
    sc.render.filepath = tmp
    t = time.time()
    bpy.ops.render.render(write_still=True, scene=sc.name)
    os.replace(tmp, final)
    done += 1
    print(f"FRAME {f} {time.time() - t:.1f}s (avg {(time.time() - t_all) / done:.1f}s)", flush=True)
print(f"DONE {done} frames in {time.time() - t_all:.0f}s", flush=True)
