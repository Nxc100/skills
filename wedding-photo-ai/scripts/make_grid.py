"""把 4 张图拼成 2x2 四宫格（等大格子，cover 居中裁切）。
用法： python make_grid.py <文件夹> [--nogap] [--ratio 3:4|4:5] [--name 输出名.png] [文件名1..4]
不给文件名则取文件夹内前 4 张(排除四宫格)。--nogap 无缝拼接。
--ratio 选格子长宽比（默认 3:4 全身；4:5 适配中近景册，少裁画面）。
输出名默认 <文件夹名>_四宫格.png（文件夹名通常=客户名），--name 可改。
"""
import sys
from pathlib import Path
from PIL import Image

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

folder = Path(sys.argv[1])
argv = sys.argv[2:]
nogap = "--nogap" in argv


def _flag_val(name, default=None):
    if name in argv and argv.index(name) + 1 < len(argv):
        return argv[argv.index(name) + 1]
    return default


ratio = _flag_val("--ratio", "3:4")
out_name = _flag_val("--name")
# 取正向文件名参数时，跳过 --flag 及其取值
consumed = set()
for fl in ("--ratio", "--name"):
    if fl in argv:
        i = argv.index(fl)
        consumed.update({i, i + 1})
names = [a for k, a in enumerate(argv) if not a.startswith("--") and k not in consumed]
exts = {".png", ".jpg", ".jpeg", ".webp"}
if names:
    files = [folder / n for n in names]
else:
    files = sorted([p for p in folder.iterdir() if p.suffix.lower() in exts and "四宫格" not in p.stem])[:4]
print("拼接:", [f.name for f in files])

try:
    rw, rh = (int(x) for x in ratio.split(":"))
    assert rw > 0 and rh > 0
except Exception:
    rw, rh = 3, 4
cell_w = 780
cell_h = int(round(cell_w * rh / rw))  # 3:4→1040、4:5→975；等大格子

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
out = folder / (out_name or f"{folder.name}_四宫格.png")
canvas.save(out)
print("saved", out, canvas.size)
