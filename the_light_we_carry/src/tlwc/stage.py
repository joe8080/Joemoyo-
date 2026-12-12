"""Cameras (bound to timeline markers), Cycles settings, the grade (compositor) and the Video Sequencer edit."""
import bpy, math, os
from mathutils import Vector
from .common import *
from . import anim, bike as bk, sets

FZ = sets.FLOOR_Z


def _dir(yaw_deg, pitch_deg, dist=3.0):
    y, p = math.radians(yaw_deg), math.radians(pitch_deg)
    return Vector((math.sin(y) * math.cos(p), math.cos(y) * math.cos(p), math.sin(p))) * dist


def camera_table(track):
    c1 = Vector((-11.25, -2.95, 0.36))
    d1 = _dir(52, -7.0)
    # glove close-up: side-on to the lamp so the lamp body lies across the frame like the door's pull bar
    st = track.state(1080)
    Ml = st["M"] @ bk.lamp_frame(st["steer"], st["tilt"])
    lamp = Ml @ Vector((0, 0.02, 0))
    beam = (Ml.to_3x3() @ Vector((0, 1, 0))).normalized()
    right = Vector((beam.y, -beam.x, 0)).normalized()
    c8 = lamp - right * 0.72 + beam * 0.13 + Vector((0, 0, 0.36))
    T = {
        # name: loc A, target A, loc B, target B, lens, (focus distance, f-stop) or None
        "C01_puddle": (c1, c1 + d1, c1 + d1 * 0.05, c1 + d1 * 1.05, 26, (1.6, 5.6)),
        "C02_wide_reveal": ((7.5, -12.5, 2.12), (-1.5, 0.6, 1.3), (5.7, -10.7, 1.96), (-1.6, 0.6, 1.3), 45, None),
        "C03_stranger_from_steps": ((1.05, 3.10, 2.28), (-0.62, 0.72, 1.02), (1.02, 3.04, 2.26), (-0.62, 0.72, 1.02), 32, (3.2, 4.0)),
        "C04_rider_medium": ((-0.70, 0.22, 1.22), (-3.15, -1.38, 1.02), (-0.78, 0.18, 1.22), (-3.15, -1.38, 1.02), 42, (3.0, 4.0)),
        "C05_lamp_and_steps": ((-3.05, -2.35, 1.12), (-1.55, 0.85, 0.62), (-3.0, -2.30, 1.12), (-1.55, 0.85, 0.62), 32, (2.4, 5.6)),
        "C06_tread_low": ((0.62, 0.42, 0.44), (-0.70, 1.22, 0.44), (0.60, 0.44, 0.46), (-0.70, 1.24, 0.47), 40, (1.55, 5.6)),
        "C07_over_rider": ((-3.95, -3.75, 1.58), (-0.75, 1.9, 1.0), (-3.88, -3.68, 1.58), (-0.75, 1.9, 1.0), 32, None),
        "C08_glove_close": (c8, lamp + Vector((0, 0, 0.045)), c8, lamp + Vector((0, 0, 0.045)), 55, (0.80, 5.6)),
        "C09_hand_close": ((0.98, 2.72, 2.26), (0.20, 3.86, 2.12), (0.98, 2.72, 2.26), (0.20, 3.86, 2.12), 45, (1.2, 5.6)),
        "C10_up_the_steps": ((0.85, -1.95, 0.82), (-0.18, 3.2, 2.02), (0.82, -1.8, 0.84), (-0.18, 3.2, 2.02), 35, None),
        "C11_lobby_to_door": ((1.25, 7.95, 2.38), (-0.12, 4.1, 2.2), (1.25, 7.95, 2.38), (-0.12, 4.1, 2.2), 30, None),
        "C12_lobby_stairs": ((-2.35, 4.95, 2.62), (1.9, 7.3, 2.25), (-2.35, 4.95, 2.62), (1.9, 7.3, 2.25), 30, None),
        "C13_steps_side": ((-3.0, -0.55, 0.72), (0.2, 1.65, 0.80), (-2.9, -0.5, 0.74), (0.2, 1.75, 0.95), 35, None),
        "C14_lobby_side": ((-2.3, 7.7, 2.32), (0.95, 5.55, 1.95), (-2.3, 7.7, 2.32), (0.95, 5.55, 1.95), 28, None),
        "C15_lobby_floor_low": ((-0.95, 7.15, FZ + 0.40), (0.22, 4.15, FZ + 0.52), (-0.95, 7.15, FZ + 0.40), (0.22, 4.15, FZ + 0.52), 28, (2.2, 5.6)),
        "C17_puddle_doorway": ((0.9, -6.3, 0.30), (-0.05, 4.0, 0.05), (0.9, -6.3, 0.30), (-0.05, 4.0, 0.05), 26, None),
        "C16_lobby_wide": ((-2.55, 8.95, 2.48), (1.1, 5.4, 1.95), (-2.5, 8.85, 2.48), (1.1, 5.4, 1.95), 30, None),
    }
    return T


