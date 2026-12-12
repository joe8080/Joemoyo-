"""Original sound design and score for THE LIGHT WE CARRY, synthesised from scratch (numpy/scipy only).

No samples, no third-party recordings: every sound is generated here, so the track is fully original.
Event timings (footsteps, wheel ticks, door) are read from the animation code so sound and picture stay in sync.

  python make_audio.py <out_dir>      -> ambience.flac, foley.flac, music.flac, mix.wav, events.json
"""
import sys, os, math, json
import numpy as np
from scipy import signal
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import bpy  # noqa: F401  (mathutils comes with it)
from mathutils import Vector
from tlwc import anim, stage, sets, bike as bk

SR = 48000
FPS = 24
N = 2880 * SR // FPS
rng = np.random.default_rng(2026)
out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "out")
os.makedirs(out_dir, exist_ok=True)


def fr(i):
    return int(round(i * SR / FPS))


def noise(n, color='white'):
    x = rng.standard_normal(n)
    if color == 'pink':
        b = [0.049922035, -0.095993537, 0.050612699, -0.004408786]
        a = [1, -2.494956002, 2.017265875, -0.522189400]
        x = signal.lfilter(b, a, x) * 6
    elif color == 'brown':
        x = signal.lfilter([0.02], [1, -0.998], x) * 4
    return x


def bp(x, lo, hi, order=2):
    sos = signal.butter(order, [lo, hi], btype='band', fs=SR, output='sos')
    return signal.sosfilt(sos, x)


def lp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, btype='low', fs=SR, output='sos'), x)


def hp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, btype='high', fs=SR, output='sos'), x)


def env_from_keys(keys, n=N, per_frame=True):
    """Piecewise-linear envelope from [(frame, value), ...]."""
    xs = np.array([fr(k[0]) for k in keys], dtype=float)
    ys = np.array([k[1] for k in keys], dtype=float)
    return np.interp(np.arange(n), xs, ys)


def smooth_env(e, ms=20):
    k = int(SR * ms / 1000)
    return np.convolve(e, np.ones(k) / k, mode='same')


def place(buf, x, start, gain=1.0, pan=0.0):
    """Add mono x into stereo buf at sample start with constant-power pan (-1..1)."""
    if start >= buf.shape[0] or start + len(x) <= 0:
        return
    s0 = max(0, start)
    x = x[s0 - start:]
    n = min(len(x), buf.shape[0] - s0)
    th = (pan + 1) * math.pi / 4
    buf[s0:s0 + n, 0] += x[:n] * gain * math.cos(th)
    buf[s0:s0 + n, 1] += x[:n] * gain * math.sin(th)


def mixs(*xs):
    """Sum mono signals of different lengths."""
    n = max(len(x) for x in xs)
    y = np.zeros(n)
    for x in xs:
        y[:len(x)] += x
    return y


def reverb_ir(seconds, bright=5000, seed=1, predelay=0.012):
    r = np.random.default_rng(seed)
    n = int(SR * seconds)
    t = np.arange(n) / SR
    ir = np.stack([r.standard_normal(n), r.standard_normal(n)], 1) * np.exp(-t * 6.9 / seconds)[:, None]
    ir = np.stack([lp(ir[:, 0], bright), lp(ir[:, 1], bright)], 1)
    pd = int(SR * predelay)
    ir = np.concatenate([np.zeros((pd, 2)), ir])
    return ir / np.sqrt((ir ** 2).sum(0)).max()


def convolve_st(x, ir, wet):
    y = np.stack([signal.fftconvolve(x[:, c], ir[:, c])[:x.shape[0]] for c in range(2)], 1)
    return x + wet * y


# ------------------------------------------------------------------ geometry
track = anim.BikeTrack()
CAMS = stage.camera_table(track)


def shot_at(i):
    k = 0
    for j, s in enumerate(anim.SHOTS):
        if i >= s[1]:
            k = j
    return k


def cam_at(i):
    k = shot_at(i)
    name = anim.SHOTS[k][2]
    la, ta, lb, tb = CAMS[name][:4]
    a0, a1 = anim.SHOTS[k][1], anim.SHOT_END[k]
    u = (i - a0) / max(1, a1 - a0)
    loc = Vector(la).lerp(Vector(lb), u)
    tgt = Vector(ta).lerp(Vector(tb), u)
    return loc, (tgt - loc).normalized()


def inside(p):
    return p.y > 4.2 and p.z > -5


def hear(i, pos, floor=0.3):
    """Gain, pan and 'muffled' for a sound at world pos heard from the current camera."""
    loc, fwd = cam_at(i)
    d = Vector(pos) - loc
    dist = d.length
    right = Vector((fwd.y, -fwd.x, 0)).normalized()
    pan = max(-0.8, min(0.8, d.normalized().dot(right) * 0.9)) if dist > 0.05 else 0.0
    gain = max(floor, 1.0 / (1.0 + (dist / 3.0) ** 1.2))
    muffled = inside(loc) != inside(Vector(pos))
    if muffled:
        gain *= 0.4 + 0.5 * min(1.0, anim.door_angle(i) / 60.0)
    return gain, pan, muffled and anim.door_angle(i) < 25


