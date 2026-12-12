"""Choreography for the whole film. Frame index i is 0-based (frame = i + 1); everything is sampled on twos."""
import bpy, math, bisect
from mathutils import Vector, Matrix
from .common import *
from . import sets, bike as bk
from .puppet import Rx, Ry, Rz, hand_frame_overhand, hand_frame_stick, GRIP_OFF
from .materials import M

FZ = sets.FLOOR_Z
OFF = Vector((0, 30, -40))          # offstage parking
D2R = math.radians

# shot table: (name, first frame index, camera name)
SHOTS = [
    ("S1_puddle_blackout", 0, "C01_puddle"),
    ("S2a_street_reveal", 240, "C02_wide_reveal"),
    ("S2b_stranger_stalled", 420, "C03_stranger_from_steps"),
    ("S2c_rider_notices", 540, "C04_rider_medium"),
    ("S3a_lamp_angles_down", 648, "C05_lamp_and_steps"),
    ("S3b_the_next_tread", 792, "C06_tread_low"),
    ("S3c_climbing_in_the_beam", 984, "C07_over_rider"),
    ("S3d_glove_on_lamp", 1056, "C08_glove_close"),
    ("S4a_hand_on_door_matchcut", 1104, "C09_hand_close"),
    ("S4b_door_held_for_neighbour", 1200, "C10_up_the_steps"),
    ("S4c_inside_door_closes", 1464, "C11_lobby_to_door"),
    ("S5a_neighbour_hears", 1584, "C12_lobby_stairs"),
    ("S5b_rider_wrestles_bike", 1716, "C13_steps_side"),
    ("S5c_neighbour_goes_back", 1860, "C14_lobby_side"),
    ("S6a_reverse_wheel_enters", 2016, "C15_lobby_floor_low"),
    ("S6b_door_closes_warm", 2196, "C16_lobby_wide"),
    ("S7_puddle_one_doorway", 2544, "C17_puddle_doorway"),
]
SHOT_END = [s[1] for s in SHOTS[1:]] + [NFRAMES]


def K2(t, keys):
    """Like K but each key may carry a segment mode for the span that ENDS at it: 'in', 'out', 'lin'."""
    if t <= keys[0][0]:
        return keys[0][1]
    for a, b in zip(keys, keys[1:]):
        if a[0] <= t <= b[0]:
            s = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 1.0
            mode = b[2] if len(b) > 2 else 'smooth'
            s = {'in': s * s, 'out': 1 - (1 - s) ** 2, 'lin': s}.get(mode, smooth(s))
            if isinstance(a[1], (tuple, list, Vector)):
                return tuple(lerp(x, y, s) for x, y in zip(a[1], b[1]))
            return lerp(a[1], b[1], s)
    return keys[-1][1]


K = K2          # every curve in this module may use per-segment easing modes


def ground_z(x, y):
    if y >= sets.FACADE_Y:
        return FZ
    if abs(x) <= 1.5 and y >= sets.STEP_Y0 - 0.02:
        return sets.step_height(y)
    if y >= 0.08 or y <= -7.08:
        return 0.12
    return 0.0


def yaw_of(dx, dy):
    return math.atan2(-dx, dy)


def wrapdiff(a, b):
    """Shortest signed angle from b to a."""
    return (a - b + math.pi) % (2 * math.pi) - math.pi


# ================================================================== practicals
def power(i):
    if i < 144:
        return 1.0
    seq = {144: 0.35, 146: 1.0, 148: 0.12, 150: 0.65, 152: 0.06, 154: 0.25}
    return seq.get(i - i % 2, 0.0)


def emergency(i):
    if i < 262:
        return 0.0
    seq = {262: 0.5, 264: 0.08, 266: 0.75, 268: 0.2, 270: 0.9, 272: 0.6}
    return seq.get(i - i % 2, 1.0)


def lightning(i):
    return {244: 1.0, 246: 0.2, 248: 0.7, 250: 0.12, 252: 0.04}.get(i - i % 2, 0.0)


# ======================================================================== door
def door_angle(i):
    if i < 1104:
        return 0.0
    if i < 1200:
        return K2(i, [(1125, 0), (1160, 22, 'out'), (1175, 9, 'in'), (1190, 12), (1200, 17)])
    if i < 1464:
        return K2(i, [(1200, 96), (1262, 96), (1272, 84, 'in'), (1300, 97), (1375, 96), (1384, 90, 'in'), (1402, 96), (1464, 96)])
    if i < 1584:
        return K2(i, [(1464, 96), (1525, 96), (1548, 86), (1572, 0, 'in'), (1574, 2.0), (1576, 0)])
    if i < 1975:
        return 0.0
    if i < 2016:
        return K2(i, [(1975, 0), (1995, 14, 'out'), (2003, 10, 'in'), (2016, 40)])
    if i < 2292:
        return K2(i, [(2016, 40), (2052, 100, 'out'), (2292, 100)])
    return K2(i, [(2292, 100), (2330, 97), (2376, 20, 'lin'), (2392, 0, 'lin')])


def door_pt(i, xb, side, z=1.05, off=0.085):
    """World point on the door: side -1 = outside (pull bar), +1 = inside (push bar)."""
    th = D2R(door_angle(i))
    R = Rz(-th)
    return Vector(sets.HINGE) + R @ Vector((xb, side * off, z))


def door_axes(i):
    R = Rz(-D2R(door_angle(i)))
    return R @ Vector((1, 0, 0)), R @ Vector((0, 1, 0))     # along the leaf, inward normal


