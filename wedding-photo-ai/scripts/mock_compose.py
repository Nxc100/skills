"""临时拼图(分析用)：输出到指定路径，不覆盖正式四宫格。
用法： python mock_compose.py <out_path> <LT> <RT> <LB> <RB>
四个位置顺序：左上 右上 左下 右下。无缝拼接。"""
import sys
from pathlib import Path
from PIL import Image

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

out_path = Path(sys.argv[1])
files = [Path(p) for p in sys.argv[2:6]]
cell_w, cell_h = 780, 1040

def cover(img, w, h):
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    img = img.resize((int(iw * scale), int(ih * scale)))
    nw, nh = img.size
    left, top = (nw - w) // 2, (nh - h) // 2
    return img.crop((left, top, left + w, top + h))

cells = [cover(Image.open(f).convert("RGB"), cell_w, cell_h) for f in files]
gap = 0
W, H = cell_w * 2, cell_h * 2
canvas = Image.new("RGB", (W, H), (255, 255, 255))
pos = [(0, 0), (cell_w, 0), (0, cell_h), (cell_w, cell_h)]
for c, p in zip(cells, pos):
    canvas.paste(c, p)
canvas.save(out_path)
print("saved", out_path, canvas.size)