# ============================================================== AMBIENCE STEM
def make_ambience():
    amb = np.zeros((N, 2))
    # --- rain beds (decorrelated L/R)
    def rain_bed():
        w = noise(N)
        hiss = bp(w, 2500, 11000) * 0.5 + hp(w, 6000) * 0.25
        roar = bp(noise(N, 'pink'), 250, 1400) * 0.9
        return hiss, roar
    hL, rL = rain_bed()
    hR, rR = rain_bed()
    mid = noise(N, 'pink')
    slow = 1.0 + 0.18 * lp(noise(N), 0.35) * 30          # gust-driven swell
    slow = np.clip(slow, 0.6, 1.5)
    ext_hiss = np.stack([hL, hR], 1) * slow[:, None]
    ext_roar = np.stack([rL + 0.4 * bp(mid, 250, 1400), rR + 0.4 * bp(mid, 250, 1400)], 1) * slow[:, None]
    # interior perspective: rain heard through walls and glass
    muff = np.stack([lp(rL + hL * 0.3, 700, 3), lp(rR + hR * 0.3, 700, 3)], 1)

    # per-frame perspective: 0 = fully outside, 1 = fully inside behind a closed door
    ins = np.zeros(2881)
    opn = np.zeros(2881)
    close_up = np.zeros(2881)
    for i in range(2881):
        loc, _ = cam_at(min(i, 2879))
        ins[i] = 1.0 if inside(loc) else 0.0
        opn[i] = min(1.0, anim.door_angle(min(i, 2879)) / 70.0)
        close_up[i] = 1.0 if anim.SHOTS[shot_at(min(i, 2879))][2] in ("C01_puddle", "C06_tread_low", "C17_puddle_doorway") else 0.0
    t = np.arange(N) * FPS / SR
    ins_s = smooth_env(np.interp(t, np.arange(2881), ins), 30)
    opn_s = smooth_env(np.interp(t, np.arange(2881), opn), 60)
    cu_s = smooth_env(np.interp(t, np.arange(2881), close_up), 30)
    ext_gain = (1 - ins_s) + ins_s * (0.10 + 0.55 * opn_s)
    int_gain = ins_s * (1.0 - 0.6 * opn_s)
    amb += ext_hiss * (0.050 * ext_gain * (1 + 0.5 * cu_s))[:, None]
    amb += ext_roar * (0.060 * ext_gain)[:, None]
    amb += muff * (0.11 * int_gain)[:, None]

    # --- drops on standing water for the puddle and tread close-ups
    plinks = np.zeros((N, 2))
    for i0, i1, rate in ((0, 240, 16), (792, 984, 8), (2544, 2880, 14)):
        n_ev = int((i1 - i0) / FPS * rate)
        for _ in range(n_ev):
            s = fr(rng.uniform(i0, i1))
            f0 = rng.uniform(900, 2600)
            dur = rng.uniform(0.02, 0.06)
            tt = np.arange(int(SR * dur)) / SR
            x = np.sin(2 * np.pi * (f0 * tt + 0.5 * f0 * 9 * tt * tt)) * np.exp(-tt / (dur * 0.3))
            place(plinks, x, s, rng.uniform(0.004, 0.02), rng.uniform(-0.9, 0.9))
    amb += plinks

    # --- wind: low moan plus gusts tied to the door moments
    gust = env_from_keys([(0, 0.35), (150, 0.5), (240, 0.6), (420, 0.45), (648, 0.4), (1100, 0.45), (1158, 0.6), (1168, 1.0), (1180, 0.5),
                          (1255, 0.55), (1266, 1.0), (1282, 0.5), (1372, 0.5), (1380, 0.85), (1396, 0.5), (1540, 0.5), (1560, 0.95),
                          (1580, 0.3), (1990, 0.4), (2000, 0.9), (2012, 0.6), (2292, 0.5), (2380, 0.6), (2396, 0.25), (2544, 0.3), (2880, 0.25)])
    wn = noise(N, 'pink')
    wind = bp(wn, 90, 420) * 1.2 + bp(noise(N, 'pink'), 400, 900) * 0.35 * gust
    wind_st = np.stack([wind, np.roll(wind, 911)], 1) * (gust * (0.25 + 0.75 * (1 - ins_s * (1 - 0.7 * opn_s))))[:, None]
    amb += wind_st * 0.085

    # --- sea: slow wash against the wall, outside only
    swell = 0.5 + 0.5 * np.sin(2 * np.pi * (np.arange(N) / SR) / 7.3 + 1.0) ** 3
    sea = lp(noise(N, 'pink'), 500) * (0.3 + 0.7 * np.clip(swell, 0, 1))
    amb += np.stack([sea, np.roll(sea, 4001)], 1) * (0.05 * (1 - ins_s))[:, None]

    # --- mains world before the blackout: hum, lamp buzz, life behind the windows
    pw = np.array([anim.power(i) for i in range(2881)])
    pw_s = smooth_env(np.interp(t, np.arange(2881), pw), 8)
    ts = np.arange(N) / SR
    hum = (np.sin(2 * np.pi * 50 * ts) * 0.5 + np.sin(2 * np.pi * 100 * ts + 0.4) * 0.6 + np.sin(2 * np.pi * 150 * ts) * 0.22
           + np.sin(2 * np.pi * 250 * ts) * 0.08)
    buzz = bp(np.sign(np.sin(2 * np.pi * 100 * ts)) * (0.6 + 0.4 * noise(N)), 1800, 5200) * 0.08
    murmur = bp(noise(N, 'pink'), 280, 1500) * (0.5 + 0.5 * np.clip(lp(noise(N), 3.0) * 25, -1, 1)) * 0.16
    tele = (np.sin(2 * np.pi * 392 * ts) + np.sin(2 * np.pi * 494 * ts)) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.22 * ts)) * 0.012
    world = np.stack([hum * 0.030 + buzz + murmur * 0.6 + tele, hum * 0.030 + buzz * 0.6 + murmur + tele * 0.4], 1)
    amb += world * (pw_s * 0.9)[:, None]
    # the blackout itself: breaker clunk, then everything electrical winding down
    b0 = fr(154)
    tt = np.arange(int(SR * 0.5)) / SR
    clunk = np.sin(2 * np.pi * 62 * tt) * np.exp(-tt / 0.07) + 0.5 * bp(noise(len(tt)), 900, 3000) * np.exp(-tt / 0.012)
    place(amb, clunk / np.abs(clunk).max(), b0, 0.20, 0.0)
    tt = np.arange(int(SR * 2.2)) / SR
    f = 96 * np.exp(-tt * 1.1) + 22
    wind_down = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt / 0.75) * 0.09
    place(amb, wind_down, b0, 1.0, -0.2)
    for fi, lvl in ((144, 0.12), (148, 0.16), (152, 0.2)):           # relay chatter on the flicker
        tk = bp(noise(int(SR * 0.03)), 1500, 6000) * np.exp(-np.arange(int(SR * 0.03)) / (SR * 0.006))
        place(amb, tk, fr(fi), lvl, 0.3)

    # --- thunder after the flash (frame 244), far out over the water
    tt = np.arange(int(SR * 7.0)) / SR
    rumble = lp(noise(len(tt), 'brown'), 110, 3) * (np.exp(-tt / 2.2) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * tt) ** 2))
    crack = bp(noise(len(tt), 'pink'), 150, 700) * np.exp(-tt / 0.5) * 0.25
    th = (rumble * 2.6 + crack) * np.minimum(1, tt / 0.15)
    place(amb, th / np.abs(th).max(), fr(244 + 30), 0.17, -0.3)

    # --- emergency lighting: the faint inverter whine that comes with the amber
    em = np.array([anim.emergency(i) for i in range(2881)])
    em_s = smooth_env(np.interp(t, np.arange(2881), em), 40)
    whine = (np.sin(2 * np.pi * 2950 * ts) * 0.5 + np.sin(2 * np.pi * 5900 * ts) * 0.2) * 0.0035
    amb += np.stack([whine, whine * 0.7], 1) * (em_s * ins_s)[:, None]
    # room tone inside
    tone = lp(noise(N, 'brown'), 160) * 0.5
    amb += np.stack([tone, np.roll(tone, 733)], 1) * (0.05 * ins_s)[:, None]
    return amb


