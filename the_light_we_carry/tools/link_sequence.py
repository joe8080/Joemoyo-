"""Lay rendered frames out as a complete 2,880-frame sequence.

The film is animated on twos (frames 2k+1 and 2k+2 are the same picture) and the closing puddle shot is a seamless
96-frame loop, so only the odd frames up to the end of the first loop are ever rendered.  This script hard-links
(or copies) each of the 2,880 frame numbers to the render that holds its picture.

  python link_sequence.py <render_dir> <out_dir> [--prefix tlwc_] [--loop-start 2545] [--loop-len 96] [--report]

If the in-between pass is incomplete, a missing odd frame falls back to the previous rendered frame (on fours) and is
listed in the report, so nothing is silently wrong.
"""
import sys, os, shutil, json

a = sys.argv[1:]
src, dst = a[0], a[1]
opt = lambda k, d: a[a.index(k) + 1] if k in a else d
prefix = opt("--prefix", "tlwc_")
loop_start, loop_len = int(opt("--loop-start", 2545)), int(opt("--loop-len", 96))
N = 2880
os.makedirs(dst, exist_ok=True)
have = {int(f[len(prefix):-4]) for f in os.listdir(src) if f.startswith(prefix) and f.endswith(".png") and f[len(prefix):-4].isdigit()}
exact, fallback, missing = 0, [], []
for f in range(1, N + 1):
    g = f
    if g >= loop_start + loop_len:
        g = loop_start + (g - loop_start) % loop_len
    g = g if g % 2 == 1 else g - 1            # on twos
    want = g
    while g not in have and g > 1 and want - g < 6:
        g -= 2
    if g not in have:
        missing.append(f)
        continue
    if g != want:
        fallback.append((f, g))
    else:
        exact += 1
    out = os.path.join(dst, f"frame_{f:04d}.png")
    if os.path.lexists(out):
        os.remove(out)
    try:
        os.link(os.path.join(src, f"{prefix}{g:04d}.png"), out)
    except OSError:
        shutil.copyfile(os.path.join(src, f"{prefix}{g:04d}.png"), out)
rep = {"frames": N, "exact": exact, "fallback_frames": len(fallback), "missing_frames": len(missing),
       "unique_renders_used": len(have), "fallback_examples": fallback[:20], "missing_examples": missing[:20]}
print(json.dumps(rep))
if "--report" in a:
    json.dump({**rep, "fallback": fallback, "missing": missing}, open(os.path.join(dst, "_sequence_report.json"), "w"))
