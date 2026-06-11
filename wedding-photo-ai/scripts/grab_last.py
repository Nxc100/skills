"""从当前已打开的 ChatGPT 页面抓最后一张助手生成图存盘（不重新发送）。
用法：python grab_last.py <out_name>
适用：run_one.py 因思考超时没抓到，但图已在页面上时补抓。
"""
from __future__ import annotations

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
DEBUG_DIR = ROOT / "output" / "_debug"
GEN_DIR.mkdir(parents=True, exist_ok=True)
DEBUG_DIR.mkdir(parents=True, exist_ok=True)

def is_generated(src: str, alt: str) -> bool:
    if not src or src.startswith("data:") or "estuary" not in src:
        return False
    params = parse_qs(urlparse(src).query)
    return (
        params.get("p") == ["fsns"]
        or alt.startswith("已生成图片")
        or alt.lower().startswith("generated image")
    )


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
            alt = (loc.nth(i).get_attribute("alt") or "")
            if is_generated(src, alt):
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
        out_path = Path(out_name).expanduser()
        if not out_path.is_absolute():
            out_path = GEN_DIR / out_path
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(b64))
        print("OK saved:", out_path, out_path.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