# ================================================================== walk engine
class Walk:
    def __init__(self, pup, L0, R0, yaw0, t0=0):
        self.p = pup
        self.ev = {'L': [(t0 - 1, t0, Vector(L0), yaw0, 0.0)], 'R': [(t0 - 1, t0, Vector(R0), yaw0, 0.0)]}

    def step(self, foot, t0, t1, pos, yaw=None, lift=0.07):
        prev = self.ev[foot][-1]
        yaw = prev[3] if yaw is None else prev[3] + wrapdiff(yaw, prev[3])
        self.ev[foot].append((t0, t1, Vector(pos), yaw, lift))

    def foot(self, sd, t):
        ev = self.ev[sd]
        cur = ev[0]
        for k in range(1, len(ev)):
            e = ev[k]
            if t >= e[1]:
                cur = e
            elif t > e[0]:
                s = (t - e[0]) / (e[1] - e[0])
                a = cur
                up = e[2].z - a[2].z
                sxy = smooth(max(0.0, (s - 0.12) / 0.88)) if up > 0.03 else smooth(s)
                sz = smooth(min(1.0, s * 1.5)) if up > 0.03 else smooth(s)
                p = Vector((lerp(a[2].x, e[2].x, sxy), lerp(a[2].y, e[2].y, sxy),
                            lerp(a[2].z, e[2].z, sz) + e[4] * math.sin(math.pi * s)))
                base = Vector((p.x, p.y, lerp(a[2].z, e[2].z, smooth(s))))
                return p, lerp(a[3], e[3], smooth(s)), 0.35 * math.sin(math.pi * s), s, base
            else:
                break
        return cur[2].copy(), cur[3], 0.0, 0.0, cur[2].copy()

    def eval(self, t, lean=0.05, hip=0.945, sway=0.25):
        pL, yL, tL, sL, bL = self.foot('L', t)
        pR, yR, tR, sR, bR = self.foot('R', t)
        mid = (bL + bR) / 2
        # weight shifts over the planted foot while the other swings
        if sL > 0:
            mid = mid.lerp(Vector((bR.x, bR.y, mid.z)), sway * math.sin(math.pi * sL))
        if sR > 0:
            mid = mid.lerp(Vector((bL.x, bL.y, mid.z)), sway * math.sin(math.pi * sR))
        zlo, zhi = min(bL.z, bR.z), max(bL.z, bR.z)
        bob = 0.012 * (math.sin(math.pi * sL) + math.sin(math.pi * sR))
        yaw = yL + wrapdiff(yR, yL) / 2
        fwd = Vector((-math.sin(yaw), math.cos(yaw), 0))
        root = Vector((mid.x, mid.y, 0.62 * zlo + 0.38 * zhi + self.p.stand * hip + bob)) + fwd * 0.02
        # arms counter-swing with the legs
        fl = (pL - mid).dot(fwd)
        fr = (pR - mid).dot(fwd)
        return {"root": root, "yaw": yaw, "lean": lean, "footL": pL, "footR": pR, "fyawL": yL, "fyawR": yR,
                "fpitchL": tL, "fpitchR": tR,
                "armL": {"fk": (-1.6 * fl, 0.08, 0.25 + 0.5 * abs(fl), 0.0)},
                "armR": {"fk": (-1.6 * fr, 0.08, 0.25 + 0.5 * abs(fr), 0.0)}}

    def auto(self, t0, dt, pts, first='L', width=0.09, swing=0.8, lift=0.07, zfun=ground_z, final_yaw=None):
        """Alternate steps through centre-line points; returns the time the last step lands."""
        foot = first
        prev = (self.ev['L'][-1][2] + self.ev['R'][-1][2]) / 2
        t = t0
        for k, p in enumerate(pts):
            x, y = p[0], p[1]
            dx, dy = x - prev.x, y - prev.y
            yaw = yaw_of(dx, dy) if (abs(dx) + abs(dy)) > 1e-3 else self.ev[foot][-1][3]
            if len(p) > 3 and p[3] is not None:
                yaw = p[3]
            side = -1 if foot == 'L' else 1
            rt = Vector((math.cos(yaw), math.sin(yaw), 0))
            fx, fy = x + rt.x * side * width, y + rt.y * side * width
            z = p[2] if len(p) > 2 and p[2] is not None else zfun(fx, fy)
            up = z - self.ev[foot][-1][2].z
            self.step(foot, t, t + dt * swing, (fx, fy, z), yaw, lift + (0.05 if up > 0.03 else 0))
            prev = Vector((x, y, 0))
            foot = 'R' if foot == 'L' else 'L'
            t += dt
        return t


def stance(pup, x, y, yaw, width=0.09, z=None, stagger=0.0):
    rt = Vector((math.cos(yaw), math.sin(yaw), 0))
    fw = Vector((-math.sin(yaw), math.cos(yaw), 0))
    L = Vector((x, y, 0)) - rt * width + fw * stagger
    R = Vector((x, y, 0)) + rt * width - fw * stagger
    L.z = ground_z(L.x, L.y) if z is None else z
    R.z = ground_z(R.x, R.y) if z is None else z
    return L, R


