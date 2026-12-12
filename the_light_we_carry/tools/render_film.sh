#!/bin/bash
# Final picture render: resumable, 1920x1080, Cycles CPU, one worker using every core.
#   tools/render_film.sh <The_Light_We_Carry.blend> <render_dir> [samples]
# Only the pictures that differ are rendered: odd frames (the film is animated on twos) up to the end of the
# first 96-frame loop of the closing shot (frame 2640).  Pass A renders every fourth frame so the whole film
# exists early; pass B fills in the in-betweens.  Re-run the same command at any time to resume.
set -e
BLEND="$1"; OUT="$2"; SPP="${3:-3}"
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$OUT/logs"
L=$(python3 -c "A=list(range(1,2640,4));B=list(range(3,2640,4));print(','.join(map(str,A+B)))")
nohup python3 "$HERE/render_frames.py" "$BLEND" "$OUT" 100 "$SPP" "$L" >> "$OUT/logs/worker.log" 2>&1 &
echo "started render worker -> $OUT"
