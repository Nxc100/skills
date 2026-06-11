"""只读小工具：按对话ID短号在 ChatGPT 对话列表里找完整 URL。
用法： python find_convo.py 6a22604d
读侧栏 a[href^="/c/"]（不发消息、不出图）。"""
from __future__ import annotations
import sys
from playwright.sync_api import sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CDP = "http://127.0.0.1:9222"
prefix = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp(CDP, timeout=15000)
    ctx = browser.contexts[0]
    cg = [pg for pg in ctx.pages if "chatgpt.com" in (pg.url or "")]
    page = cg[-1] if cg else (ctx.pages[0] if ctx.pages else ctx.new_page())
    if "chatgpt.com" not in (page.url or ""):
        page.goto("https://chatgpt.com/", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)

    # 确保侧栏加载：滚动历史区域让更多对话渲染出来
    page.wait_for_timeout(2000)
    data = page.evaluate(
        """async () => {
            const nav = document.querySelector('nav');
            if (nav) { for (let k=0;k<6;k++){ nav.scrollTop = nav.scrollHeight; await new Promise(r=>setTimeout(r,400)); } }
            const seen = {};
            const out = [];
            for (const a of document.querySelectorAll('a[href^="/c/"]')) {
                const m = a.getAttribute('href').match(/\\/c\\/([0-9a-f-]+)/i);
                if (!m) continue;
                const id = m[1];
                if (seen[id]) continue; seen[id] = 1;
                out.push({id, title: (a.textContent||'').trim().slice(0,40)});
            }
            return {items: out};
        }"""
    )
    if isinstance(data, dict) and data.get("error"):
        print("拉对话列表失败 HTTP", data["error"])
        raise SystemExit(1)
    items = data.get("items", [])
    print(f"共 {len(items)} 个对话")
    hits = [it for it in items if str(it["id"]).lower().startswith(prefix)] if prefix else []
    if hits:
        for it in hits:
            print("命中 →", it["title"])
            print("URL  →", f"https://chatgpt.com/c/{it['id']}")
    else:
        print(f"没找到以 {prefix} 开头的对话。列出最近 15 个供核对：")
        for it in items[:15]:
            print(f"  {it['id'][:8]}  {it['title']}")
