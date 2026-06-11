#!/usr/bin/env python3
"""index_library.py — 免模型给主题库建“画幅索引 + 缩略图”，供 agent 低成本选背景。

为什么免模型：背景选择的第一硬指标是【画幅一致】（铁律①），这只需图片尺寸，纯 PIL 即可，
零 API 成本、确定性强。agent 拿到按画幅分组的候选后，只需看少数缩略图就能定夺用光/色彩/场景，
不必把整库（如 108 张）都塞进上下文。分析/判断仍是 agent 的活，这里只做免模型的预处理。

产物（写进共享库、原子写、增量、全员复用）：
  <主题库>/_index.json    每张：file,w,h,ratio,aspect(w:h 近似),orientation
  <主题库>/_thumbs/<file>.jpg   长边 256 的缩略图（survey 用，省 token）

用法：
  python index_library.py --lib 步步生花素材-第二季        # 单库
  python index_library.py --all                            # 全部主题库
库根：环境变量 WBG_LIBRARY_ROOT 优先，否则 config.yaml 的 paths.libraries。
"""
import argparse
import json
import os
import sys
import tempfile
from fractions import Fraction

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import yaml
from PIL import Image

IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp")
THUMB_LONG = 256

_cfg_path = os.path.join(os.path.dirname(__file__), "..", "config.yaml")
CFG = yaml.safe_load(open(_cfg_path, encoding="utf-8")) if os.path.exists(_cfg_path) else {}
LIB_ROOT = os.environ.get("WBG_LIBRARY_ROOT") or CFG.get("paths", {}).get("libraries", ".")


def list_bgs(d):
    return sorted(n for n in os.listdir(d)
                  if not n.startswith(("_", ".")) and os.path.isfile(os.path.join(d, n))
                  and os.path.splitext(n)[1].lower() in IMG_EXTS)


def aspect_label(w, h):
    fr = Fraction(w, h).limit_denominator(16)
    return f"{fr.numerator}:{fr.denominator}"


def sig(d, n):
    st = os.stat(os.path.join(d, n))
    return [st.st_size, int(st.st_mtime)]


def atomic_write(path, data):
    dd = os.path.dirname(path) or "."
    os.makedirs(dd, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dd, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def index_one(theme):
    d = os.path.join(LIB_ROOT, theme)
    if not os.path.isdir(d):
        print(f"跳过(不存在)：{d}")
        return
    names = list_bgs(d)
    idxpath = os.path.join(d, "_index.json")
    thumbs = os.path.join(d, "_thumbs")
    os.makedirs(thumbs, exist_ok=True)

    old = {}
    if os.path.exists(idxpath):
        try:
            old = {e["file"]: e for e in json.load(open(idxpath, encoding="utf-8"))}
        except Exception:
            old = {}

    entries, n_new = [], 0
    for n in names:
        thumb = os.path.join(thumbs, n + ".jpg")
        if n in old and old[n].get("_sig") == sig(d, n) and os.path.exists(thumb):
            entries.append(old[n])
            continue
        n_new += 1
        with Image.open(os.path.join(d, n)) as im:
            w, h = im.size
            t = im.convert("RGB")
            scale = THUMB_LONG / max(w, h)
            if scale < 1:
                t = t.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
            t.save(thumb, quality=80)
        entries.append({"file": n, "w": w, "h": h, "ratio": round(w / h, 4),
                        "aspect": aspect_label(w, h),
                        "orientation": "landscape" if w >= h else "portrait",
                        "_sig": sig(d, n)})

    entries.sort(key=lambda e: (e["orientation"], e["ratio"], e["file"]))
    atomic_write(idxpath, entries)
    print(f"{theme}: 共 {len(entries)} 张，新处理 {n_new} 张 → {idxpath}")


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--lib", help="主题库名（库根下子文件夹）")
    g.add_argument("--all", action="store_true", help="所有主题库")
    a = ap.parse_args()

    if not os.path.isdir(LIB_ROOT):
        sys.exit(f"库根不存在：{LIB_ROOT}（检查 WBG_LIBRARY_ROOT / config / 共享盘挂载）")

    libs = (sorted(d for d in os.listdir(LIB_ROOT)
                   if os.path.isdir(os.path.join(LIB_ROOT, d)) and not d.startswith("_"))
            if a.all else [a.lib])
    print(f"库根：{LIB_ROOT}")
    for t in libs:
        index_one(t)


if __name__ == "__main__":
    main()