def build_cameras(sc, track):
    c = coll("CAMERAS")
    T = camera_table(track)
    cams = {}
    for name, (la, ta, lb, tb, lens, dof) in T.items():
        cd = bpy.data.cameras.new(name)
        cd.lens = lens
        cd.sensor_width = 36
        cd.clip_start = 0.05
        cd.clip_end = 600
        if dof:
            cd.dof.use_dof = True
            cd.dof.focus_distance = dof[0]
            cd.dof.aperture_fstop = dof[1]
        ob = bpy.data.objects.new(name, cd)
        c.objects.link(ob)
        cams[name] = ob
        spans = [(s[1], e) for s, e in zip(anim.SHOTS, anim.SHOT_END) if s[2] == name]
        a0, a1 = spans[0]

        def fn(i, la=la, ta=ta, lb=lb, tb=tb, a0=a0, a1=a1):
            u = max(0.0, min(1.0, (i - a0) / max(1, (a1 - a0))))
            u = u * u * (3 - 2 * u) if False else u
            loc = Vector(la).lerp(Vector(lb), u)
            tgt = Vector(ta).lerp(Vector(tb), u)
            return loc, look_rot(loc, tgt)
        if name == "C09_hand_close":           # drifts with the door so the hand on the bar stays in frame
            def fn(i, la=la, ta=ta):
                d = anim.door_pt(max(1104, min(i, 1199)), 0.90, -1) - anim.door_pt(1104, 0.90, -1)
                loc, tgt = Vector(la) + d * 0.45, Vector(ta) + d * 0.9
                return loc, look_rot(loc, tgt)
        key_vec(ob, "location", lambda i: fn(i)[0])
        key_vec(ob, "rotation_euler", lambda i: fn(i)[1])
        ob.location, ob.rotation_euler = fn(a0)
    for (name, start, cam), end in zip(anim.SHOTS, anim.SHOT_END):
        m = sc.timeline_markers.new(name, frame=start + 1)
        m.camera = cams[cam]
    sc.camera = cams["C01_puddle"]
    return cams


def setup_render(sc, samples=3):
    sc.render.engine = 'CYCLES'
    c = sc.cycles
    c.device = 'CPU'
    c.samples = samples
    c.use_adaptive_sampling = False
    c.use_denoising = True
    c.denoiser = 'OPENIMAGEDENOISE'
    c.denoising_input_passes = 'RGB_ALBEDO_NORMAL'
    c.denoising_prefilter = 'FAST'
    c.denoising_quality = 'HIGH'
    c.max_bounces = 3
    c.diffuse_bounces = 2
    c.glossy_bounces = 2
    c.transmission_bounces = 2
    c.volume_bounces = 0
    c.transparent_max_bounces = 6
    c.caustics_reflective = False
    c.caustics_refractive = False
    c.sample_clamp_indirect = 3.0
    c.sample_clamp_direct = 0.0
    c.use_light_tree = True
    c.filter_width = 1.5
    c.use_animated_seed = False
    d = c.driver_add("seed").driver          # new noise for each held pair of frames, identical within the pair
    d.type = 'SCRIPTED'
    d.expression = "floor((frame-1)/2)"
    sc.render.use_persistent_data = True
    sc.render.resolution_x, sc.render.resolution_y = 1920, 1080
    sc.render.resolution_percentage = 100
    sc.render.fps = FPS
    sc.frame_start, sc.frame_end = 1, NFRAMES
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGB'
    sc.render.image_settings.color_depth = '8'
    sc.render.image_settings.compression = 20
    sc.render.dither_intensity = 1.0
    sc.render.use_compositing = True
    sc.render.use_sequencer = False
    sc.render.film_transparent = False
    sc.render.filepath = "//renders/film/tlwc_"
    # tone mapping (AgX) is baked into the grade so the sequencer sees display-referred pictures
    sc.view_settings.view_transform = 'Standard'
    sc.view_settings.look = 'None'
    sc.view_settings.exposure = 0.0
    sc.view_settings.gamma = 1.0


