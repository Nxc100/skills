"""导航到指定对话 URL，抓取其中的真生成图并存盘。
用法： python grab_url.py <对话URL> <out_name>
"""
import base64
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from playwright.sync_api import sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CDP = "http://127.0.0.1:9222"
ROOT = Path(__file__).resolve().parent.parent
GEN_DIR = ROOT / "output" / "generated"


def gen_src(page):
    loc = page.locator("main img[alt]")
    n = loc.count()
    for i in range(n - 1, -1, -1):
        s = loc.nth(i).get_attribute("src")
        alt = loc.nth(i).get_attribute("alt") or ""
        if not s or s.startswith("data:") or "estuary" not in s:
            continue
        params = parse_qs(urlparse(s).query)
        if (
            params.get("p") == ["fsns"]
            or alt.startswith("已生成图片")
            or alt.lower().startswith("generated image")
        ):
            return s
    return None


def main():
    url = sys.argv[1]
    out_name = sys.argv[2]
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP, timeout=15000)
        ctx = browser.contexts[0]
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)
        src = gen_src(page)
        if not src:
            print("没找到生成图")
            return 1
        b64 = page.evaluate(
            """async (url) => { const r = await fetch(url); const b = await r.blob();
                return await new Promise(res => { const fr = new FileReader();
                fr.onload = () => res(fr.result.split(',')[1]); fr.readAsDataURL(b); }); }""",
            src,
        )
        out = GEN_DIR / out_name
        out.write_bytes(base64.b64decode(b64))
        print("已保存:", out)
        page.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