# ================================================================ bike + rider
class BikeTrack:
    """Bike motion. Phase A: riding in and stopping. Phase C: pushed up the steps and into the lobby."""

    def __init__(self):
        # --- phase C path of the front contact (tractrix gives the rear)
        ctrl = [(-9.0, -2.2), (-5.0, -2.2), (-2.2, -2.1), (-0.6, -1.6), (0.1, -0.8), (0.22, 0.0), (0.22, 1.5), (0.22, 3.0),
                (0.22, 4.3), (0.22, 4.9), (0.36, 5.4), (0.8, 5.85), (1.5, 6.08), (2.1, 6.28), (2.42, 6.6), (2.5, 6.98)]
        pts = []
        for k in range(len(ctrl) - 1):
            p0 = Vector(ctrl[max(k - 1, 0)])
            p1, p2 = Vector(ctrl[k]), Vector(ctrl[k + 1])
            p3 = Vector(ctrl[min(k + 2, len(ctrl) - 1)])
            for j in range(40):
                u = j / 40
                pts.append(0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u * u + (-p0 + 3 * p1 - 3 * p2 + p3) * u ** 3))
        pts.append(Vector(ctrl[-1]))
        self.fs, self.fp, self.rp, self.rs = [0.0], [pts[0]], [pts[0] - Vector((bk.WB, 0))], [0.0]
        for p in pts[1:]:
            d = (p - self.fp[-1]).length
            if d < 1e-6:
                continue
            self.fs.append(self.fs[-1] + d)
            self.fp.append(p)
            r = p - (p - self.rp[-1]).normalized() * bk.WB
            self.rs.append(self.rs[-1] + (r - self.rp[-1]).length)
            self.rp.append(r)
        self.s_kerb = self._s_at_y(0.0)

    def _s_at_y(self, y, after=0.0):
        for s, p in zip(self.fs, self.fp):
            if s >= after and p.y >= y and abs(p.x - 0.22) < 0.2:
                return s
        return self.fs[-1]

    def _env(self, p, dirv):
        best = -1e9
        for k in range(-6, 7):
            d = bk.R_WHEEL * k / 6.0
            q = p + dirv * d
            best = max(best, ground_z(q.x, q.y) + math.sqrt(max(bk.R_WHEEL ** 2 - d * d, 0)) - bk.R_WHEEL)
        return best

    def progress(self, i):
        sk = self.s_kerb
        sy = lambda y: self._s_at_y(y, sk - 0.01)
        heaves = [(1716, sk)]
        y, t = 0.0, 1716
        for k in range(7):                       # wrestling up the steps: heave, pause, one slip back
            y += 0.33 if k != 3 else 0.22
            heaves.append((t + 14, sy(y), 'out'))
            if k == 3:
                heaves.append((t + 19, sy(y - 0.10), 'in'))
            t += 20.5
            heaves.append((int(t), heaves[-1][1]))
        keys = [(1640, 0.0), (1700, sk, 'out')] + heaves + [(2016, sy(2.78)), (2075, sy(3.78)), (2112, sy(4.9)),
                                                           (2218, self.fs[-1], 'out')]
        return K2(i, keys)

    def state(self, i):
        if i < 1300:
            # ---------------- phase A
            v, T = 1.8, 3.5
            if i >= 256:
                s = 0.0
            elif i >= 172:
                s = v * T / 2 * (1 - (i - 172) / 84.0) ** 2
            else:
                s = v * T / 2 + v * (172 - i) / 24.0
            def path(sv):
                return Vector((-3.55 - sv, -1.4 - 0.65 * smooth((sv - 0.2) / 3.6), 0.0))
            p = path(s)
            t2 = path(s + 0.05) - path(s - 0.05) if s > 0.06 else Vector((-1, 0, 0))
            yaw = yaw_of(-t2.x, -t2.y) + D2R(12) * smooth(1 - s / 1.5)
            dist = 20.0 - s
            roll = -0.10 * smooth((i - 246) / 14.0)
            Mr = bk.root_matrix(p, yaw, 0.0, roll)
            # lamp aim
            T1 = Vector((-0.72, 1.16, 0.30))
            tr = [T1 + Vector((0, 0.3 * k, 0.16 * k)) for k in range(6)]
            if i < 700:
                steer, tilt = 0.0, -0.035
                if i > 246:
                    steer = 0.06 * math.sin((i - 246) / 30.0) * smooth((i - 246) / 20.0)
            else:
                tgt = Vector(K2(i, [(700, (4.0, -0.4, 0.2)), (745, (-0.3, 1.0, 0.9)), (780, tuple(tr[0])), (935, tuple(tr[0])),
                                    (962, tuple(tr[1])), (1004, tuple(tr[1])), (1018, tuple(tr[2])), (1034, tuple(tr[2])),
                                    (1046, tuple(tr[3])), (1062, tuple(tr[3])), (1078, tuple(tr[4])), (1090, tuple(tr[4])),
                                    (1104, (-0.6, 2.9, 1.25)), (1258, (-0.6, 2.9, 1.25)), (1280, (-2.5, 0.6, 0.3), 'in'),
                                    (1300, (-12.0, -1.6, 0.0), 'in')]))
                steer, tilt = bk.aim_lamp(Mr, tgt)
            return dict(M=Mr, steer=steer, tilt=tilt, wf=-dist / bk.R_WHEEL, wr=-dist / bk.R_WHEEL, on=1.0, yaw=yaw, pos=p)
        if i < 1640:
            return dict(M=bk.root_matrix(OFF, 0), steer=0.0, tilt=0.0, wf=0.0, wr=0.0, on=0.0, yaw=0.0, pos=OFF)
        # -------------------- phase C
        s = self.progress(i)
        k = min(bisect.bisect_left(self.fs, s), len(self.fs) - 1)
        f, r = self.fp[k], self.rp[k]
        hd = (f - r).normalized()
        d3 = Vector((hd.x, hd.y, 0))
        hf, hr = self._env(Vector((f.x, f.y, 0)), d3), self._env(Vector((r.x, r.y, 0)), d3)
        pitch = math.asin(max(-0.6, min(0.6, (hf - hr) / bk.WB)))
        yaw = yaw_of(hd.x, hd.y)
        k2 = min(k + 6, len(self.fp) - 1)
        tan = (self.fp[k2] - self.fp[max(k - 6, 0)])
        steer = 0.0
        if tan.length > 1e-4:
            steer = max(-0.6, min(0.6, (yaw_of(tan.x, tan.y) - yaw + math.pi) % (2 * math.pi) - math.pi)) * 1.4
        roll = 0.11 * smooth((i - 2222) / 30.0) - 0.05 * (1 - smooth((i - 2200) / 30.0))
        Mr = bk.root_matrix(Vector((r.x, r.y, hr)), yaw, pitch, roll)
        return dict(M=Mr, steer=steer, tilt=-0.06, wf=-s / bk.R_WHEEL, wr=-self.rs[k] / bk.R_WHEEL, on=1.0, yaw=yaw,
                    pos=Vector((r.x, r.y, hr)), pitch=pitch)


