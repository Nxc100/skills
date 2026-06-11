#!/usr/bin/env python3
"""
compare.py — 审核辅助：把"结果图 vs 原图"并排成一张对比图，便于逐项比对保真度。

用法:
    python3 compare.py RESULT ORIGINAL [-o out.png] [--faces] [--height 700]

默认: 两张图按相同高度横向并排（看景别/姿势/服装/整体光影是否一致）。
--faces: 若装了 opencv，自动检测两图中的人脸并按从左到右配对，输出"原图脸 vs 结果脸"
         的对比（看容貌是否漂移）；检测不到人脸时自动回退为整图并排。

依赖: Pillow（必需）; opencv-python（仅 --faces 需要，缺失则回退）。
不做任何放大/超分——只裁切与缩放展示。
"""
import argparse, glob, os, sys
from PIL import Image, ImageDraw, ImageFont


def load_font(size):
    for p in (glob.glob("/usr/share/fonts/opentype/noto/NotoSansCJK*.*")
              + glob.glob("/usr/share/fonts/**/*CJK*.*", recursive=True)
              + glob.glob("/usr/share/fonts/**/NotoSans*.*", recursive=True)):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


def fit_h(im, h):
    return im.resize((max(1, round(im.width * h / im.height)), h), Image.LANCZOS)


def label_row(draw, text, x, w, y, font, color):
    bb = draw.textbbox((0, 0), text, font=font)
    draw.text((x + (w - (bb[2] - bb[0])) // 2, y), text, fill=color, font=font)


def side_by_side(result, original, out, height):
    """整图并排：左=原图（标准），右=结果。"""
    O = fit_h(Image.open(original).convert("RGB"), height)
    R = fit_h(Image.open(result).convert("RGB"), height)
    font = load_font(30)
    pad, gap, lab = 22, 24, 46
    W = pad * 2 + O.width + gap + R.width
    H = pad * 2 + lab + height
    c = Image.new("RGB", (W, H), (248, 248, 248))
    d = ImageDraw.Draw(c)
    label_row(d, "原图（标准）", pad, O.width, pad + 6, font, (40, 40, 40))
    label_row(d, "结果", pad + O.width + gap, R.width, pad + 6, font, (180, 40, 40))
    c.paste(O, (pad, pad + lab))
    c.paste(R, (pad + O.width + gap, pad + lab))
    c.save(out)
    return out


def detect_faces(path):
    """返回按 x 排序的人脸框 [(x,y,w,h),...]；opencv 不可用则返回 None。"""
    try:
        import cv2
    except Exception:
        return None
    img = cv2.imread(path)
    if img is None:
        return None
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    casc = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    faces = cv2.CascadeClassifier(casc).detectMultiScale(gray, 1.1, 5, minSize=(60, 60))
    # 正脸检测器对侧脸常漏检——侧脸场景下可能为空，由调用方回退
    return sorted([tuple(map(int, f)) for f in faces], key=lambda b: b[0])


def crop_face(path, box, pad_ratio=0.6):
    im = Image.open(path).convert("RGB")
    x, y, w, h = box
    px, py = int(w * pad_ratio), int(h * pad_ratio)
    return im.crop((max(0, x - px), max(0, y - py),
                    min(im.width, x + w + px), min(im.height, y + h + py)))


def faces_compare(result, original, out, height):
    fo, fr = detect_faces(original), detect_faces(result)
    if not fo or not fr:
        print("[compare] 未检测到足够人脸（侧脸常漏检），回退为整图并排。", file=sys.stderr)
        return side_by_side(result, original, out, height)
    n = min(len(fo), len(fr))
    fh = height // 2
    rows = []
    for i in range(n):
        rows.append((fit_h(crop_face(original, fo[i]), fh),
                     fit_h(crop_face(result, fr[i]), fh)))
    font = load_font(28)
    pad, gap, lab, rowlab = 22, 22, 44, 130
    colw = max(max(a.width, b.width) for a, b in rows)
    W = pad * 2 + rowlab + colw * 2 + gap
    H = pad * 2 + lab + n * (fh + 16)
    c = Image.new("RGB", (W, H), (248, 248, 248))
    d = ImageDraw.Draw(c)
    label_row(d, "原图脸（标准）", rowlab, colw, pad + 6, font, (40, 40, 40))
    label_row(d, "结果脸", rowlab + colw + gap, colw, pad + 6, font, (180, 40, 40))
    y = pad + lab
    for i, (a, b) in enumerate(rows):
        d.text((pad, y + fh // 2 - 14), f"人物{i+1}", fill=(40, 40, 40), font=font)
        c.paste(a, (rowlab + (colw - a.width) // 2, y))
        c.paste(b, (rowlab + colw + gap + (colw - b.width) // 2, y))
        y += fh + 16
    c.save(out)
    return out


def main():
    ap = argparse.ArgumentParser(description="结果图 vs 原图 对比")
    ap.add_argument("result")
    ap.add_argument("original")
    ap.add_argument("-o", "--out", default="compare_out.png")
    ap.add_argument("--faces", action="store_true", help="检测并对比人脸（需 opencv）")
    ap.add_argument("--height", type=int, default=700)
    a = ap.parse_args()
    for p in (a.result, a.original):
        if not os.path.exists(p):
            sys.exit(f"找不到文件: {p}")
    out = (faces_compare if a.faces else side_by_side)(a.result, a.original, a.out, a.height)
    print(f"已保存对比图: {out}")


if __name__ == "__main__":
    main()
