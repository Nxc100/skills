"""从当前已打开的 ChatGPT 页面抓最后一张助手生成图存盘（不重新发送）。
用法：python grab_last.py <out_name>
适用：run_one.py 因思考超时没抓到，但图已在页面上时补抓。
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CDP = "http://127.0.0.1:9222"
ROOT = Path(__file__).resolve().parent.parent
# 产物不落 skill：默认临时目录；c_batch 传绝对 out 路径=直接写到那，WBG_DEBUG_DIR 指定截图位置。
_TMP = Path(tempfile.gettempdir()) / "wedding-photo-ai"
GEN_DIR = _TMP / "_generated"
DEBUG_DIR = Path(os.environ.get("WBG_DEBUG_DIR") or (_TMP / "_debug"))
GEN_DIR.mkdir(parents=True, exist_ok=True)
DEBUG_DIR.mkdir(parents=True, exist_ok=True)

# 上传原图的 alt 是文件名或空串；生成图 alt 是非空描述文字（中文「已生成图片…」/英文「Generated image…」）。
# 判据＝非空且不是文件名，与界面语言无关——必须排除上传原图（文件名/空 alt）。
UPLOAD_EXTS = (".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".heic")


def main() -> int:
    out_name = sys.argv[1] if len(sys.argv) > 1 else "grabbed.png"
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP, timeout=15000)
        ctx = browser.contexts[0]
        pages = [pg for pg in ctx.pages if "chatgpt.com" in (pg.url or "")]
        page = pages[-1] if pages else ctx.pages[-1]
        print("PAGE:", page.url)

        loc = page.locator("main img[alt]")
        n = loc.count()
        print(f"  main img[alt] -> {n}")
        chosen = None
        for i in range(n - 1, -1, -1):
            src = loc.nth(i).get_attribute("src")
            alt = (loc.nth(i).get_attribute("alt") or "").strip()
            if not src or src.startswith("data:") or "backend-api/estuary/content" not in src:
                continue
            # 生成图 alt＝非空描述文字（中/英 UI 都行）；上传附件 alt＝文件名或空串，排除之。
            if alt and not alt.lower().endswith(UPLOAD_EXTS):
                chosen = src
                break
        if chosen:
            print("  CHOSEN:", chosen[:90])

        try:
            page.screenshot(path=str(DEBUG_DIR / "grab_diag.png"))
        except Exception:
            pass
        if not chosen:
            print("⚠️ 没找到可下载的图，看 grab_diag.png")
            return 1

        b64 = page.evaluate(
            """async (url) => {
                const r = await fetch(url);
                const b = await r.blob();
                return await new Promise(res => {
                    const fr = new FileReader();
                    fr.onload = () => res(fr.result.split(',')[1]);
                    fr.readAsDataURL(b);
                });
            }""",
            chosen,
        )
        op = Path(out_name)
        out_path = op if op.is_absolute() else (GEN_DIR / out_name)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(b64))
        print("OK saved:", out_path, out_path.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