# ================================================================= FOLEY STEM
def click(f=3600, dur=0.004, q=0.0009):
    n = int(SR * 0.02)
    tt = np.arange(n) / SR
    return (np.sin(2 * np.pi * f * tt) + 0.6 * np.sin(2 * np.pi * f * 1.83 * tt)) * np.exp(-tt / q) + \
        bp(rng.standard_normal(n), 2500, 9000) * np.exp(-tt / 0.0006) * 0.7


def footstep(surface, weight=1.0):
    n = int(SR * 0.22)
    tt = np.arange(n) / SR
    thud = np.sin(2 * np.pi * (95 - 60 * tt * 4).clip(40) * tt) * np.exp(-tt / 0.03) * 0.9
    if surface == 'tile':
        scuff = bp(rng.standard_normal(n), 900, 5200) * np.exp(-tt / 0.018) * 0.65
        squeak = np.sin(2 * np.pi * (1500 + 500 * rng.random()) * tt) * np.exp(-((tt - 0.05) / 0.012) ** 2) * 0.05
        x = thud * 0.7 + scuff + squeak
    elif surface == 'stone':
        scuff = bp(rng.standard_normal(n), 500, 3800) * np.exp(-tt / 0.022) * 0.7
        splash = hp(rng.standard_normal(n), 3500) * np.exp(-tt / 0.05) * 0.22
        x = thud + scuff + splash
    else:   # wet road / pavement
        scuff = bp(rng.standard_normal(n), 400, 3000) * np.exp(-tt / 0.03) * 0.6
        splash = hp(rng.standard_normal(n), 3000) * np.exp(-tt / 0.07) * 0.35
        x = thud * 0.8 + scuff + splash
    return x * weight * (0.85 + 0.3 * rng.random())


def surface_at(p):
    if p.y > 4.0:
        return 'tile'
    if abs(p.x) < 1.6 and p.y > 0.95:
        return 'stone'
    return 'wet'


def latch(metal=1.0):
    n = int(SR * 0.25)
    tt = np.arange(n) / SR
    x = (np.sin(2 * np.pi * 2150 * tt) * np.exp(-tt / 0.012) + 0.7 * np.sin(2 * np.pi * 3870 * tt) * np.exp(-tt / 0.007)
         + 0.5 * np.sin(2 * np.pi * 760 * tt) * np.exp(-tt / 0.03)) * metal
    x += np.sin(2 * np.pi * 128 * tt) * np.exp(-tt / 0.045) * 0.8
    x[:int(SR * 0.002)] += rng.standard_normal(int(SR * 0.002)) * 0.6
    # the second, softer tick of the bolt seating
    d = int(SR * 0.055)
    x[d:] += 0.45 * x[:-d]
    return x


