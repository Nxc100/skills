r"""拼「原图 + 候选」横向对比图，供按手册逐项 QC 打分。
用法： python qc_sheet.py <out.png> <原图> <候选1> [候选2 候选3 ...]
首图标 ORIG，其余 C1..Cn；统一高度、白底间隙、顶部标签条（标签用 ASCII，避免无中文字体环境乱码）。"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

H = 1000          # 每张统一高度
GAP = 14          # 图间白缝
BAR = 46          # 顶部标签条高度
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def _font(size=30):
    for f in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(f, size)
        except Exception:
            continue
    return ImageFont.load_default()


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    out = Path(sys.argv[1])
    paths = [Path(p) for p in sys.argv[2:]]
    for p in paths:
        if not p.exists():
            print("找不到：", p)
            return 2
    imgs = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        w = int(im.width * H / im.height)
        imgs.append(im.resize((w, H)))
    W = sum(i.width for i in imgs) + GAP * (len(imgs) - 1)
    canvas = Image.new("RGB", (W, H + BAR), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    font = _font()
    x = 0
    for idx, im in enumerate(imgs):
        label = "ORIG" if idx == 0 else f"C{idx}"
        color = (30, 30, 30) if idx == 0 else (10, 90, 200)
        draw.rectangle([x, 0, x + im.width, BAR], fill=(245, 245, 245))
        draw.text((x + 12, 8), f"{label}  {paths[idx].name[:34]}", fill=color, font=font)
        canvas.paste(im, (x, BAR))
        x += im.width + GAP
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    print("saved", out, canvas.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