def rider_pose_fn(R, track):
    """Returns pose(i) for the rider."""
    # walking beside the bike (phase C): footsteps generated from the path
    def centre(i):
        st = track.state(i)
        rt = Vector((math.cos(st["yaw"]), math.sin(st["yaw"]), 0))
        fw = Vector((-math.sin(st["yaw"]), math.cos(st["yaw"]), 0))
        c = st["pos"] + fw * 0.52 + rt * 0.43
        return Vector((c.x, c.y, 0)), st["yaw"]
    c0, y0 = centre(1640)
    L0, R0 = stance(R, c0.x, c0.y, y0)
    wk = Walk(R, L0, R0, y0, 1640)
    acc, last, foot = 0.0, c0, 'L'
    for i in range(1642, 2262, 2):
        c, yw = centre(i)
        acc += (c - last).length
        last = c
        if acc >= 0.30:
            cl, ywl = centre(min(i + 8, 2262))
            side = -1 if foot == 'L' else 1
            rt = Vector((math.cos(ywl), math.sin(ywl), 0))
            fw = Vector((-math.sin(ywl), math.cos(ywl), 0))
            tgt = cl + rt * side * 0.10 + fw * 0.10
            z = ground_z(tgt.x, tgt.y)
            up = z - wk.ev[foot][-1][2].z
            wk.step(foot, i - 4, i + 8, (tgt.x, tgt.y, z), ywl, 0.07 + (0.05 if up > 0.03 else 0))
            foot = 'R' if foot == 'L' else 'L'
            acc = 0.0
    # square the feet up after parking
    cl, ywl = centre(2262)
    Lf, Rf = stance(R, cl.x, cl.y, ywl)
    wk.step('L', 2264, 2276, Lf, ywl)
    wk.step('R', 2278, 2290, Rf, ywl)

    def pose(i):
        st = track.state(i)
        Mr = st["M"]
        R3 = Mr.to_3x3()
        if i < 1300:
            stopped = smooth((i - 244) / 16.0)
            root = Mr @ Vector((-0.05 * stopped, 0.215, 1.015 - 0.03 * stopped))
            # head acting
            hyaw = K(i, [(240, 0.0), (286, 0.55), (318, 0.5), (352, -0.45), (384, -0.35), (410, 0.25), (548, 0.25),
                         (584, 1.05), (640, 1.05), (700, 0.75), (1104, 0.7)])
            hp = K(i, [(0, -0.25), (240, -0.25), (270, -0.32), (560, -0.3), (590, -0.2), (1104, -0.18)])
            tw = K(i, [(548, 0.0), (590, 0.32), (660, 0.30), (700, 0.42)])
            reach = smooth((i - 660) / 36.0)          # leaning in over the bars to get a hand on the lamp
            P = {"root": root, "yaw": st["yaw"], "lean": 0.18 + 0.09 * reach, "roll": 0.0, "spine": (0.30 + 0.07 * reach, tw, 0.0),
                 "head": (hp - 0.12 * reach, hyaw, 0.0)}
            P["footR"] = Mr @ (bk.PEDAL_R + Vector((0.0, -0.05, 0.012)))
            pedL = Mr @ (bk.PEDAL_L + Vector((0.0, -0.05, 0.012)))
            down = Mr @ Vector((-0.34, 0.40, 0))
            down.z = 0.0
            if i < 244:
                P["footL"] = pedL
            else:
                s = smooth((i - 244) / 14.0)
                P["footL"] = pedL.lerp(down, s) + Vector((0, 0, 0.05 * math.sin(math.pi * s)))
            P["fyawL"] = P["fyawR"] = st["yaw"]
            fwd = R3 @ Vector((0, 1, 0))
            barax = R3 @ (Rx(bk.STEER_TILT) @ Rz(st["steer"]) @ Vector((1, 0, 0)))
            gL = Mr @ bk.on_steer(bk.GRIP_L, st["steer"])
            gR = Mr @ bk.on_steer(bk.GRIP_R, st["steer"])
            Rgrip = hand_frame_overhand(barax, fwd)
            P["armL"] = {"grip": (gL, Rgrip)}
            P["gripL"] = 1.0
            # right hand: grip -> lamp (S3a), stays on the lamp while he lights the steps
            Ml = Mr @ bk.lamp_frame(st["steer"], st["tilt"])
            beam = (Ml.to_3x3() @ Vector((0, 1, 0))).normalized()
            left = (Ml.to_3x3() @ Vector((-1, 0, 0))).normalized()
            gLamp = Ml @ Vector((0.004, 0.02, 0.052))      # palm resting on top of the lamp body
            Rlamp = hand_frame_overhand(beam, left + Vector((0, 0, -0.25)))
            if i < 660:
                P["armR"] = {"grip": (gR, Rgrip)}
                P["gripR"] = 1.0
            elif i < 692:
                s = smooth((i - 660) / 32.0)
                g = gR.lerp(gLamp, s) + Vector((0, 0, 0.07 * math.sin(math.pi * s)))
                P["armR"] = {"grip": (g, Rgrip if s < 0.5 else Rlamp)}
                P["gripR"] = lerp(0.9, 0.15, min(1.0, s * 2)) if s < 0.75 else lerp(0.15, 0.50, (s - 0.75) * 4)
            else:
                P["armR"] = {"grip": (gLamp, Rlamp)}
                P["gripR"] = 0.50 + 0.12 * K(i, [(1056, 0), (1066, 1), (1090, 0.4), (1104, 1)])
            return P
        if i < 1640:
            L, Rr_ = stance(R, OFF.x, OFF.y, 0, z=OFF.z)
            return {"root": OFF + Vector((0, 0, R.stand)), "footL": L, "footR": Rr_}
        # ---------------- phase C: on foot, bike at his left hand
        tired = K(i, [(1700, 0.30), (2110, 0.34), (2230, 0.22), (2300, 0.22), (2420, 0.34), (2470, 0.2)])
        P = wk.eval(i, lean=0.10 + 0.5 * st.get("pitch", 0.0), hip=0.93)
        P["spine"] = (tired, 0.0, 0.0)
        hp = K(i, [(1700, 0.25), (2100, 0.30), (2160, 0.05), (2260, 0.1), (2330, 0.38), (2420, 0.5), (2452, 0.05),
                   (2462, 0.3), (2474, 0.02)])
        hy = K(i, [(2260, 0.0), (2300, 0.0), (2440, 0.0), (2456, -1.0)])
        P["head"] = (hp, hy, 0.0)
        R3 = Mr.to_3x3()
        fwd = R3 @ Vector((0, 1, 0))
        left = R3 @ Vector((-1, 0, 0))
        barax = R3 @ (Rx(bk.STEER_TILT) @ Rz(st["steer"]) @ Vector((1, 0, 0)))
        gR = Mr @ bk.on_steer(bk.GRIP_R, st["steer"])
        gS = Mr @ (bk.SADDLE + Vector((0.0, -0.02, 0.03)))
        hold = 1 - smooth((i - 2262) / 24.0)
        if hold > 0.02:
            P["armR"] = {"grip": (gR, hand_frame_overhand(barax, fwd))}
            P["armL"] = {"grip": (gS, hand_frame_overhand(fwd, left))}
            P["gripL"], P["gripR"] = 0.8 * hold, 1.0 * hold
        else:
            sl = K(i, [(2286, 0.0), (2420, 0.0), (2440, 0.05)])
            P["armL"] = {"fk": (0.04, 0.07, 0.12, 0.0)}
            P["armR"] = {"fk": (0.04, 0.07, 0.12 + sl, 0.0)}
        if i > 2262:
            P["root"] = P["root"] + Vector((0, 0, -0.02 * smooth((i - 2400) / 30.0)))
        return P
    pose.walks = [wk]
    return pose