def door_thump(weight=1.0):
    n = int(SR * 0.7)
    tt = np.arange(n) / SR
    x = np.sin(2 * np.pi * (74 - 20 * tt).clip(45) * tt) * np.exp(-tt / 0.11) * 1.2
    x += bp(rng.standard_normal(n), 180, 900) * np.exp(-tt / 0.04) * 0.55
    x += bp(rng.standard_normal(n), 2200, 6500) * np.exp(-tt / 0.09) * 0.12 * (1 + np.sin(2 * np.pi * 31 * tt))   # glass rattle
    return x * weight


def creak(dur, f0=260, f1=420):
    n = int(SR * dur)
    tt = np.arange(n) / SR
    f = f0 + (f1 - f0) * tt / dur + 25 * np.sin(2 * np.pi * 5.3 * tt)
    ph = 2 * np.pi * np.cumsum(f) / SR
    stick = (signal.sawtooth(ph) * 0.5 + np.sin(ph * 2.01) * 0.3)
    gate = (np.sin(2 * np.pi * 17 * tt + 3 * np.sin(2 * np.pi * 2.1 * tt)) > 0.1).astype(float)
    x = bp(stick * lp(gate, 200), 300, 2600) * np.sin(np.pi * tt / dur) ** 0.7
    return x


def whoosh(dur, lo=300, hi=2500):
    n = int(SR * dur)
    tt = np.arange(n) / SR
    return bp(rng.standard_normal(n), lo, hi) * np.sin(np.pi * tt / dur) ** 2


