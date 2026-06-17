"""导航到指定对话 URL，抓取其中的真生成图并存盘。
用法： python grab_url.py <对话URL> <out_name>
"""
import base64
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
GEN_DIR = Path(tempfile.gettempdir()) / "wedding-photo-ai" / "_generated"  # 产物不落 skill
GEN_DIR.mkdir(parents=True, exist_ok=True)

# 上传附件 alt＝文件名或空串；生成图 alt＝非空描述文字（中文「已生成图片…」/英文「Generated image…」）。
UPLOAD_EXTS = (".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".heic")


def gen_src(page):
    loc = page.locator("main img[alt]")
    n = loc.count()
    for i in range(n - 1, -1, -1):
        s = loc.nth(i).get_attribute("src")
        alt = (loc.nth(i).get_attribute("alt") or "").strip()
        if not s or s.startswith("data:") or "backend-api/estuary/content" not in s:
            continue
        # 判据＝非空且不是文件名，与界面语言无关（不再硬依赖中文「已生成图片」）。
        if alt and not alt.lower().endswith(UPLOAD_EXTS):
            return s
    return None


def main():
    url = sys.argv[1]
    out_name = sys.argv[2]
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP, timeout=15000)
        ctx = browser.contexts[0]
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            # 重对话上图可能还没加载完；轮询到连续两次拿到同一张稳定生成图再抓（替代裸 6s 等待，防抢在加载完成前）。
            src, prev = None, object()
            for _ in range(20):
                page.wait_for_timeout(1500)
                cur = gen_src(page)
                if cur and cur == prev:
                    src = cur
                    break
                prev = cur
            src = src or gen_src(page)
            if not src:
                print("没找到生成图")
                return 1
            b64 = page.evaluate(
                """async (url) => { const r = await fetch(url); const b = await r.blob();
                    return await new Promise(res => { const fr = new FileReader();
                    fr.onload = () => res(fr.result.split(',')[1]); fr.readAsDataURL(b); }); }""",
                src,
            )
            op = Path(out_name)
            out = op if op.is_absolute() else (GEN_DIR / out_name)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(base64.b64decode(b64))
            print("已保存:", out)
        finally:
            page.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
