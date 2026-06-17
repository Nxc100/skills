r"""拼「原图 + 候选」对比图，供按手册逐项 QC 打分。
用法： python qc_sheet.py <out.png> [--shot full|medium|close|closeup] [--subjects 1|2] <原图> <候选1> [候选2 ...]

两排布局（一张图看全：agent 只需 Read 这一张，不必再逐图/现写裁脸脚本）：
  上排：原图 + 各候选，统一高度，标 ORIG / C1..Cn。
  下排：同一批图的**脸部放大**——按景别裁取顶部头部带并放大对齐（脸漂是 QC 最高频判项，必须看清脸）。
标签用 ASCII，避免无中文字体环境乱码。"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

H = 1000          # 上排每张统一高度
GAP = 14          # 图间白缝
BAR = 46          # 标签条高度
GAP_ROW = 18      # 两排之间白缝
# 各景别"头部带"占原图高度的比例（裁顶部这一带做脸部放大）：景别越窄、脸占比越大、带越高。
FACE_BAND = {"full": 0.34, "medium": 0.46, "close": 0.62, "closeup": 0.95}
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


def _flag(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def main() -> int:
    shot = (_flag("--shot") or "full").lower()
    _consumed = set()
    for fl in ("--shot", "--subjects"):
        if fl in sys.argv:
            i = sys.argv.index(fl)
            _consumed.update({i, i + 1})
    pos = [a for k, a in enumerate(sys.argv) if k >= 1 and k not in _consumed and not a.startswith("--")]
    if len(pos) < 2:
        print(__doc__)
        return 2
    out = Path(pos[0])
    paths = [Path(p) for p in pos[1:]]
    for p in paths:
        if not p.exists():
            print("找不到：", p)
            return 2

    # 上排：统一高度
    imgs = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        w = max(1, int(im.width * H / im.height))
        imgs.append(im.resize((w, H)))
    cols = [i.width for i in imgs]
    W = sum(cols) + GAP * (len(imgs) - 1)

    # 下排：脸部放大——裁原图顶部"头部带"，缩放到与上排同列等宽 → 各列脸带高度统一为 H*band
    band = FACE_BAND.get(shot, 0.46)
    fh = max(1, int(H * band))
    faces = []
    for src_p, col_w in zip(paths, cols):
        im = Image.open(src_p).convert("RGB")
        crop = im.crop((0, 0, im.width, max(1, int(im.height * band))))
        faces.append(crop.resize((col_w, fh)))

    total_h = BAR + H + GAP_ROW + BAR + fh
    canvas = Image.new("RGB", (W, total_h), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    font = _font()
    # 上排
    x = 0
    for idx, im in enumerate(imgs):
        label = "ORIG" if idx == 0 else f"C{idx}"
        color = (30, 30, 30) if idx == 0 else (10, 90, 200)
        draw.rectangle([x, 0, x + im.width, BAR], fill=(245, 245, 245))
        draw.text((x + 12, 8), f"{label}  {paths[idx].name[:34]}", fill=color, font=font)
        canvas.paste(im, (x, BAR))
        x += im.width + GAP
    # 下排（脸部放大）
    face_bar_y = BAR + H + GAP_ROW
    face_y = face_bar_y + BAR
    x = 0
    for idx, fim in enumerate(faces):
        label = "FACE-ORIG" if idx == 0 else f"FACE-C{idx}"
        draw.rectangle([x, face_bar_y, x + fim.width, face_bar_y + BAR], fill=(250, 244, 235))
        draw.text((x + 12, face_bar_y + 8), f"{label}  [{shot}]", fill=(170, 70, 10), font=font)
        canvas.paste(fim, (x, face_y))
        x += fim.width + GAP
    out.parent.mkdir(parents=True, exist_ok=True)
    MAX_W = 2400  # 限长边：QC 图只供肉眼瞄脸/构图，不必巨幅；超宽整体缩，省读图 token
    if canvas.width > MAX_W:
        canvas = canvas.resize((MAX_W, max(1, round(canvas.height * MAX_W / canvas.width))), Image.LANCZOS)
    if out.suffix.lower() in (".jpg", ".jpeg"):
        canvas.save(out, "JPEG", quality=82, optimize=True)  # JPEG 比 PNG 体积小一个量级，QC 清晰度足够
    else:
        canvas.save(out)
    print("saved", out, canvas.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