def make_foley():
    fo = np.zeros((N, 2))
    wet = np.zeros((N, 2))            # send to the lobby reverb
    events = []

    # intended peak level of each sound at the microphone (before distance), and how far it may fall with distance
    LEVEL = {"tick": 0.10, "step_rider": 0.26, "step_stranger": 0.24, "step_neighbour": 0.26, "rider_foot_down": 0.30, "cane": 0.22,
             "cane_slip": 0.07, "lamp_ratchet": 0.20, "glove_on_lamp": 0.12, "bars_turn": 0.05, "ride_off": 0.09, "hand_on_brass": 0.16,
             "latch_open": 0.34, "door_creak": 0.11, "gust": 0.20, "door_shove": 0.30, "door_shudder": 0.22, "DOOR_SLAM": 0.62,
             "LATCH": 0.50, "bags_down": 0.24, "hands_on_bar": 0.16, "bike_bump": 0.34, "wheel_over_threshold": 0.30,
             "bike_on_radiator": 0.14, "DOOR_CLOSE": 0.46, "LATCH_FINAL": 0.62, "exhale": 0.07, "bags_up": 0.16, "bag_rustle": 0.04}
    FLOOR = {"DOOR_SLAM": 0.85, "LATCH": 0.85, "LATCH_FINAL": 0.9, "DOOR_CLOSE": 0.85, "latch_open": 0.7, "lamp_ratchet": 0.6,
             "bike_bump": 0.6, "wheel_over_threshold": 0.7, "cane": 0.5, "step_stranger": 0.45, "step_neighbour": 0.45,
             "step_rider": 0.45, "rider_foot_down": 0.5, "tick": 0.25, "hand_on_brass": 0.7, "hands_on_bar": 0.7, "bags_down": 0.6}

    AT_DOOR = {"latch_open", "door_creak", "door_shove", "door_shudder", "DOOR_SLAM", "LATCH", "hands_on_bar", "hand_on_brass",
               "DOOR_CLOSE", "LATCH_FINAL", "wheel_over_threshold"}

    def emit(i, pos, x, gain, tag, room=None):
        gain = LEVEL.get(tag, gain)
        x = x / (np.abs(x).max() + 1e-9)
        ii = min(max(int(i), 0), 2879)
        if tag in AT_DOOR:      # the door is the boundary between inside and outside: never heard through a wall
            pos = (pos[0], 4.35 if inside(cam_at(ii)[0]) else 3.9, pos[2])
        g, pan, muffled = hear(ii, pos, FLOOR.get(tag, 0.3))
        if muffled:
            x = lp(x, 900)
        loc, _ = cam_at(min(max(int(i), 0), 2879))
        s = fr(i)
        place(fo, x, s, gain * g, pan)
        if (room if room is not None else (inside(loc) and inside(Vector(pos)))):
            place(wet, x, s, gain * g, pan)
        events.append((round(i, 2), tag, round(gain * g, 4)))

    # ---- bicycle freewheel: one tick every 1/20th of a wheel turn, straight from the animation
    states = [track.state(i) for i in range(2880)]
    dist = np.array([-s["wr"] * bk.R_WHEEL for s in states])
    seg = [(0, 258), (1640, 2262)]
    step = 2 * math.pi * bk.R_WHEEL / 20.0
    for a, b in seg:
        nxt = math.ceil(dist[a] / step) * step
        for i in range(a, b - 1):
            d0, d1 = dist[i], dist[i + 1]
            while d1 > d0 and nxt <= d1:
                if nxt >= d0:
                    ti = i + (nxt - d0) / (d1 - d0)
                    pos = states[i]["pos"] + Vector((0, 0, 0.34))
                    emit(ti, pos, click(3300 + 500 * rng.random()), 0.16, "tick")
                nxt += step
            if d1 < d0:
                nxt = math.ceil(d1 / step) * step
    # ---- tyres through standing water (S1) and over the wet lobby floor (S6a)
    n0, n1 = fr(60), fr(170)
    e = env_from_keys([(60, 0), (84, 0.6), (104, 1.0), (128, 0.6), (150, 0.2), (170, 0)])[n0:n1]
    hissy = hp(rng.standard_normal(n1 - n0), 1800) * (0.6 + 0.4 * np.clip(lp(rng.standard_normal(n1 - n0), 30) * 12, -1, 1))
    pan = np.interp(np.arange(n1 - n0), [0, n1 - n0], [-0.7, 0.7])
    fo[n0:n1, 0] += hissy * e * 0.07 * np.cos((pan + 1) * np.pi / 4)
    fo[n0:n1, 1] += hissy * e * 0.07 * np.sin((pan + 1) * np.pi / 4)
    lowsw = bp(rng.standard_normal(n1 - n0), 200, 900) * e * 0.05
    fo[n0:n1, 0] += lowsw * 0.7
    fo[n0:n1, 1] += lowsw * 0.7
    events.append((104, "wheel_through_puddle", 0.085))
    n0, n1 = fr(2080), fr(2225)
    e = env_from_keys([(2080, 0), (2092, 0.5), (2150, 1.0), (2200, 0.6), (2225, 0)])[n0:n1]
    sq = hp(rng.standard_normal(n1 - n0), 2500) * e * 0.02
    fo[n0:n1, 0] += sq
    fo[n0:n1, 1] += sq * 0.8
    # ---- brakes: rubber on a wet rim, then a foot finding the road
    n0, n1 = fr(172), fr(258)
    e = env_from_keys([(172, 0), (180, 1), (240, 0.5), (258, 0)])[n0:n1]
    g, pan_, _ = hear(215, states[215]["pos"])
    rub = bp(rng.standard_normal(n1 - n0), 1200, 3400) * e * (0.7 + 0.3 * np.sin(2 * np.pi * 23 * np.arange(n1 - n0) / SR))
    place(fo, rub, n0, 0.05 * g + 0.012, pan_)
    emit(256, states[256]["pos"], footstep('wet', 1.0), 0.30, "rider_foot_down")

    # ---- footsteps, read from the walk engine
    class Dummy:
        def __init__(self, s):
            self.s, self.stand, self.cane_len = s, 0.98 * s, 0.845
    who = (("rider", anim.rider_pose_fn(Dummy(1.0), track), 0.9), ("stranger", anim.stranger_pose_fn(Dummy(0.97)), 0.75),
           ("neighbour", anim.neighbour_pose_fn(Dummy(0.95), None), 0.85))
    for name, fn, wgt in who:
        for w in fn.walks:
            for sd in ('L', 'R'):
                for e_ in w.ev[sd][1:]:
                    t_land, pos = e_[1], e_[2]
                    if pos.z < -5:
                        continue
                    if name == "stranger" and t_land > 1580:
                        continue
                    if name == "neighbour" and (1545 < t_land < 1584):
                        continue
                    emit(t_land, pos, footstep(surface_at(pos), wgt), 0.34, f"step_{name}")
                    if name == "neighbour" and t_land < 1900 or (name == "neighbour" and t_land > 2500):
                        emit(t_land + 1, pos + Vector((0, 0, 0.6)), bp(rng.standard_normal(int(SR * 0.12)), 1500, 7000)
                             * np.hanning(int(SR * 0.12)), 0.035, "bag_rustle")
    # ---- the stranger's stick
    def cane_tap(i, pos, g=0.26):
        n = int(SR * 0.12)
        tt = np.arange(n) / SR
        x = np.sin(2 * np.pi * 1250 * tt) * np.exp(-tt / 0.006) + np.sin(2 * np.pi * 410 * tt) * np.exp(-tt / 0.02) * 0.8 \
            + bp(rng.standard_normal(n), 800, 4000) * np.exp(-tt / 0.004) * 0.5
        emit(i, pos, x, g, "cane")
    for k in range(8):
        cane_tap(4 + 22 + 30 * k, (-5.2 + 0.68 * k, 0.9, 0.12), 0.2)
    for i, p in ((460, (-0.43, 1.07, 0.28)), (480, (-0.43, 1.07, 0.28)), (510, (-0.44, 0.84, 0.12)), (845, (-0.43, 1.13, 0.28)),
                 (982, (-0.43, 1.43, 0.44)), (1014, (-0.43, 1.74, 0.6)), (1040, (-0.43, 2.04, 0.76)), (1064, (-0.43, 2.34, 0.92)),
                 (1092, (-0.43, 2.7, 1.08))):
        cane_tap(i, p)
    # a little scrape as the stick slides off the wet edge (S2b)
    emit(492, (-0.43, 1.05, 0.28), bp(rng.standard_normal(int(SR * 0.3)), 1500, 5000) * np.linspace(1, 0, int(SR * 0.3)) ** 2, 0.06, "cane_slip")

    # ---- the lamp on its bracket: a ratchet as it tilts (S3a), small corrections (S3b-d)
    lamp_pos = lambda i: states[i]["M"] @ Vector((0, 0.95, 1.04))
    for i in list(range(737, 780, 5)) + [940, 950, 958, 1008, 1014, 1038, 1044, 1066, 1074, 1094]:
        emit(i, lamp_pos(i), click(2100, q=0.0016) * 0.8, 0.26, "lamp_ratchet")
    emit(692, lamp_pos(692), bp(rng.standard_normal(int(SR * 0.08)), 300, 2500) * np.hanning(int(SR * 0.08)), 0.2, "glove_on_lamp")
    emit(704, lamp_pos(704), creak(1.5, 180, 240) * 0.5, 0.05, "bars_turn")
    # he rides on (off screen, S4b): two pedal strokes and the chain
    for k in range(6):
        emit(1262 + 7 * k, (-3.5 - 0.8 * k, -1.4, 0.4), click(1500, q=0.003) * 0.6, 0.11, "ride_off")

    # ---- the door
    door_pos = Vector((0.3, 4.05, 2.1))
    emit(1121, door_pos, bp(rng.standard_normal(int(SR * 0.06)), 400, 3000) * np.hanning(int(SR * 0.06)), 0.22, "hand_on_brass")
    emit(1125, door_pos, latch(0.8), 0.36, "latch_open")
    emit(1128, door_pos, creak(1.3, 230, 380), 0.10, "door_creak")
    emit(1160, door_pos, whoosh(0.9), 0.20, "gust")
    emit(1166, door_pos, door_thump(0.5), 0.24, "door_shove")
    emit(1190, door_pos, creak(1.7, 250, 430), 0.09, "door_creak")
    emit(1262, door_pos, whoosh(0.8), 0.18, "gust")
    emit(1268, door_pos, door_thump(0.4), 0.2, "door_shudder")
    emit(1274, door_pos, creak(0.9, 300, 380), 0.07, "door_creak")
    emit(1380, door_pos, door_thump(0.25), 0.16, "door_shudder")
    emit(1548, door_pos, whoosh(1.0, 200, 1800), 0.2, "gust")
    emit(1571, door_pos, door_thump(1.0), 0.55, "DOOR_SLAM")
    emit(1572.5, door_pos, latch(1.0), 0.5, "LATCH")
    emit(1902, (1.9, 6.9, 1.2), mixs(footstep('tile', 0.5), bp(rng.standard_normal(int(SR * 0.2)), 1200, 6000) * np.hanning(int(SR * 0.2)) * 0.6),
         0.3, "bags_down")
    emit(1972, door_pos, bp(rng.standard_normal(int(SR * 0.06)), 400, 3000) * np.hanning(int(SR * 0.06)), 0.2, "hands_on_bar")
    emit(1975, door_pos, latch(0.8), 0.42, "latch_open")
    emit(1978, door_pos, creak(1.0, 220, 330), 0.10, "door_creak")
    emit(1996, door_pos, whoosh(0.7), 0.16, "gust")
    emit(2004, door_pos, creak(1.4, 240, 400), 0.09, "door_creak")
    # bike up the steps: every heave is a tyre bumping a stone nosing, chain slapping the stay
    prog = [track.progress(i) for i in range(1716, 2120)]
    for k in range(1, len(prog) - 1):
        i = 1716 + k
        acc = prog[k + 1] - 2 * prog[k] + prog[k - 1]
        if prog[k] - prog[k - 1] > 0.012 and prog[k + 1] - prog[k] <= 0.012:
            p = states[i]["pos"]
            n = int(SR * 0.25)
            tt = np.arange(n) / SR
            bump = np.sin(2 * np.pi * 85 * tt) * np.exp(-tt / 0.035) + bp(rng.standard_normal(n), 300, 1500) * np.exp(-tt / 0.02) * 0.6
            rattle = bp(rng.standard_normal(n), 2500, 8000) * np.exp(-tt / 0.05) * (0.5 + 0.5 * np.sin(2 * np.pi * 47 * tt)) * 0.35
            emit(i, p, bump + rattle, 0.42, "bike_bump")
    emit(2090, (0.2, 4.2, 1.2), mixs(footstep('tile', 0.9), click(900, q=0.004)), 0.36, "wheel_over_threshold")
    emit(2236, (2.6, 6.2, 1.6), (np.sin(2 * np.pi * 520 * np.arange(int(SR * 0.5)) / SR) * np.exp(-np.arange(int(SR * 0.5)) / (SR * 0.09))
                                 + np.sin(2 * np.pi * 1310 * np.arange(int(SR * 0.5)) / SR) * np.exp(-np.arange(int(SR * 0.5)) / (SR * 0.05)) * 0.6), 0.14, "bike_on_radiator")
    # the door closes on its own weight: closer hiss, the thump, the latch
    n0, n1 = fr(2330), fr(2390)
    hiss = hp(rng.standard_normal(n1 - n0), 4000) * env_from_keys([(2330, 0), (2340, 1), (2384, 0.8), (2390, 0)])[n0:n1]
    g, pan_, _ = hear(2360, door_pos)
    place(fo, hiss, n0, 0.02 * g, pan_)
    emit(2390.5, door_pos, door_thump(0.7), 0.5, "DOOR_CLOSE")
    emit(2392, door_pos, latch(1.0), 0.62, "LATCH_FINAL")
    # one long breath out, and the bags again
    n = int(SR * 1.3)
    tt = np.arange(n) / SR
    breath = bp(rng.standard_normal(n), 700, 3200) * np.sin(np.pi * tt / 1.3) ** 1.5 * (1 - 0.5 * tt / 1.3)
    emit(2408, (2.0, 5.8, 2.6), breath, 0.06, "exhale")
    emit(2500, (1.7, 6.8, 1.3), bp(rng.standard_normal(int(SR * 0.35)), 1200, 6000) * np.hanning(int(SR * 0.35)), 0.2, "bags_up")

    ir = reverb_ir(0.9, 6500, seed=3)
    wet_r = np.stack([signal.fftconvolve(wet[:, c], ir[:, c])[:N] for c in range(2)], 1)
    fo += 0.5 * wet_r
    return fo, sorted(events)


