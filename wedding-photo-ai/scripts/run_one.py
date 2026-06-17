"""走 ChatGPT 网页 image2 出一张图（A 生成婚纱 / B 精修换背景 通用）：
   (可选开新对话/跳指定对话) → (可选上传图) → 填提示词 → (可选)发送 → 等出图 → 下载。

通道：Playwright + CDP 挂接已登录的独立配置 Edge。
  - 第一个参数填图片路径 = 上传该图（B 传客户原片；A 母版/每张传真人照当脸锚；逗号分隔可多图）。
  - 第一个参数填 none / - = 不上传，只填词发送（A 系列扩展、同对话续接用）。
  - 不带 --send = 只上传+填词+截图，便于先确认机制再消耗一次出图。

会话规则（最高优先）：
  默认 = 留在当前已打开的 chatgpt 对话里继续（自动选最近活跃页面）。
  --new = 导航 chatgpt.com/ 根开新对话（新系列/新人物第一张用）。
  --url <对话URL> = 跳到指定的已有对话里跑。
  ⚠️ 未经用户当次明确发话，不许自动跑图、不许自动重做。

运维：python run_one.py --probe = 对在线 ChatGPT 页做**活体 DOM 体检**（不发消息/不耗额度），
  校验输入框/上传/发送等关键选择器仍在；ChatGPT 改版时用它定位失效点（离线 selftest 覆盖不到）。
"""

from __future__ import annotations

import base64
import os
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

# Windows 控制台默认 GBK，打印中文/emoji 会崩；强制 utf-8。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CDP = "http://127.0.0.1:9222"
NEW_CHAT_URL = "https://chatgpt.com/"
ROOT = Path(__file__).resolve().parent.parent
# 产物不落 skill：默认走系统临时目录；c_batch 用 WBG_DEBUG_DIR + 传绝对 out 路径覆盖（out 绝对路径=直接写到那）。
_TMP = Path(tempfile.gettempdir()) / "wedding-photo-ai"
DEBUG_DIR = Path(os.environ.get("WBG_DEBUG_DIR") or (_TMP / "_debug"))
GEN_DIR = _TMP / "_generated"
DEBUG_DIR.mkdir(parents=True, exist_ok=True)
GEN_DIR.mkdir(parents=True, exist_ok=True)

# 计时参数（按当前模型行为调，全部 env 可覆盖）：慢速 UNC 大 plate 上传不够就调大 WBG_UPLOAD_WAIT。
UPLOAD_WAIT = int(os.environ.get("WBG_UPLOAD_WAIT", "8000"))     # 上传渲染兜底等待上限(ms)
MIN_WAIT = int(os.environ.get("WBG_MIN_WAIT", "30"))            # 发送后前 N 秒一律不取图(防误抓锚图/旧图)
POLL_DEADLINE = int(os.environ.get("WBG_POLL_DEADLINE", "600"))  # 轮询出图总上限(s)，image2 思考可达 3-5 分钟

IMG_ACCEPT = "input[type='file'][accept*='image']"
NO_IMG = {"none", "-", "--", "noimg"}

# ChatGPT 网页 DOM 选择器（单一真源）：OpenAI 改版只需改这一处。
# 离线 selftest 不碰浏览器、覆盖不到这些；用 `python run_one.py --probe` 对在线页做活体体检。
PROMPT_SEL = "#prompt-textarea"
SEND_SELS = [
    "button[data-testid='send-button']",
    "button[aria-label='Send prompt']",
    "button[aria-label*='Send']",
    "button[aria-label*='发送']",
    "#composer-submit-button",
]
STOP_SELS = "button[data-testid='stop-button'], button[aria-label*='Stop'], button[aria-label*='停止']"
# 发送前确认附件预览渲染数用：本地文件经 set_input_files 会先以 blob: 预览图渲染在 composer 里。
ATTACH_SELS = ["main form img[src^='blob:']", "img[src^='blob:']", "[data-testid*='attachment'] img"]