# ==================================================================== stranger
def stranger_pose_fn(S):
    yawN = 0.0
    # (a) slow walk east along the pavement, arriving at the foot of the steps as the lights die
    L0, R0 = stance(S, -5.45, 0.66, D2R(-90))
    w1 = Walk(S, L0, R0, D2R(-90), 0)
    pts = [(-5.45 + 0.34 * k, 0.66) for k in range(1, 14)] + [(-0.86, 0.64), (-0.74, 0.62, None, yawN), (-0.72, 0.64, None, yawN)]
    w1.auto(4, 15, pts, 'R', width=0.085, lift=0.045)
    # (e)(f) climb in the beam
    w2 = Walk(S, w1.ev['L'][-1][2], w1.ev['R'][-1][2], yawN, 792)
    tread = lambda k, x: (x, sets.STEP_Y0 + sets.STEP_RUN * (k - 0.5) + 0.02, 0.12 + sets.STEP_RISE * k)
    w2.step('L', 880, 906, tread(1, -0.82), yawN, 0.10)
    w2.step('R', 936, 962, tread(1, -0.62), yawN, 0.10)
    w2.step('L', 988, 1008, tread(2, -0.82), yawN, 0.10)
    w2.step('R', 1012, 1032, tread(3, -0.62), yawN, 0.10)
    w2.step('L', 1036, 1056, tread(4, -0.82), yawN, 0.10)
    w2.step('R', 1060, 1080, tread(5, -0.62), yawN, 0.10)
    w2.step('L', 1084, 1104, (-0.82, 2.74, FZ), yawN, 0.10)
    # (g) at the door, backing off as it opens
    L4, R4 = stance(S, 0.02, 3.34, yawN, 0.11)
    w4 = Walk(S, L4, R4, yawN, 1104)
    w4.step('R', 1176, 1192, (0.16, 2.90, FZ), yawN)
    w4.step('L', 1202, 1220, (-0.10, 2.80, FZ), yawN)
    # (h) holding the door from its outer side, then (i) round the leaf and in
    yawE = D2R(-78)
    L5, R5 = stance(S, -1.26, 3.03, yawE, 0.12, stagger=0.06)
    w5 = Walk(S, L5, R5, yawE, 1200)
    w5.auto(1482, 14, [(-0.85, 2.74), (-0.30, 2.86), (0.02, 3.35, None, 0.0), (0.04, 3.95, None, 0.0), (0.02, 4.6, None, 0.0),
                       (-0.1, 5.2, None, 0.0), (-0.25, 5.8), (-0.45, 6.4)], 'R', lift=0.05)

    def cane(P, tip, dirv, fwd):
        d = Vector(dirv).normalized()
        P["armR"] = {"grip": (Vector(tip) + d * (S.cane_len - 0.045), hand_frame_stick(d, fwd)), "pole": (0.6, -1.0, -0.2)}
        P["gripR"] = 1.0

    def pose(i):
        north = Vector((0, 1, 0))
        if i < 792:
            P = w1.eval(i, lean=0.07, hip=0.93)
            P["spine"] = (0.20, 0.0, 0.0)
            walking = i < 236
            rt = Vector((math.cos(P["yaw"]), math.sin(P["yaw"]), 0))
            fw = Vector((-math.sin(P["yaw"]), math.cos(P["yaw"]), 0))
            if walking:
                # stick lands with the left foot
                ph = (i - 4) % 30
                base = P["root"] + fw * (0.42 - 0.012 * ph) + rt * 0.24
                tip = Vector((base.x, base.y, 0.12 + (0.06 * math.sin(math.pi * (ph - 22) / 8.0) if ph > 22 else 0.0)))
                cane(P, tip, (-fw * 0.16 + rt * 0.03 + Vector((0, 0, 1))), fw)
                P["head"] = (0.22, 0.0, 0.0)
            else:
                tip = Vector(K(i, [(236, (-0.44, 0.84, 0.12)), (440, (-0.44, 0.84, 0.12)), (452, (-0.43, 1.00, 0.33)), (460, (-0.43, 1.07, 0.285)),
                                   (468, (-0.43, 1.07, 0.285)), (474, (-0.43, 1.03, 0.31)), (480, (-0.43, 1.075, 0.285)), (492, (-0.43, 1.075, 0.285)),
                                   (500, (-0.45, 0.98, 0.20), 'in'), (510, (-0.44, 0.84, 0.12)), (792, (-0.44, 0.84, 0.12))]))
                cane(P, tip, (0.04, -0.16, 1.0), north)
                hp = K(i, [(240, 0.25), (300, -0.18), (345, -0.18), (372, 0.3), (430, 0.42), (500, 0.42), (530, 0.2), (700, 0.25), (760, 0.38)])
                P["head"] = (hp, K(i, [(280, 0), (305, 0.15), (345, 0.0)]), 0.0)
                lean = K(i, [(430, 0.07), (458, 0.16), (495, 0.16), (512, 0.03), (540, 0.07)])
                P["lean"] = lean
                P["root"] = P["root"] + Vector((0, 0.08 * (lean - 0.07) / 0.09, 0))
                # tentative left foot: lifts, hovers, goes back down
                lift = K(i, [(470, 0.0), (480, 0.06), (488, 0.05), (498, 0.0)])
                P["footL"] = P["footL"] + Vector((0, lift * 1.6, lift))
                P["armL"] = {"fk": (K(i, [(430, 0.1), (460, 0.45), (500, 0.4), (520, 0.1)]), 0.25, 0.5, 0.0)}
            return P
        if i < 1104:
            P = w2.eval(i, lean=0.10, hip=0.925, sway=0.4)
            P["spine"] = (0.22, 0.0, 0.0)
            tip = Vector(K(i, [(792, (-0.44, 0.84, 0.12)), (820, (-0.44, 0.84, 0.12)), (834, (-0.43, 1.02, 0.36)), (845, (-0.43, 1.13, 0.28)),
                               (964, (-0.43, 1.13, 0.28)), (974, (-0.43, 1.30, 0.52)), (982, (-0.43, 1.43, 0.44)), (1008, (-0.43, 1.43, 0.44)),
                               (1014, (-0.43, 1.74, 0.60)), (1034, (-0.43, 1.74, 0.60)), (1040, (-0.43, 2.04, 0.76)), (1058, (-0.43, 2.04, 0.76)),
                               (1064, (-0.43, 2.34, 0.92)), (1084, (-0.43, 2.34, 0.92)), (1092, (-0.43, 2.70, 1.08))], ))
            cane(P, tip, (0.04, -0.20, 1.0), north)
            # looks at the lit tread, back at the light, then decides
            hp = K(i, [(792, 0.42), (812, 0.48), (850, 0.48), (858, 0.2), (872, 0.2), (880, 0.44), (984, 0.4)])
            hy = K(i, [(850, 0.0), (858, 0.75), (870, 0.75), (880, 0.0)])
            P["head"] = (hp, hy, 0.0)
            # the decision: weight rocks back, then commits forward before the foot lifts
            rock = K(i, [(846, 0.0), (858, -0.05), (872, -0.05), (882, 0.05), (906, 0.0)])
            P["root"] = P["root"] + Vector((0, rock, 0))
            P["armL"] = {"fk": (K(i, [(870, 0.1), (890, 0.5), (930, 0.2)]), 0.3, 0.5, 0.0)}
            return P
        if i < 1200:
            P = w4.eval(i, lean=0.0, hip=0.93, sway=0.3)
            ax, nin = door_axes(i)
            G = door_pt(i, 0.90, -1)
            pull = K2(i, [(1104, 0.0), (1125, 0.02), (1160, 0.13, 'out'), (1172, -0.02, 'in'), (1190, 0.05), (1200, 0.08)])
            P["lean"] = -pull
            P["root"] = P["root"] + Vector((0.0, -0.9 * pull + 0.25 * (G.y - 3.965), -0.02 * abs(pull) * 4))
            P["spine"] = (0.16 - pull * 0.8, 0.0, 0.0)
            P["head"] = (0.2, 0.0, 0.0)
            P["armL"] = {"grip": (G, hand_frame_overhand(ax, nin)), "pole": (-0.6, -1.0, -0.5)}
            P["gripL"] = K(i, [(1104, 0.25), (1122, 1.0)])
            rootxy = P["root"]
            cane(P, (rootxy.x + 0.30, rootxy.y + 0.22, FZ), (0.05, -0.12, 1.0), north)
            return P
        if i < 1584:
            P = w5.eval(i, lean=0.0, hip=0.93)
            ax, nin = door_axes(i)
            th = door_angle(i)
            fw = Vector((-math.sin(P["yaw"]), math.cos(P["yaw"]), 0))
            if i < 1482:
                # braced against the wind: hauled forward when the gust takes the door, leaning back to win it
                gust = (96 - th) / 12.0
                G = door_pt(i, 0.80, -1)
                P["lean"] = -0.16 + 0.22 * gust
                P["root"] = P["root"] + Vector((0.10 * gust - 0.04, 0.03 * gust, -0.015))
                P["spine"] = (0.12 + 0.1 * gust, 0.0, 0.0)
                P["armL"] = {"grip": (G, hand_frame_overhand(ax, nin)), "pole": (-0.5, -1.0, -0.6)}
                P["gripL"] = 1.0
                hy = K(i, [(1200, -0.5), (1330, -0.7), (1400, -0.35), (1428, 0.1), (1464, 0.3)])
                nod = K(i, [(1426, 0.0), (1434, 0.28), (1444, 0.05)])
                P["head"] = (0.12 + nod, hy, 0.0)
                cane(P, (-0.98, 2.74, FZ), (-0.10, 0.10, 1.0), fw)
            else:
                # comes round the edge of the leaf, hand trailing on it, and lets the wind have it
                edge = door_pt(i, 1.27, -1, 1.15, 0.0)
                bar = door_pt(i, 0.80, -1)
                s = smooth((i - 1486) / 16.0)
                if i < 1550:
                    G = bar.lerp(edge, s)
                    P["armL"] = {"ik": G - Vector((0, 0, 0.02)), "pole": (-0.5, -1.0, -0.6)}
                    P["gripL"] = 0.6
                P["spine"] = (0.2, 0.0, 0.0)
                P["head"] = (0.25, 0.0, 0.0)
                r = P["root"]
                rt = Vector((math.cos(P["yaw"]), math.sin(P["yaw"]), 0))
                tip = r + fw * 0.34 + rt * 0.26
                cane(P, (tip.x, tip.y, ground_z(tip.x, tip.y) + 0.05), (-fw * 0.3 + Vector((0, 0, 1))), fw)
            return P
        L, Rr_ = stance(S, OFF.x + 2, OFF.y, 0, z=OFF.z)
        return {"root": OFF + Vector((2, 0, S.stand)), "footL": L, "footR": Rr_}
    pose.walks = [w1, w2, w4, w5]
    return pose