def build_grade(sc):
    g = bpy.data.node_groups.new("TLWC_Grade", "CompositorNodeTree")
    sc.compositing_node_group = g
    g.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    N, L = g.nodes, g.links
    rl = N.new("CompositorNodeRLayers")
    rl.scene = sc
    # 1. restrained glow on practicals only (scene-linear, before tone mapping)
    gl = N.new("CompositorNodeGlare")
    gl.label = "Practical glow (restrained)"
    gl.inputs["Type"].default_value = 'Fog Glow'
    gl.inputs["Quality"].default_value = 'Low'
    gl.inputs["Threshold"].default_value = 2.5
    gl.inputs["Smoothness"].default_value = 0.3
    gl.inputs["Strength"].default_value = 0.22
    gl.inputs["Size"].default_value = 0.42
    L.new(rl.outputs["Image"], gl.inputs["Image"])
    ex = N.new("CompositorNodeExposure")
    ex.label = "Exposure"
    ex.name = "TLWC_Exposure"
    ex.inputs["Exposure"].default_value = 0.0
    L.new(gl.outputs["Image"], ex.inputs["Image"])
    # 2. AgX tone mapping
    names = [e.identifier for e in bpy.types.CompositorNodeConvertColorSpace.bl_rna.properties['from_color_space'].enum_items] \
        if False else None
    a = N.new("CompositorNodeConvertColorSpace")
    a.label = "Scene linear -> AgX"
    a.from_color_space = 'Linear Rec.709'
    a.to_color_space = 'AgX Base sRGB'
    b = N.new("CompositorNodeConvertColorSpace")
    b.label = "Display -> working linear"
    b.from_color_space = 'sRGB'
    b.to_color_space = 'Linear Rec.709'
    L.new(ex.outputs["Image"], a.inputs["Image"])
    L.new(a.outputs["Image"], b.inputs["Image"])
    # 3. look: blue-grey shadows, amber highlights, a touch of contrast
    cb = N.new("CompositorNodeColorBalance")
    cb.label = "Look: cool lift / warm gain"
    cb.name = "TLWC_Look"
    cols = [s for s in cb.inputs if s.type == 'RGBA' and s.name in ("Lift", "Gamma", "Gain")]
    for s in cols:
        if s.name == "Lift":
            s.default_value = (0.985, 1.0, 1.035, 1)
        elif s.name == "Gamma":
            s.default_value = (0.99, 1.0, 1.02, 1)
        elif s.name == "Gain":
            s.default_value = (1.05, 1.0, 0.94, 1)
    L.new(b.outputs["Image"], cb.inputs["Image"])
    cv = N.new("CompositorNodeCurveRGB")
    cv.label = "Contrast (gentle S, lifted toe for phones)"
    cv.name = "TLWC_Contrast"
    cm = cv.mapping.curves[3]
    cm.points.new(0.25, 0.215)
    cm.points.new(0.70, 0.76)
    cm.points[0].location = (0.0, 0.012)
    cv.mapping.update()
    L.new(cb.outputs["Image"], cv.inputs["Image"])
    # 4. vignette
    em = N.new("CompositorNodeEllipseMask")
    em.inputs["Size"].default_value = (0.88, 0.80)
    bl = N.new("CompositorNodeBlur")
    bl.inputs["Size"].default_value = (300.0, 300.0)
    L.new(em.outputs[0], bl.inputs["Image"])
    mx = N.new("ShaderNodeMix")
    mx.data_type = 'RGBA'
    mx.blend_type = 'MULTIPLY'
    mx.label = "Vignette"
    mx.inputs[0].default_value = 0.38
    L.new(cv.outputs["Image"], mx.inputs[6])
    L.new(bl.outputs["Image"], mx.inputs[7])
    out = N.new("NodeGroupOutput")
    L.new(mx.outputs[2], out.inputs["Image"])
    # per-shot exposure trim (stops), held for the length of each shot
    def trim(i):
        k = 0
        for j, s in enumerate(anim.SHOTS):
            if i >= s[1]:
                k = j
        return EXPOSURE.get(anim.SHOTS[k][0], 0.0)
    key_scalar(g, 'nodes["TLWC_Exposure"].inputs[1].default_value', trim)
    for k, n in enumerate((rl, gl, ex, a, b, cb, cv, mx, out)):
        n.location = (k * 220, 0)
    em.location, bl.location = (1100, -300), (1320, -300)
    return g


