"""把 4 张图拼成 2x2 四宫格（统一裁成 3:4 等大格子）。
用法： python make_grid.py <文件夹> [--nogap] [文件名1 文件名2 文件名3 文件名4]
不给文件名则取文件夹内前 4 张(排除四宫格)。--nogap 则无缝拼接。
"""
import sys
from pathlib import Path
from PIL import Image

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

folder = Path(sys.argv[1])
nogap = "--nogap" in sys.argv
names = [a for a in sys.argv[2:] if not a.startswith("--")]
exts = {".png", ".jpg", ".jpeg", ".webp"}
if names:
    files = [folder / n for n in names]
else:
    files = sorted([p for p in folder.iterdir() if p.suffix.lower() in exts and "四宫格" not in p.stem])[:4]
print("拼接:", [f.name for f in files])

cell_w, cell_h = 780, 1040  # 3:4 等大格子

def cover(img, w, h):
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    img = img.resize((int(iw * scale), int(ih * scale)))
    nw, nh = img.size
    left, top = (nw - w) // 2, (nh - h) // 2
    return img.crop((left, top, left + w, top + h))

cells = [cover(Image.open(f).convert("RGB"), cell_w, cell_h) for f in files]
gap = 0 if nogap else 14
W = cell_w * 2 + gap * 3
H = cell_h * 2 + gap * 3
canvas = Image.new("RGB", (W, H), (255, 255, 255))
pos = [(gap, gap), (gap * 2 + cell_w, gap),
       (gap, gap * 2 + cell_h), (gap * 2 + cell_w, gap * 2 + cell_h)]
for c, p in zip(cells, pos):
    canvas.paste(c, p)
out = folder / "单人婚纱_四宫格.png"
canvas.save(out)
print("saved", out, canvas.size)