# =================================================================== neighbour
def neighbour_pose_fn(N, bagfloor):
    yawW, yawN, yawS = D2R(90), 0.0, D2R(180)
    # (a) along the pavement, up the steps, through the door
    L0, R0 = stance(N, 3.9, 0.66, yawW)
    w1 = Walk(N, L0, R0, yawW, 1200)
    pts = [(3.9 - 0.5 * k, 0.66) for k in range(1, 8)] + [(0.34, 0.72, None, D2R(40))]
    t = w1.auto(1204, 12, pts, 'L')
    stairs = [(0.3, sets.STEP_Y0 + sets.STEP_RUN * (k - 0.5) + 0.02, 0.12 + sets.STEP_RISE * k, yawN) for k in range(1, 6)]
    t = w1.auto(t, 13, stairs + [(0.28, 2.78, FZ, yawN), (0.24, 3.22, FZ, yawN), (0.2, 3.62, FZ, yawN)], 'R')
    t_land = t
    t = w1.auto(1446, 12, [(0.16, 4.12, FZ, yawN), (0.1, 4.7), (0.05, 5.3), (-0.1, 5.9), (-0.4, 6.5), (-0.8, 7.1), (-1.2, 7.7), (-1.6, 8.3)], 'R')
    # (c) to the foot of the inner stair; one foot already on it
    L2, R2 = stance(N, -0.1, 5.5, D2R(-50))
    w2 = Walk(N, L2, R2, D2R(-50), 1570)
    t = w2.auto(1586, 12, [(0.5, 5.95), (1.05, 6.3), (1.6, 6.62), (2.05, 6.95, None, yawN)], 'L')
    w2.step('L', 1638, 1652, (1.97, 7.56, FZ + 0.17), yawN, 0.12)
    # (e) back off the stair, bags down, to the door
    yawD = yaw_of(-2.0, -2.5)
    w2.step('L', 1862, 1876, (2.02, 6.86, FZ), D2R(100), 0.06)
    w2.step('R', 1878, 1890, (2.06, 7.08, FZ), D2R(120), 0.05)
    t = w2.auto(1920, 12, [(1.55, 6.35), (1.05, 5.75), (0.6, 5.2), (0.28, 4.86, None, yawS), (0.2, 4.8, None, yawS)], 'L')
    # pushes the door open, steps out on to the hinge side and holds it
    yawH = D2R(-140)
    w2.step('R', 2000, 2014, (0.12, 4.42, FZ), yawS)
    w2.step('L', 2020, 2034, (-0.05, 4.02, FZ), D2R(-160))
    w2.step('R', 2036, 2050, (-0.36, 3.56, FZ), yawH)
    w2.step('L', 2052, 2064, (-0.16, 3.66, FZ), yawH)
    # (g) back inside, door released; across to the bags
    w2.auto(2296, 13, [(-0.12, 4.15, None, D2R(-10)), (0.0, 4.75, None, 0.0), (0.2, 5.3, None, D2R(-35)), (0.25, 5.4, None, D2R(-50))], 'R')
    w2.auto(2404, 13, [(0.7, 5.85), (1.15, 6.3), (1.5, 6.7, None, D2R(-20)), (1.62, 6.82, None, D2R(-10))], 'L')

    def carry(P, sway=0.0):
        P["armL"] = {"fk": (0.03 + sway, 0.10, 0.10, 0.0)}
        P["armR"] = {"fk": (0.03 - sway, 0.10, 0.10, 0.0)}
        P["gripL"] = P["gripR"] = 1.0

    def pose(i):
        if i < 1200 or 1552 <= i < 1570:
            L, Rr_ = stance(N, OFF.x + 4, OFF.y, 0, z=OFF.z)
            P = {"root": OFF + Vector((4, 0, N.stand)), "footL": L, "footR": Rr_}
            carry(P)
            return P
        if i < 1552:
            P = w1.eval(i, lean=0.08, hip=0.94)
            sw = 0.5 * P["armL"]["fk"][0]
            carry(P, sw * 0.3)
            nod = K(i, [(1424, 0.0), (1432, 0.3), (1442, 0.0)])
            hy = K(i, [(1400, 0.0), (1420, 1.0), (1444, 1.0), (1456, 0.0)])
            P["head"] = (0.12 + nod, hy, 0.0)
            P["spine"] = (0.10, 0.3 * hy, 0.0)
            return P
        P = w2.eval(i, lean=0.05, hip=0.94)
        P["spine"] = (0.08, 0.0, 0.0)
        ax, nin = door_axes(i)
        if i < 1860:
            carry(P)
            # hears the freewheel; looks back at the door; looks up the stairs; looks back again
            hy = K(i, [(1654, 0.0), (1678, 1.25), (1694, 1.25), (1702, 0.0), (1708, 0.0), (1716, 1.2)])
            hp = K(i, [(1640, 0.1), (1654, -0.05), (1694, 0.0), (1702, -0.3), (1708, -0.3), (1716, 0.0)])
            P["head"] = (hp, hy * 0.72, 0.0)
            P["spine"] = (0.06, hy * 0.38, 0.0)
            return P
        if i < 1920:
            # bags down: knees bend, back bends, hands open, he straightens without them
            c = K(i, [(1884, 0.0), (1900, 1.0), (1906, 1.0), (1918, 0.0)])
            P["root"] = P["root"] + Vector((0, 0, -0.20 * c))
            P["spine"] = (0.08 + 0.55 * c, 0.0, 0.0)
            P["head"] = (0.1 + 0.2 * c, K(i, [(1862, 1.0), (1880, 0.0)]) * 0.9, 0.0)
            carry(P)
            P["gripL"] = P["gripR"] = 1.0 if i < 1902 else K(i, [(1902, 1.0), (1908, 0.15)])
            return P
        if i < 2016:
            P["head"] = (0.08, 0.0, 0.0)
            reach = smooth((i - 1958) / 16.0)
            push = K2(i, [(1975, 0.0), (1995, 0.20, 'out'), (2003, 0.10, 'in'), (2016, 0.26)])
            P["lean"] = 0.05 + push
            P["spine"] = (0.08 + 0.5 * push, 0.0, 0.0)
            if reach > 0:
                for sd, xb in (('L', 1.02), ('R', 0.76)):
                    G = door_pt(i, xb, 1)
                    S0 = P["root"] + Vector((0.2 if sd == 'L' else -0.2, -0.15, 0.1))
                    P["arm" + sd] = {"grip": (S0.lerp(G, reach), hand_frame_overhand(ax, -nin)), "pole": (0.6 if sd == 'R' else -0.6, -1, -0.5)}
                    P["grip" + sd] = 0.4 + 0.5 * reach
            return P
        if i < 2296 + 30:
            # holding the door: right hand on the push bar behind him, body turned to the stairs he came from
            G = door_pt(i, K(i, [(2016, 0.76), (2052, 0.56)]), 1)
            P["armR"] = {"grip": (G, hand_frame_overhand(ax, -nin)), "pole": (0.6, -1.0, -0.3)}
            P["gripR"] = 0.95
            if i < 2030:
                P["armL"] = {"grip": (door_pt(i, 1.02, 1), hand_frame_overhand(ax, -nin)), "pole": (-0.6, -1, -0.5)}
                P["gripL"] = 0.9
            else:
                # a small "after you" with the free hand as the bike reaches the landing
                g = K(i, [(2056, 0.0), (2072, 1.0), (2100, 1.0), (2120, 0.0)])
                P["armL"] = {"fk": (0.1 + 0.5 * g, 0.12 + 0.35 * g, 0.2 + 0.5 * g, 0.0)}
            hy = K(i, [(2040, 0.0), (2062, 0.55), (2090, 0.3), (2120, -0.5), (2200, -1.0), (2290, -1.0)])
            P["head"] = (0.1, hy, 0.0)
            P["lean"] = K(i, [(2016, 0.26), (2052, -0.06)])
            if i >= 2296:
                P["armR"] = {"ik": G.lerp(P["root"] + Vector((0.25, 0.0, -0.1)), smooth((i - 2296) / 30.0))}
                P["gripR"] = 0.3
            return P
        # inside for good: turns to the rider, a nod, then his bags
        hy = K(i, [(2330, 0.0), (2350, -0.5), (2400, -0.5), (2420, 0.0), (2446, -0.9), (2470, -0.9), (2484, 0.0)])
        nod = K(i, [(2452, 0.0), (2460, 0.3), (2470, 0.0)])
        P["head"] = (0.08 + nod, hy, 0.0)
        c = K(i, [(2478, 0.0), (2494, 1.0), (2500, 1.0), (2516, 0.0)])
        P["root"] = P["root"] + Vector((0, 0, -0.20 * c))
        P["spine"] = (0.08 + 0.55 * c, 0.0, 0.0)
        if i >= 2440:
            carry(P)
            P["gripL"] = P["gripR"] = K(i, [(2492, 0.15), (2500, 1.0)])
        return P
    pose.walks = [w1, w2]
    return pose