UPLOAD_EXTS = (".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".heic")


def _is_upload_alt(alt: str) -> bool:
    """上传附件的 alt 是文件名（如 ref.jpg）。"""
    return (alt or "").strip().lower().endswith(UPLOAD_EXTS)


def _looks_generated(alt: str) -> bool:
    """这张 estuary 图是不是 image2 的生成结果（而非上传的人物/plate）。
    生成图 alt 是一段非空描述文字：中文 UI＝「已生成图片…」、英文 UI＝「Generated image…」等；
    上传附件 alt＝文件名(.jpg/.png…) 或空串。判据＝**非空 且 不是文件名**，与界面语言无关
    （修早期只认中文「已生成图片」→ 英文界面永远抓不到、每次轮询超时 exit1 的硬依赖）。"""
    a = (alt or "").strip()
    return bool(a) and not _is_upload_alt(a)


def latest_result_src(page):
    """返回页面里最后一张**真正的生成图** src（estuary 内容图 + _looks_generated 的 alt）。
    上传的人物/plate（alt=文件名或空串）会被排除；不依赖 UI 语言（中/英界面都识别）。"""
    loc = page.locator("main img[alt]")
    n = loc.count()
    for i in range(n - 1, -1, -1):
        s = loc.nth(i).get_attribute("src")
        alt = loc.nth(i).get_attribute("alt") or ""
        if not s or s.startswith("data:") or "backend-api/estuary/content" not in s:
            continue
        if _looks_generated(alt):
            return s
    return None


def count_attachments(page):
    """数 composer 里已渲染的附件预览缩略图，返回 (最大命中数, 选择器|None)。
    选择器全程数到 0=无法确认（DOM/选择器变化），返回 (0, None)，调用方据此优雅降级、不硬卡。"""
    for sel in ATTACH_SELS:
        try:
            c = page.locator(sel).count()
        except Exception:
            c = 0
        if c:
            return c, sel
    return 0, None


def wait_attachments(page, expected, budget_ms):
    """轮询等附件预览渲染到 expected 张（替代裸等待）。返回 (best 命中数, 选择器|None)。
    跟踪 best：blob 预览上传完成后可能切成后端 URL 而消失，取过程中的峰值，避免漏判。"""
    waited, step, best, used = 0, 1000, 0, None
    while True:
        c, sel = count_attachments(page)
        if c > best:
            best, used = c, sel
        if best >= expected or waited >= budget_ms:
            return best, used
        page.wait_for_timeout(step)
        waited += step


def probe() -> int:
    """活体 DOM 体检（在线·不发消息·不出图·不耗额度）：连 CDP、找 chatgpt 页，校验关键选择器仍在。
    ChatGPT 改版后用它快速定位是输入框/上传/发送哪个失效（而不是盲目 exit1/exit2）。"""
    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(CDP, timeout=15000)
        except Exception as e:
            print(f"❌ 连不上调试通道 {CDP}：{str(e)[:80]}\n   先跑 scripts\\start_edge.ps1 起通道。")
            return 3
        ctx = browser.contexts[0]
        cg = [pg for pg in ctx.pages if "chatgpt.com" in (pg.url or "")]
        if not cg:
            print("❌ 没有打开的 chatgpt.com 页面（start_edge.ps1 会打开一个；或先登录）。")
            return 3
        page = cg[-1]
        page.bring_to_front()
        page.wait_for_timeout(1500)
        print("PAGE:", page.url)
        bad = []
        for label, sel in [("输入框", PROMPT_SEL), ("文件上传", IMG_ACCEPT)]:
            try:
                hit = page.locator(sel).count() > 0
            except Exception:
                hit = False
            print(f"  {'PASS' if hit else 'FAIL'}  {label}：{sel}")
            if not hit:
                bad.append(label)
        send_ok = False
        for sel in SEND_SELS:
            try:
                if page.locator(sel).count() > 0:
                    send_ok = True
                    print(f"  PASS  发送按钮：{sel}")
                    break
            except Exception:
                pass
        if not send_ok:
            print("  WARN  发送按钮：SEND_SELS 均未命中（未聚焦/空输入时可能本就不渲染，发送时有兜底回车）")
        if bad:
            print(f"❌ DOM 体检失败：{', '.join(bad)} 选择器失效——ChatGPT 可能改版，按 run_one.py 顶部选择器块更新。")
            return 3
        print("✅ DOM 体检通过：关键选择器仍在。")
        return 0


def stable_baseline(page, tries=12, interval=1500):
    """截 baseline 前等已有图片加载稳定，避免跳转对话后旧图没加载完
    就截成 None/旧值，导致轮询时把页面上已有的上一张图误当新结果抓。
    连续 3 次读到同一 src（含 None）视为稳定，返回该值。"""
    prev = object()
    same = 0
    last = None
    for _ in range(tries):
        cur = latest_result_src(page)
        last = cur
        if cur == prev:
            same += 1
            if same >= 2:  # 连续 3 次相同
                return cur
        else:
            same = 0
        prev = cur
        page.wait_for_timeout(interval)
    return last


def safe_shot(page, name):
    try:
        page.screenshot(path=str(DEBUG_DIR / name), timeout=8000)
        print("SHOT", name)
    except Exception as e:
        print("（截图跳过：", str(e)[:60], "）")


def main() -> int:
    if "--probe" in sys.argv:
        return probe()
    do_send = "--send" in sys.argv
    use_new = "--new" in sys.argv
    target_url = None
    if "--url" in sys.argv:
        i = sys.argv.index("--url")
        if i + 1 < len(sys.argv):
            target_url = sys.argv[i + 1]
    args = [a for a in sys.argv[1:] if not a.startswith("--") and a != target_url]
    img_arg = args[0]
    prompt = Path(args[1]).read_text(encoding="utf-8").strip()
    out_name = args[2] if len(args) > 2 else "out.png"
    do_upload = img_arg.strip().lower() not in NO_IMG
    # 支持一次传多张参考图：逗号分隔（如 "a.png,b.png"）
    img_files = [s.strip() for s in img_arg.split(",") if s.strip()] if do_upload else []
    missing = [f for f in img_files if not Path(f).exists()]
    if missing:
        print("❌ 找不到要上传的图片：", "; ".join(missing))
        return 3

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP, timeout=15000)
        ctx = browser.contexts[0]
        cg = [pg for pg in ctx.pages if "chatgpt.com" in (pg.url or "")]
        page = cg[-1] if cg else (ctx.pages[0] if ctx.pages else ctx.new_page())

        if target_url:
            print("跳到指定对话 → " + target_url)
            page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
        elif use_new:
            print("开新系列对话 → " + NEW_CHAT_URL)
            page.goto(NEW_CHAT_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
        else:
            print("留在当前对话继续 → " + (page.url or "?"))
            page.bring_to_front()
            page.wait_for_timeout(1500)

        # 截 baseline 前等已有图片加载稳定（修：--url 跳转对话后旧图未加载完
        # 就截 baseline → 把已有的上一张误当新结果抓）。
        baseline = stable_baseline(page)
        print("baseline(已稳定):", (baseline or "无")[:80])

        # 1) 上传图（B 传原片；A 母版/每张传脸锚；A 系列扩展传 none 跳过）
        if do_upload:
            page.locator(IMG_ACCEPT).first.set_input_files(img_files)
            print("已提交上传：", img_files)
            # 发送前校验：N 张附件都渲染出来再发。上传静默失败/慢 UNC 没传完就发 → 出成单图/文字图、白烧共用额度。
            exp = len(img_files)
            cnt, sel = wait_attachments(page, exp, UPLOAD_WAIT)
            if sel is None:
                print(f"  ⚠️ 未能确认附件渲染数（选择器/DOM 变化），按固定等待 {UPLOAD_WAIT}ms 兜底后发送")
                page.wait_for_timeout(UPLOAD_WAIT)
            elif cnt < exp:
                msg = (f"附件只渲染了 {cnt}/{exp} 张（上传未完成/静默失败；慢 UNC 可调大 WBG_UPLOAD_WAIT）。"
                       "双图缺一会出成单图/文字图、白烧共用额度。")
                if os.environ.get("WBG_STRICT_UPLOAD", "1") != "0":
                    print(f"❌ {msg} 已中止发送（exit3；设 WBG_STRICT_UPLOAD=0 可强行继续）。")
                    return 3
                print(f"  ⚠️ {msg} WBG_STRICT_UPLOAD=0，继续发送。")
            else:
                print(f"  ✅ 已确认 {cnt}/{exp} 张附件渲染（{sel}）")
        else:
            print("不上传图（系列扩展，靠对话上下文锁人）")

        # 2) 填提示词
        box = page.locator(PROMPT_SEL)
        box.click()
        box.fill(prompt)
        page.wait_for_timeout(1000)
        safe_shot(page, "before_send.png")

        if not do_send:
            print("未加 --send，停在发送前。确认无误后再带 --send 跑。")
            return 0

        # 3) 等上传完成并发送：优先点发送按钮（多套选择器，见顶部 SEND_SELS），再校验确实提交。
        #    教训：图还在上传时 box.press('Enter') 会被吞、不提交，所以改成等按钮可用再点。
        def find_send_btn():
            for sel in SEND_SELS:
                b = page.locator(sel).first
                try:
                    if b.count() and b.is_visible() and b.is_enabled():
                        return b
                except Exception:
                    pass
            return None

        sent = False
        for _ in range(40):  # 最多 ~60s 等上传完成 + 发送按钮可用
            btn = find_send_btn()
            if btn:
                try:
                    btn.click()
                    sent = True
                    break
                except Exception:
                    pass
            page.wait_for_timeout(1500)
        if not sent:
            box.click()
            box.press("Enter")  # 兜底
        # 校验确实提交：输入框清空 或 出现「停止生成」按钮
        page.wait_for_timeout(2500)
        confirmed = False
        for _ in range(8):
            stop = page.locator(STOP_SELS)
            try:
                if stop.count() and stop.first.is_visible():
                    confirmed = True
                    break
            except Exception:
                pass
            try:
                if (box.inner_text() or "").strip() == "":
                    confirmed = True
                    break
            except Exception:
                pass
            page.wait_for_timeout(1500)
        safe_shot(page, "after_submit.png")
        if not confirmed:
            print("⚠️ 发送未确认提交，停下诊断（看 before_send.png / after_submit.png）。")
            return 2
        print("已确认提交，等待出图…")

        # 4) 轮询等「不同于 baseline 的新图」稳定（image2 可能思考 3-5 分钟）
        #    保险：真生成都 >40s，前 MIN_WAIT 秒一律不取图，防止误抓刚上传的锚图/旧图。
        send_time = time.time()
        last_src = None
        stable = 0
        deadline = time.time() + POLL_DEADLINE
        result_src = None
        last_beat = 0.0
        last_state = None
        while time.time() < deadline:
            page.wait_for_timeout(6000)
            elapsed = int(time.time() - send_time)
            if elapsed < MIN_WAIT:
                continue  # 前 MIN_WAIT 秒不取图、也不刷屏
            src = latest_result_src(page)
            newimg = bool(src and "data:image" not in src and src != baseline)
            if newimg:
                stable = stable + 1 if src == last_src else 0
                last_src = src
                if stable >= 1:  # 连续两次同一 src 视为生成完成
                    result_src = src
                    break
            # 降噪（治"上下文爆炸"）：仅状态变化或每 ~60s 一次心跳才打，不再每 6s 刷一行等待噪声。
            state = (newimg, stable)
            if state != last_state or time.time() - last_beat >= 60:
                print(f"  …生成中 {elapsed}s newimg={'Y' if newimg else 'N'} stable={stable}")
                last_beat = time.time()
                last_state = state

        safe_shot(page, "after_send.png")
        if not result_src:
            print("⚠️ 超时未拿到稳定新图，看 after_send.png 诊断。")
            return 1

        # 5) 用页面已登录上下文把图片抓成 base64 存盘
        print("结果图 src:", result_src[:80])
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
            result_src,
        )
        op = Path(out_name)
        out_path = op if op.is_absolute() else (GEN_DIR / out_name)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(b64))
        print("✅ 已保存：", out_path)
    return 0


if __name__ == "__main__":
    # 退出码契约：0=成功 1=轮询超时(图可能已在页面,可 grab_last 补抓) 2=发送未确认(未耗额度,可重试)
    # 3=硬错误(通道断/文件缺/页面结构变)——绝不能当超时去补抓，否则会把旧图当新结果。
    try:
        rc = main()
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        print("❌ run_one 硬错误（通道断开/页面结构变化/文件问题），exit 3")
        rc = 3
    raise SystemExit(rc)