EXPOSURE = {"S2a_street_reveal": 0.45, "S2b_stranger_stalled": 0.45, "S2c_rider_notices": 0.3, "S3a_lamp_angles_down": 0.0,
            "S3c_climbing_in_the_beam": 0.2, "S3d_glove_on_lamp": 0.2, "S4b_door_held_for_neighbour": 0.35,
            "S5b_rider_wrestles_bike": 0.55, "S7_puddle_one_doorway": 0.4}
TITLE = "THE LIGHT WE CARRY"
CREDITS = ["Produced by Joe Moyo", "Animation, sound design and original score by Claude", "Built and rendered in Blender"]


def build_edit(film, cams, audio_dir=None, font_path=None):
    """Scene 'EDIT': one labelled scene strip per shot, titles, fade, and the sound stems."""
    ed = bpy.data.scenes.new("EDIT")
    r, fr = ed.render, film.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = fr.resolution_x, fr.resolution_y, 100
    r.fps = FPS
    ed.frame_start, ed.frame_end = 1, NFRAMES
    ed.view_settings.view_transform = 'Standard'
    ed.view_settings.look = 'None'
    r.use_sequencer = True
    r.use_compositing = False
    r.dither_intensity = 1.0
    r.image_settings.media_type = 'VIDEO' if hasattr(r.image_settings, "media_type") else r.image_settings.media_type
    r.image_settings.file_format = 'FFMPEG'
    r.ffmpeg.format = 'MPEG4'
    r.ffmpeg.codec = 'H264'
    r.ffmpeg.constant_rate_factor = 'HIGH'
    r.ffmpeg.audio_codec = 'AAC'
    r.ffmpeg.audio_bitrate = 320
    r.filepath = "//renders/The_Light_We_Carry_from_sequencer.mp4"
    se = ed.sequence_editor_create()
    for k, ((name, start, cam), end) in enumerate(zip(anim.SHOTS, anim.SHOT_END)):
        s = se.strips.new_scene(name, film, channel=1 + (k % 2), frame_start=1)
        s.scene_input = 'CAMERA'
        s.scene_camera = cams[cam]
        s.frame_offset_start = start
        s.frame_final_duration = end - start
        s.color_tag = 'COLOR_0%d' % (1 + (k % 2) * 4)
    font = None
    if font_path and os.path.exists(font_path):
        font = bpy.data.fonts.load(font_path)
        font.pack()

    def text(name, txt, f0, f1, size, y, ch, alpha=1.0, x=0.26):
        t = se.strips.new_effect(name=name, type='TEXT', channel=ch, frame_start=f0 + 1, length=f1 - f0)
        t.text = txt
        t.font_size = size
        if font:
            t.font = font
        t.color = (0.93, 0.88, 0.80, 1.0)
        t.location = (x, y)
        t.anchor_x, t.anchor_y = 'CENTER', 'CENTER'
        t.alignment_x = 'CENTER'
        t.use_shadow = False
        t.blend_type = 'ALPHA_OVER'
        fade = 20
        frames = [f0 + 1, f0 + 1 + fade, f1 - fade, f1]
        set_fcurve(ed, f'sequence_editor.strips_all["{name}"].blend_alpha', 0,
                   list(range(f0 + 1, f1 + 1)),
                   [alpha * min(1.0, (f - f0 - 1) / fade, (f1 - f) / fade) for f in range(f0 + 1, f1 + 1)], interp=1)
        return t
    text("TITLE_the_light_we_carry", TITLE, 2610, 2736, 62, 0.60, 4)
    text("CREDITS", "\n".join(CREDITS), 2748, 2850, 27, 0.60, 5, 0.9)
    fo = se.strips.new_effect(name="FADE_TO_BLACK", type='COLOR', channel=6, frame_start=2833, length=48)
    fo.color = (0, 0, 0)
    fo.blend_type = 'ALPHA_OVER'
    set_fcurve(ed, 'sequence_editor.strips_all["FADE_TO_BLACK"].blend_alpha', 0, list(range(2833, 2881)),
               [min(1.0, (f - 2832) / 40.0) for f in range(2833, 2881)], interp=1)
    if audio_dir:
        for ch, (label, fn) in enumerate((("SOUND_ambience_rain_wind_sea", "ambience.flac"), ("SOUND_foley_bike_steps_door", "foley.flac"),
                                           ("SOUND_music_original_score", "music.flac")), start=7):
            p = os.path.join(audio_dir, fn)
            if os.path.exists(p):
                s = se.strips.new_sound(label, p, channel=ch, frame_start=1)
                s.volume = 1.0
                s.sound.pack()
    ed.render.ffmpeg.audio_mixrate = 48000
    return ed