# ====================================================================== bake
def bake_all(S, B, pups):
    R, St, N = pups["rider"], pups["stranger"], pups["neighbour"]
    track = BikeTrack()
    fr = sample_frames()

    # practical lights -------------------------------------------------------
    for nm in ("win_a", "win_b", "win_c", "win_tv", "win_shop", "lamp_head", "pendant"):
        key_scalar(M[nm].node_tree, 'nodes["POWER"].outputs[0].default_value', power)
    key_scalar(M["emerg_lens"].node_tree, 'nodes["POWER"].outputs[0].default_value', emergency)
    key_scalar(M["glass_wire"].node_tree, 'nodes["POWER"].outputs[0].default_value', emergency)
    for lo in S["street_lights"]:
        key_scalar(lo.data, "energy", lambda i: 2600.0 * power(i))
    key_scalar(S["pendant_light"].data, "energy", lambda i: 420.0 * power(i))
    key_scalar(S["emerg_light"].data, "energy", lambda i: 170.0 * emergency(i))
    key_scalar(S["emerg_light2"].data, "energy", lambda i: 60.0 * emergency(i))
    key_scalar(S["door_spill"].data, "energy", lambda i: 70.0 * emergency(i))
    key_scalar(S["lightning"].data, "energy", lambda i: 2.2 * lightning(i))
    key_scalar(bpy.context.scene.world.node_tree, 'nodes["Background"].inputs[1].default_value', lambda i: 1.0 + 5.0 * lightning(i))
    key_scalar(M["beacon"].node_tree, 'nodes["POWER"].outputs[0].default_value', lambda i: 1.0 if (i % 96) < 8 else 0.02)
    S["moon"].data.energy = 0.6

    # rain: two stacked tiles falling one tile height every 48 frames --------
    for k, ob in enumerate(S["rain"]):
        key_scalar(ob, "location", lambda i, k=k: k * sets.RAIN_H - ((i - i % 2) % sets.RAIN_PERIOD) / sets.RAIN_PERIOD * sets.RAIN_H, index=2)

    # door -------------------------------------------------------------------
    key_scalar(S["door"], "rotation_euler", lambda i: -D2R(door_angle(i)), index=2)

    # bike -------------------------------------------------------------------
    st = [track.state(f - 1) for f in fr]
    for k in range(3):
        set_fcurve(B["root"], "location", k, fr, [s["M"].translation[k] for s in st])
        set_fcurve(B["root"], "rotation_euler", k, fr, [s["M"].to_euler()[k] for s in st])
    set_fcurve(B["steer"], "rotation_euler", 2, fr, [s["steer"] for s in st])
    set_fcurve(B["lamp"], "rotation_euler", 0, fr, [s["tilt"] for s in st])
    set_fcurve(B["wheel_f"], "rotation_euler", 0, fr, [s["wf"] for s in st])
    set_fcurve(B["wheel_r"], "rotation_euler", 0, fr, [s["wr"] for s in st])
    set_fcurve(B["light"].data, "energy", 0, fr, [1150.0 * s["on"] for s in st])
    set_fcurve(B["glow"].data, "energy", 0, fr, [9.0 * s["on"] for s in st])
    for nm in ("bike_lens", "bike_tail"):
        set_fcurve(M[nm].node_tree, 'nodes["POWER"].outputs[0].default_value', 0, fr, [s["on"] for s in st])

    # wheel wake in the hero puddle -------------------------------------------
    def wake_pos(i):
        s = track.state(min(i, 150))
        p = s["M"] @ Vector((0, bk.WB, 0))
        return (p.x, p.y, 0.0)
    key_vec(S["wake"], "location", wake_pos)
    key_scalar(M["asphalt"].node_tree, 'nodes["WAKE_AMP"].outputs[0].default_value',
               lambda i: K(i, [(74, 0.0), (86, 1.0), (150, 1.0), (196, 0.3), (240, 0.0)]))

    # puppets ------------------------------------------------------------------
    R.bake(rider_pose_fn(R, track))
    St.bake(stranger_pose_fn(St))
    npose = neighbour_pose_fn(N, None)
    N.bake(npose)

    # the neighbour's bags: in his fists, on the lobby floor while he holds the door, in his fists again
    N.solve(npose(1902))
    for sd in ('L', 'R'):
        wpos, wrot = N.last["wr" + sd]
        fb = S["floor_bags"][sd]
        g = wpos + wrot @ (GRIP_OFF * N.s)
        fb.location = (g.x, g.y, FZ + 0.52)
        fb.rotation_euler = (0, 0, wrot.to_euler().z)
        down = lambda i: 1902 <= i < 2498
        for ob in [fb] + list(fb.children):
            key_scalar(ob, "hide_render", lambda i: 0.0 if down(i) else 1.0)
            key_scalar(ob, "hide_viewport", lambda i: 0.0 if down(i) else 1.0)
        cb = N.bags[sd]
        for ob in [cb] + list(cb.children):
            key_scalar(ob, "hide_render", lambda i: 1.0 if down(i) else 0.0)
            key_scalar(ob, "hide_viewport", lambda i: 1.0 if down(i) else 0.0)
    return track