# ================================================================= MUSIC STEM
def piano(f0, dur, vel=0.6):
    n = int(SR * dur)
    tt = np.arange(n) / SR
    x = np.zeros(n)
    B = 0.00035
    for k in range(1, 13):
        f = f0 * k * math.sqrt(1 + B * k * k)
        if f > 9000:
            break
        amp = (1.0 / k ** 1.55) * math.exp(-((k - 1) * 0.32) * (1 - vel))       # softer touch, darker tone
        dec = (0.55 + 0.22 * k) * (f0 / 261.6) ** 0.4
        for det in (-0.4, 0.45):
            x += amp * 0.5 * np.sin(2 * np.pi * f * (1 + det * 0.0006) * tt + k * 0.7 + det) * np.exp(-tt * dec)
    hammer = lp(rng.standard_normal(n), 2400) * np.exp(-tt / 0.012) * 0.10
    x = (x + hammer) * np.minimum(1.0, tt / 0.006)
    rel = int(SR * 0.25)
    x[-rel:] *= np.linspace(1, 0, rel) ** 2
    return lp(x, 3200 + 3000 * vel) * vel


def pad(freqs, dur, attack=3.0, release=4.0, bright=900):
    n = int(SR * dur)
    tt = np.arange(n) / SR
    L = np.zeros(n)
    R = np.zeros(n)
    for f in freqs:
        for k, det in enumerate((-0.0035, 0.0, 0.0031)):
            vib = 1 + 0.0016 * np.sin(2 * np.pi * (0.17 + 0.05 * k) * tt + f)
            ph = 2 * np.pi * np.cumsum(f * (1 + det) * vib) / SR
            v = np.sin(ph) + 0.33 * np.sin(2 * ph + 0.5) + 0.12 * np.sin(3 * ph + 1.1) + 0.05 * np.sin(4 * ph)
            (L if k != 2 else R)[:] += v * (0.6 if k == 1 else 1.0)
            if k == 1:
                R += v * 0.6
    e = np.minimum(1.0, tt / attack) ** 1.5 * np.minimum(1.0, (dur - tt) / release) ** 1.5
    breath = 1 + 0.12 * np.sin(2 * np.pi * tt / 9.0)
    return np.stack([lp(L, bright), lp(R, bright)], 1) * (e * breath)[:, None] / (3 * len(freqs))


