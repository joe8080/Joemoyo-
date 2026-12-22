#!/usr/bin/env python3
"""
Mona Lisa lithophane - a thin panel that shows the painting when lit from behind.

    pip install numpy pillow
    python3 make_lithophane.py path/to/image.jpg

Source image: Leonardo da Vinci's Mona Lisa (public domain), photo via Wikimedia Commons.
The panel stands upright (X = width, Z = height, Y = thickness) so it prints vertically.
"""
import os
import sys

import numpy as np
from PIL import Image, ImageFilter, ImageOps

WIDTH_MM = 110.0      # 110 x ~164 mm fits every Bambu printer, including the A1 mini
PIXEL_MM = 0.35       # detail size; a 0.4 mm nozzle cannot resolve finer than this
T_MIN, T_MAX = 0.7, 3.0   # thinnest (brightest) and thickest (darkest) areas
FRAME_MM = 4.0        # solid dark border for stiffness
HERE = os.path.dirname(os.path.abspath(__file__))


def height_map(path):
    img = Image.open(path).convert("L")
    w = int(round(WIDTH_MM / PIXEL_MM))
    h = int(round(w * img.height / img.width))
    img = img.resize((w, h), Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=(1, 1))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    lum = (np.asarray(img, dtype=np.float64) / 255.0) ** 0.8     # lift the shadows a little
    thick = T_MIN + (1.0 - lum) * (T_MAX - T_MIN)
    f = int(round(FRAME_MM / PIXEL_MM))
    thick[:f, :] = thick[-f:, :] = T_MAX
    thick[:, :f] = thick[:, -f:] = T_MAX
    return thick, lum


def build_mesh(thick):
    h, w = thick.shape
    cols, rows = np.meshgrid(np.arange(w), np.arange(h))
    front = np.stack([cols * PIXEL_MM, -thick, (h - 1 - rows) * PIXEL_MM], -1).reshape(-1, 3)
    idx = np.arange(h * w).reshape(h, w)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    tris = [np.stack([a, d, c], 1), np.stack([a, c, b], 1)]            # picture face looks toward -Y
    ring = np.concatenate([idx[0, :-1], idx[:-1, -1], idx[-1, :0:-1], idx[:0:-1, 0]])   # clockwise from front
    back = front[ring].copy()
    back[:, 1] = 0.0
    n = len(front)
    k = len(ring)
    bi = n + np.arange(k)
    centre = n + k
    verts = np.vstack([front, back, [[(w - 1) * PIXEL_MM / 2, 0.0, (h - 1) * PIXEL_MM / 2]]])
    r0, r1, b0, b1 = ring, np.roll(ring, -1), bi, np.roll(bi, -1)
    tris += [np.stack([r0, r1, b1], 1), np.stack([r0, b1, b0], 1)]     # side walls
    tris.append(np.stack([b0, b1, np.full(k, centre)], 1))             # flat back
    return verts, np.vstack(tris)


def write_stl(path, v, t):
    tri = v[t]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = nrm, tri
    with open(path, "wb") as f:
        f.write(b"Mona Lisa lithophane".ljust(80, b" "))
        f.write(np.uint32(len(t)).tobytes())
        f.write(rec.tobytes())


def main():
    src = sys.argv[1]
    thick, _ = height_map(src)
    v, t = build_mesh(thick)
    write_stl(os.path.join(HERE, "MonaLisa_lithophane_110x164mm.stl"), v, t)
    # simulated back-lit look: light passing through white PLA falls off with thickness
    glow = np.exp(-(thick - T_MIN) * 1.25)
    warm = np.stack([glow * 255, glow * 236, glow * 200], -1).clip(0, 255).astype(np.uint8)
    Image.fromarray(warm).resize((thick.shape[1] * 3, thick.shape[0] * 3), Image.LANCZOS).save(
        os.path.join(HERE, "preview_backlit_simulation.png"))
    size = v.max(0) - v.min(0)
    print(f"panel {size[0]:.1f} x {size[2]:.1f} mm, thickness {T_MIN}-{size[1]:.1f} mm, {len(t)} triangles")


if __name__ == "__main__":
    main()
