"""Procedural materials: wet brick, asphalt with rain-rippled puddles, brushed brass, worn paint."""
import bpy

M = {}


def _new(name):
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    M[name] = m
    return m, nt, bsdf


def _n(nt, typ, **kw):
    n = nt.nodes.new(typ)
    for k, v in kw.items():
        if k.startswith("_"):
            setattr(n, k[1:], v)
        else:
            key = int(k[1:]) if (k[0] == 'i' and k[1:].isdigit()) else k.replace("_", " ")
            n.inputs[key].default_value = v
    return n


def _math(nt, op, a, b=None, c=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    for i, v in enumerate((a, b, c)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def _bump(nt, height, strength=0.3, dist=0.01, normal=None):
    b = nt.nodes.new("ShaderNodeBump")
    b.inputs["Strength"].default_value = strength
    b.inputs["Distance"].default_value = dist
    nt.links.new(height, b.inputs["Height"])
    if normal is not None:
        nt.links.new(normal, b.inputs["Normal"])
    return b.outputs[0]


def _worldpos(nt):
    g = nt.nodes.new("ShaderNodeNewGeometry")
    return g.outputs["Position"]


def _noise(nt, scale, detail=3.0, rough=0.55, vec=None, dims='3D'):
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.noise_dimensions = dims
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    if vec is not None:
        nt.links.new(vec, n.inputs["Vector"])
    return n


def _ramp(nt, fac, stops):
    r = nt.nodes.new("ShaderNodeValToRGB")
    els = r.color_ramp.elements
    els[0].position, els[0].color = stops[0]
    els[1].position, els[1].color = stops[-1]
    for pos, colr in stops[1:-1]:
        e = els.new(pos)
        e.color = colr
    nt.links.new(fac, r.inputs["Fac"])
    return r.outputs["Color"]


def _mixc(nt, fac, a, b, blend='MIX'):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = 'RGBA'
    m.blend_type = blend
    for sock, v in ((m.inputs[0], fac), (m.inputs[6], a), (m.inputs[7], b)):
        if isinstance(v, (int, float)):
            sock.default_value = v if sock.type == 'VALUE' else (v, v, v, 1.0)
        elif isinstance(v, tuple):
            sock.default_value = v
        else:
            nt.links.new(v, sock)
    return m.outputs[2]


# -------------------------------------------------------------- time + ripples
def time_value(nt):
    """Value node = film time in seconds, stepped on twos (driver uses a simple expression, no Python needed)."""
    v = nt.nodes.new("ShaderNodeValue")
    v.label = "TIME_SECONDS_ON_TWOS"
    d = v.outputs[0].driver_add("default_value").driver
    d.type = 'SCRIPTED'
    d.expression = "floor((frame-1)/2)*2/24"
    return v.outputs[0]


def ripple_group():
    """Node group: rain-drop ripple height field. Loops every 2 seconds."""
    g = bpy.data.node_groups.get("RainRipples")
    if g:
        return g
    g = bpy.data.node_groups.new("RainRipples", "ShaderNodeTree")
    g.interface.new_socket("Vector", in_out='INPUT', socket_type='NodeSocketVector')
    g.interface.new_socket("Time", in_out='INPUT', socket_type='NodeSocketFloat')
    g.interface.new_socket("Height", in_out='OUTPUT', socket_type='NodeSocketFloat')
    gi = g.nodes.new("NodeGroupInput")
    go = g.nodes.new("NodeGroupOutput")
    total = None
    # (cells per metre, cycles per second, max radius in cell units, ring frequency, amplitude)
    for k, (scale, rate, rmax, freq, amp) in enumerate([(2.2, 1.0, 0.62, 34.0, 1.0),
                                                        (3.4, 1.5, 0.55, 30.0, 0.7),
                                                        (1.3, 0.5, 0.7, 40.0, 0.9)]):
        mp = g.nodes.new("ShaderNodeMapping")
        mp.inputs["Location"].default_value = (3.7 * k + 0.31, 1.9 * k + 0.77, 0)
        mp.inputs["Scale"].default_value = (scale, scale, 0.0)
        g.links.new(gi.outputs["Vector"], mp.inputs["Vector"])
        vo = g.nodes.new("ShaderNodeTexVoronoi")
        vo.voronoi_dimensions = '2D'
        vo.feature = 'F1'
        vo.inputs["Scale"].default_value = 1.0
        g.links.new(mp.outputs[0], vo.inputs["Vector"])
        sep = g.nodes.new("ShaderNodeSeparateColor")
        g.links.new(vo.outputs["Color"], sep.inputs[0])
        ph = _math(g, 'MULTIPLY', gi.outputs["Time"], rate)
        ph = _math(g, 'ADD', ph, sep.outputs[0])
        age = _math(g, 'FRACT', ph)
        rad = _math(g, 'MULTIPLY', age, rmax)
        dd = _math(g, 'SUBTRACT', vo.outputs["Distance"], rad)
        wave = _math(g, 'SINE', _math(g, 'MULTIPLY', dd, freq))
        env = _math(g, 'MULTIPLY', dd, 9.0)
        env = _math(g, 'MULTIPLY', env, env)
        env = _math(g, 'POWER', 2.718, _math(g, 'MULTIPLY', env, -1.0))
        fade = _math(g, 'SUBTRACT', 1.0, age)
        fade = _math(g, 'MULTIPLY', fade, fade)
        h = _math(g, 'MULTIPLY', wave, env)
        h = _math(g, 'MULTIPLY', h, fade)
        h = _math(g, 'MULTIPLY', h, amp)
        total = h if total is None else _math(g, 'ADD', total, h)
    g.links.new(total, go.inputs["Height"])
    return g


def _ripples(nt, vec, time):
    n = nt.nodes.new("ShaderNodeGroup")
    n.node_tree = ripple_group()
    nt.links.new(vec, n.inputs["Vector"])
    nt.links.new(time, n.inputs["Time"])
    return n.outputs["Height"]


# ------------------------------------------------------------------- builders
def brick(name, c1, c2, mortar=(0.05, 0.047, 0.045, 1), bw=0.225, rh=0.075):
    m, nt, b = _new(name)
    pos = _worldpos(nt)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(pos, sep.inputs[0])
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(_math(nt, 'ADD', sep.outputs[0], sep.outputs[1]), comb.inputs[0])
    nt.links.new(sep.outputs[2], comb.inputs[1])
    bt = nt.nodes.new("ShaderNodeTexBrick")
    bt.inputs["Scale"].default_value = 1.0
    bt.inputs["Brick Width"].default_value = bw
    bt.inputs["Row Height"].default_value = rh
    bt.inputs["Mortar Size"].default_value = 0.011
    bt.inputs["Mortar Smooth"].default_value = 0.3
    bt.inputs["Bias"].default_value = -0.2
    bt.inputs["Color1"].default_value = c1
    bt.inputs["Color2"].default_value = c2
    bt.inputs["Mortar"].default_value = mortar
    nt.links.new(comb.outputs[0], bt.inputs["Vector"])
    stain = _noise(nt, 0.7, 4.0, 0.6, pos)
    grime = _ramp(nt, stain.outputs["Fac"], [(0.3, (0.45, 0.45, 0.47, 1)), (0.75, (1, 1, 1, 1))])
    base = _mixc(nt, 1.0, bt.outputs["Color"], grime, 'MULTIPLY')
    # rain-soaked: darker and glossier towards the ground
    wet = _math(nt, 'SUBTRACT', 1.0, _math(nt, 'DIVIDE', sep.outputs[2], 3.0), clamp=True)
    base = _mixc(nt, _math(nt, 'MULTIPLY', wet, 0.45), base, (0.02, 0.018, 0.018, 1))
    nt.links.new(base, b.inputs["Base Color"])
    fine = _noise(nt, 55.0, 2.0, 0.6, pos)
    rough = _math(nt, 'ADD', _math(nt, 'MULTIPLY', fine.outputs["Fac"], 0.25),
                  _math(nt, 'SUBTRACT', 0.42, _math(nt, 'MULTIPLY', wet, 0.2)))
    nt.links.new(rough, b.inputs["Roughness"])
    h = _math(nt, 'ADD', _math(nt, 'MULTIPLY', bt.outputs["Fac"], -1.0), _math(nt, 'MULTIPLY', fine.outputs["Fac"], 0.35))
    nt.links.new(_bump(nt, h, 0.9, 0.006), b.inputs["Normal"])
    return m


def stone(name, color=(0.33, 0.32, 0.30, 1), rough=0.5, wet=0.3):
    m, nt, b = _new(name)
    pos = _worldpos(nt)
    n1 = _noise(nt, 3.0, 5.0, 0.6, pos)
    n2 = _noise(nt, 70.0, 2.0, 0.5, pos)
    colr = _mixc(nt, n1.outputs["Fac"], tuple(c * 0.55 for c in color[:3]) + (1,), color)
    nt.links.new(colr, b.inputs["Base Color"])
    nt.links.new(_math(nt, 'ADD', _math(nt, 'MULTIPLY', n1.outputs["Fac"], 0.3), rough - wet), b.inputs["Roughness"])
    nt.links.new(_bump(nt, n2.outputs["Fac"], 0.35, 0.004), b.inputs["Normal"])
    return m


def ground(name, kind):
    """Wet ground. kind: 'asphalt' (road with standing puddles), 'paving' (slabs), 'tiles' (lobby floor)."""
    m, nt, b = _new(name)
    pos = _worldpos(nt)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(pos, sep.inputs[0])
    t = time_value(nt)
    fine = _noise(nt, 90.0, 3.0, 0.6, pos)
    mid = _noise(nt, 6.0, 4.0, 0.6, pos)
    low = _noise(nt, 0.45, 3.0, 0.5, pos)
    low.inputs["Distortion"].default_value = 0.6
    if kind == 'asphalt':
        base = _mixc(nt, mid.outputs["Fac"], (0.012, 0.012, 0.013, 1), (0.03, 0.03, 0.032, 1))
        # puddle mask: low-frequency noise, plus the gutter along the kerb (y just below 0)
        gutter = _math(nt, 'SUBTRACT', 1.0, _math(nt, 'MULTIPLY', _math(nt, 'ABSOLUTE', _math(nt, 'ADD', sep.outputs[1], 0.35)), 2.2), clamp=True)
        pm = _math(nt, 'ADD', low.outputs["Fac"], _math(nt, 'MULTIPLY', gutter, 0.16))
        # hero puddle window (centre x=-10.4, y=-2.1)
        hx = _math(nt, 'DIVIDE', _math(nt, 'ADD', sep.outputs[0], 10.4), 3.4)
        hy = _math(nt, 'DIVIDE', _math(nt, 'ADD', sep.outputs[1], 2.1), 1.5)
        hero = _math(nt, 'SUBTRACT', 1.0, _math(nt, 'ADD', _math(nt, 'MULTIPLY', hx, hx), _math(nt, 'MULTIPLY', hy, hy)), clamp=True)
        pm = _math(nt, 'ADD', pm, _math(nt, 'MULTIPLY', hero, 0.42))
        # second standing puddle on the road in front of the entrance (closing shot)
        ex = _math(nt, 'DIVIDE', _math(nt, 'ADD', sep.outputs[0], -0.6), 3.0)
        ey = _math(nt, 'DIVIDE', _math(nt, 'ADD', sep.outputs[1], 5.0), 2.3)
        ent = _math(nt, 'SUBTRACT', 1.0, _math(nt, 'ADD', _math(nt, 'MULTIPLY', ex, ex), _math(nt, 'MULTIPLY', ey, ey)), clamp=True)
        pm = _math(nt, 'ADD', pm, _math(nt, 'MULTIPLY', ent, 0.42))
        mask = _ramp(nt, pm, [(0.60, (0, 0, 0, 1)), (0.66, (1, 1, 1, 1))])
        rough_dry, bump_s = 0.33, 0.55
    elif kind == 'paving':
        comb = nt.nodes.new("ShaderNodeCombineXYZ")
        nt.links.new(sep.outputs[0], comb.inputs[0])
        nt.links.new(sep.outputs[1], comb.inputs[1])
        bt = nt.nodes.new("ShaderNodeTexBrick")
        bt.inputs["Scale"].default_value = 1.0
        bt.inputs["Brick Width"].default_value = 0.9
        bt.inputs["Row Height"].default_value = 0.6
        bt.inputs["Mortar Size"].default_value = 0.012
        bt.inputs["Color1"].default_value = (0.07, 0.068, 0.066, 1)
        bt.inputs["Color2"].default_value = (0.05, 0.05, 0.052, 1)
        bt.inputs["Mortar"].default_value = (0.012, 0.012, 0.012, 1)
        nt.links.new(comb.outputs[0], bt.inputs["Vector"])
        base = _mixc(nt, 1.0, bt.outputs["Color"], _ramp(nt, mid.outputs["Fac"], [(0.2, (0.6, 0.6, 0.6, 1)), (0.8, (1, 1, 1, 1))]), 'MULTIPLY')
        mask = _ramp(nt, low.outputs["Fac"], [(0.56, (0, 0, 0, 1)), (0.66, (1, 1, 1, 1))])
        rough_dry, bump_s = 0.28, 0.4
    else:  # tiles
        comb = nt.nodes.new("ShaderNodeCombineXYZ")
        nt.links.new(sep.outputs[0], comb.inputs[0])
        nt.links.new(sep.outputs[1], comb.inputs[1])
        ck = nt.nodes.new("ShaderNodeTexChecker")
        ck.inputs["Scale"].default_value = 1.0 / 0.3 / 2
        ck.inputs["Color1"].default_value = (0.30, 0.10, 0.055, 1)
        ck.inputs["Color2"].default_value = (0.50, 0.42, 0.30, 1)
        nt.links.new(comb.outputs[0], ck.inputs["Vector"])
        base = _mixc(nt, 1.0, ck.outputs["Color"], _ramp(nt, mid.outputs["Fac"], [(0.2, (0.7, 0.7, 0.7, 1)), (0.8, (1, 1, 1, 1))]), 'MULTIPLY')
        # wet film tracked in near the door (door at x=0, y=4.2)
        dx = sep.outputs[0]
        dy = _math(nt, 'SUBTRACT', sep.outputs[1], 4.3)
        r2 = _math(nt, 'ADD', _math(nt, 'MULTIPLY', dx, dx), _math(nt, 'MULTIPLY', _math(nt, 'MULTIPLY', dy, dy), 0.45))
        near = _math(nt, 'SUBTRACT', 1.0, _math(nt, 'DIVIDE', r2, 5.0), clamp=True)
        mask = _ramp(nt, _math(nt, 'ADD', _math(nt, 'MULTIPLY', near, 0.6), _math(nt, 'MULTIPLY', low.outputs["Fac"], 0.5)),
                     [(0.52, (0, 0, 0, 1)), (0.62, (1, 1, 1, 1))])
        rough_dry, bump_s = 0.32, 0.15
    wetbase = _mixc(nt, 1.0, base, (0.45, 0.45, 0.47, 1), 'MULTIPLY')
    nt.links.new(_mixc(nt, mask, base, wetbase), b.inputs["Base Color"])
    rough = _math(nt, 'ADD', rough_dry, _math(nt, 'MULTIPLY', fine.outputs["Fac"], 0.22))
    nt.links.new(_mixc(nt, mask, rough, 0.015), b.inputs["Roughness"])
    # bump: gritty surface where dry, rain rings where water stands
    rip = _ripples(nt, pos, t) if kind != 'tiles' else None
    grit = _math(nt, 'ADD', _math(nt, 'MULTIPLY', fine.outputs["Fac"], bump_s), _math(nt, 'MULTIPLY', mid.outputs["Fac"], 0.3))
    if kind == 'asphalt':
        # wheel wake: rings around the WAKE empty, amplitude animated on the WakeAmp value node
        tc = nt.nodes.new("ShaderNodeTexCoord")
        tc.name = "WAKE_COORD"
        ln = nt.nodes.new("ShaderNodeVectorMath")
        ln.operation = 'LENGTH'
        nt.links.new(tc.outputs["Object"], ln.inputs[0])
        r = ln.outputs["Value"]
        amp = nt.nodes.new("ShaderNodeValue")
        amp.name = "WAKE_AMP"
        amp.outputs[0].default_value = 0.0
        w = _math(nt, 'SINE', _math(nt, 'SUBTRACT', _math(nt, 'MULTIPLY', r, 30.0), _math(nt, 'MULTIPLY', t, 16.0)))
        w = _math(nt, 'MULTIPLY', w, _math(nt, 'POWER', 2.718, _math(nt, 'MULTIPLY', r, -1.6)))
        w = _math(nt, 'MULTIPLY', w, amp.outputs[0])
        rip = _math(nt, 'ADD', rip, _math(nt, 'MULTIPLY', w, 2.2))
    if rip is not None:
        h = _mixc(nt, mask, grit, _math(nt, 'MULTIPLY', rip, 0.8))
        gr = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(h, gr.inputs[0])
        nt.links.new(_bump(nt, gr.outputs[0], 0.5, 0.012), b.inputs["Normal"])
        # ripples on the merely-wet areas too, faint
    else:
        h = _mixc(nt, mask, grit, 0.0)
        gr = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(h, gr.inputs[0])
        nt.links.new(_bump(nt, gr.outputs[0], 0.3, 0.004), b.inputs["Normal"])
    return m


def paint(name, color, under=(0.16, 0.12, 0.09, 1), rough=0.38, wear=0.5, metal_under=False):
    """Worn paint: chips on exposed edges and in noisy patches reveal what is underneath."""
    m, nt, b = _new(name)
    pos = _worldpos(nt)
    g = nt.nodes.new("ShaderNodeNewGeometry")
    n1 = _noise(nt, 9.0, 6.0, 0.7, pos)
    n2 = _noise(nt, 60.0, 2.0, 0.6, pos)
    edge = _math(nt, 'MULTIPLY', _math(nt, 'SUBTRACT', g.outputs["Pointiness"], 0.5), 6.0)
    chip = _math(nt, 'ADD', _math(nt, 'MULTIPLY', n1.outputs["Fac"], 1.0), edge)
    mask = _ramp(nt, chip, [(0.60 + (1 - wear) * 0.25, (0, 0, 0, 1)), (0.66 + (1 - wear) * 0.25, (1, 1, 1, 1))])
    shade = _mixc(nt, n2.outputs["Fac"], tuple(c * 0.8 for c in color[:3]) + (1,), color)
    nt.links.new(_mixc(nt, mask, shade, under), b.inputs["Base Color"])
    nt.links.new(_mixc(nt, mask, rough, 0.7), b.inputs["Roughness"])
    if metal_under:
        nt.links.new(mask, b.inputs["Metallic"])
    h = _math(nt, 'ADD', _math(nt, 'MULTIPLY', mask, -1.0), _math(nt, 'MULTIPLY', n2.outputs["Fac"], 0.15))
    nt.links.new(_bump(nt, h, 0.4, 0.003), b.inputs["Normal"])
    return m


def brass(name="brass", tarnish=0.45):
    m, nt, b = _new(name)
    pos = _worldpos(nt)
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (2.0, 2.0, 260.0)   # brushed streaks
    nt.links.new(pos, mp.inputs["Vector"])
    streak = _noise(nt, 4.0, 3.0, 0.6, mp.outputs[0])
    blot = _noise(nt, 11.0, 5.0, 0.65, pos)
    colr = _mixc(nt, _math(nt, 'MULTIPLY', blot.outputs["Fac"], tarnish * 1.6),
                 (0.83, 0.56, 0.20, 1), (0.25, 0.17, 0.07, 1))
    nt.links.new(colr, b.inputs["Base Color"])
    b.inputs["Metallic"].default_value = 1.0
    nt.links.new(_math(nt, 'ADD', 0.24, _math(nt, 'MULTIPLY', streak.outputs["Fac"], 0.22)), b.inputs["Roughness"])
    b.inputs["Anisotropic"].default_value = 0.6
    nt.links.new(_bump(nt, streak.outputs["Fac"], 0.12, 0.001), b.inputs["Normal"])
    return m


def metal(name, color, rough=0.35):
    m, nt, b = _new(name)
    b.inputs["Base Color"].default_value = color
    b.inputs["Metallic"].default_value = 1.0
    b.inputs["Roughness"].default_value = rough
    return m


def plain(name, color, rough=0.6, bump=0.0, scale=120.0, spec=0.5):
    """Clay / felt / rubber: matte with a little fingerprint-scale texture for the miniature feel."""
    m, nt, b = _new(name)
    b.inputs["Base Color"].default_value = color
    b.inputs["Roughness"].default_value = rough
    b.inputs["Specular IOR Level"].default_value = spec
    if bump:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        n = _noise(nt, scale, 3.0, 0.6, tc.outputs["Object"])
        nt.links.new(_bump(nt, n.outputs["Fac"], bump, 0.002), b.inputs["Normal"])
    return m


def emissive(name, color, strength, tex=None):
    """Practical light surface. Strength lives on a named Value node 'POWER' so it can be keyed."""
    m, nt, b = _new(name)
    b.inputs["Base Color"].default_value = (0.02, 0.02, 0.02, 1)
    b.inputs["Roughness"].default_value = 0.08
    pw = nt.nodes.new("ShaderNodeValue")
    pw.name = "POWER"
    pw.outputs[0].default_value = 1.0
    colsock = None
    if tex == 'window':
        # curtain folds + a soft falloff so the glow reads as a room, not a flat card
        tc = nt.nodes.new("ShaderNodeTexCoord")
        wv = nt.nodes.new("ShaderNodeTexWave")
        wv.inputs["Scale"].default_value = 7.0
        wv.inputs["Distortion"].default_value = 1.5
        nt.links.new(tc.outputs["Object"], wv.inputs["Vector"])
        sp = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(tc.outputs["Object"], sp.inputs[0])
        grad = _math(nt, 'ADD', 0.75, _math(nt, 'MULTIPLY', sp.outputs[1], 0.5))
        f = _math(nt, 'MULTIPLY', _math(nt, 'ADD', 0.55, _math(nt, 'MULTIPLY', wv.outputs["Fac"], 0.45)), grad)
        colsock = _mixc(nt, f, tuple(c * 0.25 for c in color[:3]) + (1,), color)
        nt.links.new(colsock, b.inputs["Emission Color"])
    else:
        b.inputs["Emission Color"].default_value = color
    nt.links.new(_math(nt, 'MULTIPLY', pw.outputs[0], strength), b.inputs["Emission Strength"])
    return m


def glass(name, tint=(0.8, 0.9, 0.95, 1), alpha=0.25, rough=0.03):
    """Cheap architectural glass: glossy with partial transparency (no refraction noise)."""
    m, nt, b = _new(name)
    b.inputs["Base Color"].default_value = tint
    b.inputs["Roughness"].default_value = rough
    b.inputs["Alpha"].default_value = alpha
    return m


def rain_mat(name="rain"):
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    df = nt.nodes.new("ShaderNodeBsdfDiffuse")
    tl = nt.nodes.new("ShaderNodeBsdfTranslucent")
    df.inputs["Color"].default_value = (0.9, 0.95, 1.0, 1)
    tl.inputs["Color"].default_value = (0.9, 0.95, 1.0, 1)
    add = nt.nodes.new("ShaderNodeAddShader")
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.name = "RAIN_MIX"
    # streaks fade out close to the lens, so a drop a hand's width away never fills the frame
    cam = nt.nodes.new("ShaderNodeCameraData")
    near = nt.nodes.new("ShaderNodeMapRange")
    near.inputs["From Min"].default_value = 1.0
    near.inputs["From Max"].default_value = 4.0
    near.inputs["To Min"].default_value = 0.0
    near.inputs["To Max"].default_value = 0.5
    nt.links.new(cam.outputs["View Distance"], near.inputs["Value"])
    nt.links.new(near.outputs[0], mix.inputs[0])
    nt.links.new(df.outputs[0], add.inputs[0])
    nt.links.new(tl.outputs[0], add.inputs[1])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(add.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    M[name] = m
    return m


def build_all():
    brick("brick_main", (0.33, 0.105, 0.07, 1), (0.22, 0.075, 0.055, 1))
    brick("brick_east", (0.20, 0.12, 0.09, 1), (0.13, 0.09, 0.075, 1))
    stone("stone")
    stone("stone_dark", (0.14, 0.14, 0.145, 1), 0.45, 0.25)
    stone("concrete", (0.2, 0.2, 0.2, 1), 0.6, 0.2)
    ground("asphalt", 'asphalt')
    ground("paving", 'paving')
    ground("tiles", 'tiles')
    paint("paint_door", (0.02, 0.13, 0.12, 1), wear=0.65)
    paint("paint_frame", (0.42, 0.39, 0.33, 1), wear=0.6)
    paint("paint_stucco", (0.40, 0.36, 0.29, 1), under=(0.20, 0.19, 0.18, 1), rough=0.6, wear=0.8)
    paint("paint_shop", (0.10, 0.16, 0.27, 1), wear=0.7)
    paint("paint_iron", (0.012, 0.012, 0.014, 1), under=(0.14, 0.055, 0.025, 1), rough=0.32, wear=0.55)
    paint("paint_bike", (0.62, 0.10, 0.02, 1), under=(0.30, 0.30, 0.31, 1), rough=0.28, wear=0.5, metal_under=True)
    paint("paint_wall_in", (0.50, 0.42, 0.27, 1), under=(0.30, 0.27, 0.22, 1), rough=0.55, wear=0.35)
    paint("paint_dado", (0.03, 0.10, 0.08, 1), under=(0.28, 0.24, 0.17, 1), rough=0.25, wear=0.5)
    paint("paint_white", (0.55, 0.55, 0.52, 1), under=(0.2, 0.2, 0.2, 1), wear=0.45, metal_under=True)
    brass("brass")
    metal("steel", (0.55, 0.56, 0.58, 1), 0.32)
    metal("chrome", (0.8, 0.8, 0.82, 1), 0.12)
    plain("rubber", (0.012, 0.012, 0.012, 1), 0.55, 0.3, 300)
    plain("wood", (0.10, 0.055, 0.03, 1), 0.5, 0.25, 40)
    plain("black", (0.008, 0.008, 0.009, 1), 0.5)
    glass("glass")
    g = glass("glass_wire", (0.75, 0.85, 0.8, 1), 0.18, 0.06)
    # the entrance's frosted glass catches the lobby's emergency light: a faint warm glow keyed with it (POWER)
    nt = g.node_tree
    pb = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    pw = nt.nodes.new("ShaderNodeValue")
    pw.name = "POWER"
    pw.outputs[0].default_value = 0.0
    pb.inputs["Emission Color"].default_value = (1.0, 0.56, 0.26, 1)
    nt.links.new(_math(nt, 'MULTIPLY', pw.outputs[0], 1.1), pb.inputs["Emission Strength"])
    # practicals (strength via POWER value nodes, keyed in anim.py)
    emissive("win_a", (1.0, 0.56, 0.20, 1), 5.0, 'window')
    emissive("win_b", (1.0, 0.68, 0.34, 1), 3.2, 'window')
    emissive("win_c", (0.95, 0.75, 0.50, 1), 2.2, 'window')
    emissive("win_tv", (0.45, 0.60, 1.0, 1), 1.6, 'window')
    emissive("win_shop", (1.0, 0.72, 0.36, 1), 5.5, 'window')
    emissive("lamp_head", (1.0, 0.55, 0.18, 1), 40.0)
    emissive("emerg_lens", (1.0, 0.50, 0.12, 1), 14.0)
    emissive("pendant", (1.0, 0.78, 0.5, 1), 18.0)
    emissive("bike_lens", (1.0, 0.74, 0.42, 1), 60.0)
    emissive("bike_tail", (1.0, 0.03, 0.01, 1), 6.0)
    emissive("beacon", (1.0, 0.05, 0.02, 1), 30.0)
    # dark windows keep a faint sky sheen
    for nm in ("win_a", "win_b", "win_c", "win_tv", "win_shop"):
        M[nm].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.015, 0.02, 0.025, 1)
    # puppets
    plain("skin", (0.42, 0.25, 0.17, 1), 0.6, 0.25, 160)
    plain("hivis", (0.72, 0.80, 0.03, 1), 0.55, 0.3, 200)
    plain("trouser", (0.045, 0.05, 0.065, 1), 0.7, 0.3, 200)
    plain("helmet", (0.03, 0.20, 0.22, 1), 0.3)
    plain("bag", (0.02, 0.16, 0.17, 1), 0.55, 0.3, 90)
    plain("glove", (0.11, 0.12, 0.15, 1), 0.6, 0.35, 220)
    plain("coat", (0.34, 0.22, 0.11, 1), 0.85, 0.45, 150)
    plain("coat_dark", (0.20, 0.125, 0.06, 1), 0.85, 0.45, 150)
    plain("scarf", (0.04, 0.20, 0.13, 1), 0.85, 0.5, 120)
    plain("hat", (0.075, 0.055, 0.045, 1), 0.8, 0.4, 150)
    plain("raincoat", (0.62, 0.20, 0.17, 1), 0.38, 0.2, 100)
    plain("raincoat_dark", (0.36, 0.10, 0.085, 1), 0.38, 0.2, 100)
    plain("jeans", (0.04, 0.06, 0.11, 1), 0.75, 0.3, 200)
    plain("paper", (0.42, 0.31, 0.18, 1), 0.7, 0.3, 60)
    plain("boot", (0.03, 0.02, 0.015, 1), 0.4, 0.2, 150)
    plain("shoe_old", (0.07, 0.04, 0.025, 1), 0.35, 0.2, 150)
    plain("welly", (0.25, 0.20, 0.02, 1), 0.3)
    # retro-reflective tape: reads in the dark, flares when a light finds it
    m, nt, b = _new("reflective")
    b.inputs["Base Color"].default_value = (0.85, 0.87, 0.9, 1)
    b.inputs["Roughness"].default_value = 0.25
    b.inputs["Metallic"].default_value = 0.6
    b.inputs["Emission Color"].default_value = (0.8, 0.85, 0.9, 1)
    b.inputs["Emission Strength"].default_value = 0.06
    rain_mat()
    return M
