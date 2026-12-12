import sys, os, glob
from PIL import Image, ImageDraw
src, out, cols = sys.argv[1], sys.argv[2], int(sys.argv[3])
files = sorted(glob.glob(os.path.join(src, "*.png")))
if len(sys.argv) > 4:
    sel = set(sys.argv[4].split(","))
    files = [f for f in files if os.path.basename(f).split("_")[-1].split(".")[0].lstrip("0") in sel]
ims = [Image.open(f).convert("RGB") for f in files]
w, h = ims[0].size
rows = (len(ims) + cols - 1) // cols
sheet = Image.new("RGB", (cols * w, rows * h), (20, 20, 20))
d = ImageDraw.Draw(sheet)
for k, (im, f) in enumerate(zip(ims, files)):
    x, y = (k % cols) * w, (k // cols) * h
    sheet.paste(im, (x, y))
    d.text((x + 4, y + 2), os.path.basename(f).split("_")[-1].split(".")[0], fill=(255, 255, 0))
sheet.save(out)
print(out, sheet.size)
