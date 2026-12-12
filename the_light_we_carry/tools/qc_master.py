"""Quality checks on the finished master.

  python qc_master.py <The_Light_We_Carry.mp4> <final_frames_dir> <sequencer_mix.wav> <sound_events.json> [--report out.json]

Checks: container/stream facts, exact frame count and duration, black or near-black frames outside the final fade,
unexpected repeated frames (the film is on twos, so runs longer than two identical frames are flagged),
audio peak/clipping, clicks at picture cuts, and audio/video sync (the encoded audio against the sequencer mixdown,
and the door-latch transients against the frames where the door reaches its jamb).
"""
import sys, os, json, subprocess, hashlib
import numpy as np
import soundfile as sf

a = sys.argv[1:]
mp4, frames_dir, mix_wav, events_json = a[0], a[1], a[2], a[3]
rep = {}
SR, FPS, N = 48000, 24, 2880
CUTS = [240, 420, 540, 648, 792, 984, 1056, 1104, 1200, 1464, 1584, 1716, 1860, 2016, 2196, 2544]


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


# ---- container
probe = json.loads(run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-show_format", "-of", "json", mp4]))
v = next(s for s in probe["streams"] if s["codec_type"] == "video")
au = next(s for s in probe["streams"] if s["codec_type"] == "audio")
rep["video"] = {k: v.get(k) for k in ("codec_name", "profile", "width", "height", "pix_fmt", "r_frame_rate", "nb_read_frames", "duration", "bit_rate")}
rep["audio"] = {k: au.get(k) for k in ("codec_name", "sample_rate", "channels", "duration", "bit_rate")}
rep["file_mb"] = round(os.path.getsize(mp4) / 1e6, 2)
rep["frame_count_ok"] = int(v["nb_read_frames"]) == N
rep["duration_s"] = float(probe["format"]["duration"])

# ---- picture, from the decoded MP4 (what a viewer gets): mean luma per frame at low resolution
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", mp4, "-vf", "scale=96:54", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True).stdout
lum = np.frombuffer(raw, np.uint8).reshape(-1, 54 * 96).astype(np.float32)
rep["decoded_frames"] = int(lum.shape[0])
mean = lum.mean(1)
dark = [int(i + 1) for i in np.where(mean < 6.0)[0]]
rep["near_black_frames_before_fade"] = [f for f in dark if f < 2833]
rep["first_near_black_frame"] = dark[0] if dark else None
rep["last_frame_mean_luma"] = float(mean[-1])
rep["mean_luma_min_before_fade"] = float(mean[:2832].min())
rep["mean_luma_by_shot"] = {str(c0): round(float(mean[c0:c1].mean()), 1) for c0, c1 in zip([0] + CUTS, CUTS + [N])}

# ---- picture, exact: repeated frames in the final PNG sequence
h = []
for f in range(1, N + 1):
    with open(os.path.join(frames_dir, f"final_{f:04d}.png"), "rb") as fh:
        h.append(hashlib.md5(fh.read()).hexdigest())
runs, k = [], 0
while k < N:
    j = k
    while j + 1 < N and h[j + 1] == h[k]:
        j += 1
    runs.append((k + 1, j - k + 1))
    k = j + 1
rep["frames_present"] = len(h)
rep["identical_runs_longer_than_2"] = [r for r in runs if r[1] > 2 and r[0] < 2860]
rep["pairs_on_twos"] = sum(1 for r in runs if r[1] == 2)
rep["single_frames"] = sum(1 for r in runs if r[1] == 1)

# ---- sound
dec = subprocess.run(["ffmpeg", "-v", "error", "-i", mp4, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"], capture_output=True).stdout
x = np.frombuffer(dec, np.float32).reshape(-1, 2)
ref, _ = sf.read(mix_wav, dtype="float32")
rep["audio_samples_decoded"] = int(len(x))
rep["audio_peak_dbfs"] = float(20 * np.log10(np.abs(x).max() + 1e-12))
rep["audio_samples_at_or_over_0dbfs"] = int((np.abs(x) >= 0.999).sum())
rep["mixdown_peak_dbfs"] = float(20 * np.log10(np.abs(ref).max() + 1e-12))
rms = lambda s: float(20 * np.log10(np.sqrt((s ** 2).mean()) + 1e-12))
rep["audio_rms_dbfs"] = rms(x)
rep["silent_seconds_before_fade"] = [int(s) for s in range(0, 116) if rms(x[s * SR:(s + 1) * SR]) < -60]
# encoded audio vs the sequencer mixdown: lag by cross-correlation of a mono envelope
n = min(len(x), len(ref))
m1, m2 = x[:n].mean(1), ref[:n].mean(1)
seg = slice(40 * SR, 60 * SR)
c = np.correlate(m1[seg][::4], m2[seg][::4], "full")
lag = (int(np.argmax(c)) - (len(m2[seg][::4]) - 1)) * 4
rep["audio_vs_mixdown_lag_samples"] = lag
rep["audio_vs_mixdown_lag_ms"] = round(lag * 1000.0 / SR, 2)
# clicks at cuts: largest sample-to-sample step within +-5 ms of each cut, against the loudest step anywhere
step = np.abs(np.diff(x, axis=0)).max(1)
rep["max_step_overall"] = float(step.max())
cut_steps = {}
for cframe in CUTS:
    s0 = int(cframe * SR / FPS)
    cut_steps[str(cframe)] = round(float(step[max(0, s0 - 240):s0 + 240].max()), 4)
rep["max_step_at_cuts"] = cut_steps
rep["click_suspects_at_cuts"] = [k for k, val in cut_steps.items() if val > 0.25]
# sync of the latch transients against picture events
ev = json.load(open(events_json))["events"]
sync = {}
for tag in ("DOOR_SLAM", "LATCH_FINAL"):
    fr = next(e[0] for e in ev if e[1] == tag)
    s0 = int(fr * SR / FPS)
    win = np.abs(x[s0 - 2400:s0 + 4800]).max(1)
    onset = int(np.argmax(win > 0.5 * win.max())) - 2400
    sync[tag] = {"picture_frame": fr, "audio_onset_offset_ms": round(onset * 1000.0 / SR, 1), "peak": round(float(win.max()), 3)}
rep["latch_sync"] = sync
print(json.dumps(rep, indent=1))
if "--report" in a:
    json.dump(rep, open(a[a.index("--report") + 1], "w"), indent=1)
