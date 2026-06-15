"""只读诊断：连 CDP 截当前 chatgpt 页面，看 composer 被什么挡住。不发送、不改任何状态。"""
from playwright.sync_api import sync_playwright
from pathlib import Path

CDP = "http://127.0.0.1:9222"
OUT = Path(__file__).resolve().parent.parent / "output" / "_debug" / "diag_state.png"
OUT.parent.mkdir(parents=True, exist_ok=True)

with sync_playwright() as p:
    b = p.chromium.connect_over_cdp(CDP, timeout=15000)
    ctx = b.contexts[0]
    cg = [pg for pg in ctx.pages if "chatgpt.com" in (pg.url or "")]
    page = cg[-1] if cg else ctx.pages[0]
    print("URL:", page.url)
    page.screenshot(path=str(OUT))
    print("shot:", OUT)
    # 探测可能的遮挡/弹窗元素
    for sel in [
        "[data-voice-floating-orb-focus-background]",
        "button[aria-label*='Voice']", "button[aria-label*='语音']",
        "[role='dialog']", "button[aria-label*='Close']", "button[aria-label*='关闭']",
    ]:
        try:
            loc = page.locator(sel)
            print(f"  {sel}: count={loc.count()} visible={loc.first.is_visible() if loc.count() else False}")
        except Exception as e:
            print(f"  {sel}: err {e}")