NOTE = {n: 440.0 * 2 ** ((k - 57) / 12) for k, n in enumerate(
    [f"{p}{o}" for o in range(0, 8) for p in ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")])}


def make_music():
    mu = np.zeros((N, 2))
    dry = np.zeros((N, 2))

    def note(sec, name, dur=5.0, vel=0.55, pan=0.0):
        place(dry, piano(NOTE[name], dur, vel), int(sec * SR), 0.5, pan)

    def padat(sec, names, dur, gain=1.0, **kw):
        p = pad([NOTE[n] for n in names], dur, **kw)
        s = int(sec * SR)
        n = min(len(p), N - s)
        mu[s:s + n] += p[:n] * gain
    # --- 0:10 the dark street: one low open fifth, barely there
    padat(10.5, ["D2", "A2"], 17.5, 0.55, attack=5.0, release=5.0, bright=500)
    # --- 0:17 the stranger stalls: two hesitant notes that do not resolve
    note(18.4, "D4", 5, 0.38, -0.15)
    note(20.9, "A3", 6, 0.34, 0.1)
    note(24.1, "E4", 5, 0.30, -0.1)
    # --- 0:27 the lamp: the 'light' motif appears as the beam finds the tread (F A C, rising)
    padat(26.0, ["F2", "C3", "A3"], 21.0, 0.75, attack=5.0, release=5.0, bright=800)
    note(30.3, "F4", 6, 0.42, -0.2)
    note(31.6, "A4", 6, 0.46, 0.0)
    note(32.9, "C5", 8, 0.50, 0.2)
    #     the long hold while the stranger decides: nothing new, just the pad breathing
    note(37.6, "C5", 5, 0.40, 0.2)          # the foot lifts...
    note(38.6, "A4", 5, 0.42, 0.0)
    note(39.6, "F4", 5, 0.44, -0.2)
    note(40.6, "G4", 7, 0.48, 0.0)          # ...and lands: the phrase resolves upward
    note(41.9, "C4", 6, 0.36, -0.1)
    note(43.4, "A4", 5, 0.38, 0.1)
    # --- 0:46 match cut: the same motif, an octave lower and warmer, now the stranger's
    padat(45.2, ["Bb1", "F2", "D3", "A3"], 11.5, 0.8, attack=3.0, release=4.5, bright=900)
    note(46.1, "F3", 7, 0.50, -0.15)
    note(47.4, "A3", 7, 0.50, 0.0)
    note(48.7, "C4", 8, 0.52, 0.15)
    note(50.2, "D4", 7, 0.44, 0.0)
    padat(54.5, ["F2", "C3", "A3", "E4"], 13.5, 0.85, attack=3.5, release=5.0, bright=1000)
    for k, (nm, v) in enumerate((("F3", .42), ("C4", .40), ("A4", .44), ("C4", .38), ("G4", .42), ("C4", .36), ("A4", .44), ("C5", .46),
                                 ("A4", .40), ("F4", .40), ("C4", .36), ("F4", .40))):
        note(52.0 + k * 0.92, nm, 4.0, v, -0.25 + 0.05 * k)
    # --- 1:06 inside: the choice. A suspended, unanswered fifth
    padat(66.5, ["C3", "G3", "D4"], 13.5, 0.6, attack=4.0, release=4.0, bright=700)
    note(69.2, "G4", 6, 0.32, 0.1)
    note(72.6, "D4", 6, 0.30, -0.1)
    # --- 1:18 bags down: the motif starts again, in the neighbour's hands
    note(79.0, "F4", 6, 0.44, -0.2)
    note(80.3, "A4", 6, 0.46, 0.0)
    note(81.6, "C5", 7, 0.50, 0.2)
    padat(78.5, ["F2", "C3", "A3"], 20.3, 0.9, attack=4.0, release=1.6, bright=950)
    padat(84.0, ["F3", "C4", "A4"], 14.8, 0.45, attack=4.0, release=1.6, bright=1200)
    # --- 1:24 the reverse shot: fullest statement, motif in thirds
    for sec, a, b, v in ((85.0, "F4", "A4", .5), (86.3, "A4", "C5", .52), (87.6, "C5", "E5", .55), (89.4, "D5", "F5", .5),
                         (91.0, "C5", "A4", .46), (92.6, "A4", "F4", .44), (94.2, "G4", "Bb4", .46), (96.0, "A4", "C5", .44)):
        note(sec, a, 6, v, -0.15)
        note(sec + 0.04, b, 6, v * 0.85, 0.15)
    for k, nm in enumerate(("F2", "C3", "F3", "C3", "Bb2", "F3", "C3", "F3")):
        note(85.0 + k * 1.6, nm, 5, 0.34, 0.0)
    # (music falls away at 1:38.8 - 1:42 for the door: handled by the gate below)
    # --- 1:42 after the latch: one soft chord, then the last statement over the puddle
    note(102.3, "F3", 9, 0.36, -0.1)
    note(102.35, "C4", 9, 0.34, 0.1)
    note(102.4, "G4", 9, 0.36, 0.0)
    padat(104.5, ["F2", "C3", "G3", "A3"], 15.3, 0.75, attack=4.0, release=6.0, bright=850)
    note(107.2, "F4", 7, 0.42, -0.2)
    note(108.8, "A4", 7, 0.44, 0.0)
    note(110.4, "C5", 9, 0.48, 0.2)
    note(113.4, "F5", 7, 0.36, 0.0)
    note(114.2, "F3", 6, 0.34, 0.0)
    ir = reverb_ir(3.4, 3800, seed=7, predelay=0.03)
    wet = np.stack([signal.fftconvolve(dry[:, c], ir[:, c])[:N] for c in range(2)], 1)
    mu = mu * 0.34 + dry * 0.85 + wet * 0.55
    mu = np.stack([signal.fftconvolve(mu[:, c], reverb_ir(1.8, 2500, seed=9)[:, c])[:N] * 0.25 + mu[:, c] for c in range(2)], 1)
    # the beat of silence for the door (reverb tail included, so it falls away rather than cuts)
    gate = env_from_keys([(0, 1), (fps_(97.6), 1), (fps_(98.9), 0.0), (fps_(101.9), 0.0), (fps_(102.2), 1), (2880, 1)])
    return mu * gate[:, None]


def fps_(sec):
    return sec * FPS


# ======================================================================= MIX
def main():
    amb = make_ambience()
    fo, events = make_foley()
    mu = make_music()
    master_fade = env_from_keys([(0, 0), (10, 1), (2826, 1), (2878, 0), (2880, 0)]) ** 1.5
    stems = {"ambience": amb * 1.5, "foley": fo * 1.5, "music": mu * 0.55}
    for k in stems:
        stems[k] = stems[k] * master_fade[:, None]
    mix = sum(stems.values())
    # look-ahead peak limiter computed on the mix and applied identically to every stem,
    # so the three stems still sum exactly to the mix at unity in the sequencer
    from scipy.ndimage import maximum_filter1d, minimum_filter1d, uniform_filter1d
    target = 10 ** (-1.6 / 20)
    env = maximum_filter1d(np.abs(mix).max(1), size=int(SR * 0.012))
    g = np.minimum(1.0, target / np.maximum(env, 1e-9))
    g = uniform_filter1d(minimum_filter1d(g, size=int(SR * 0.05)), size=int(SR * 0.04))
    scale = float(g.min())
    for k, x in stems.items():
        x = x * g[:, None]
        stems[k] = x
        # 16-bit FLAC with TPDF dither keeps the packed project small (the rain bed is noise and barely compresses)
        d = (rng.random(x.shape) - rng.random(x.shape)) / 32768.0
        sf.write(os.path.join(out_dir, k + ".flac"), x + d, SR, subtype='PCM_16')
    mix = sum(stems.values())
    sf.write(os.path.join(out_dir, "mix.wav"), mix, SR, subtype='PCM_24')
    rms = lambda x: 20 * math.log10(np.sqrt((x ** 2).mean()) + 1e-12)
    info = {"sample_rate": SR, "samples": int(N), "seconds": N / SR, "limiter_max_reduction": scale, "limited_seconds": float((g < 0.999).sum() / SR),
            "mix_peak_dbfs": 20 * math.log10(np.abs(mix).max()), "mix_rms_dbfs": rms(mix),
            "stem_peak_dbfs": {k: 20 * math.log10(np.abs(v).max()) for k, v in stems.items()},
            "stem_rms_dbfs": {k: rms(v) for k, v in stems.items()}, "events": events}
    json.dump(info, open(os.path.join(out_dir, "events.json"), "w"), indent=1)
    print({k: v for k, v in info.items() if k != "events"})


if __name__ == "__main__":
    main()
