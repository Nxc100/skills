"""Drive the logged-in ChatGPT website to generate and download one image.

Examples:
  python run_one.py "person.jpg,plate.jpg" prompt.md out.png --new --send
  python run_one.py none fix.md out.png --send

Without --send, the script uploads/fills the composer, writes a debug screenshot,
and stops before submission.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Page, sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CDP = "http://127.0.0.1:9222"
CHATGPT = "https://chatgpt.com/"
ROOT = Path(__file__).resolve().parent.parent
DEBUG_DIR = ROOT / "output" / "_debug"
GEN_DIR = ROOT / "output" / "generated"
DEBUG_DIR.mkdir(parents=True, exist_ok=True)
GEN_DIR.mkdir(parents=True, exist_ok=True)

NO_IMAGE = {"none", "-", "--", "noimg"}
IMAGE_INPUT = "input[type='file'][accept*='image']"


def is_generated_url(src: str | None) -> bool:
    if not src or src.startswith("data:") or "estuary" not in src:
        return False
    parsed = urlparse(src)
    params = parse_qs(parsed.query)
    if params.get("p") == ["fsns"]:
        return True
    return "backend-api/estuary/content" in src and "fn" not in params


def generated_sources(page: Page) -> list[str]:
    values = page.locator("main img").evaluate_all(
        """imgs => imgs.map(img => ({src: img.src || '', alt: img.alt || ''}))"""
    )
    sources: list[str] = []
    seen: set[str] = set()
    for item in values:
        src = item.get("src", "")
        alt = item.get("alt", "")
        if not is_generated_url(src):
            continue
        # p=fsns is authoritative. The alt check is only a fallback for older URLs.
        if "p=fsns" not in src and not (
            alt.startswith("已生成图片") or alt.lower().startswith("generated image")
        ):
            continue
        if src not in seen:
            seen.add(src)
            sources.append(src)
    return sources


def latest_generated_source(page: Page) -> str | None:
    sources = generated_sources(page)
    return sources[-1] if sources else None


def stable_baseline(page: Page, tries: int = 10, interval_ms: int = 1200) -> str | None:
    previous: str | None | object = object()
    same = 0
    current = None
    for _ in range(tries):
        current = latest_generated_source(page)
        if current == previous:
            same += 1
            if same >= 2:
                return current
        else:
            same = 0
        previous = current
        page.wait_for_timeout(interval_ms)
    return current


def screenshot(page: Page, name: str) -> Path | None:
    path = DEBUG_DIR / name
    try:
        page.screenshot(path=str(path), timeout=10000)
        return path
    except Exception as exc:
        print(f"WARN screenshot failed: {str(exc)[:100]}")
        return None


def resolve_output(value: str) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return GEN_DIR / path


def find_send_button(page: Page):
    selectors = [
        "button[data-testid='send-button']",
        "#composer-submit-button",
        "button[aria-label='Send prompt']",
        "button[aria-label*='Send']",
        "button[aria-label*='发送']",
    ]
    for selector in selectors:
        button = page.locator(selector).first
        try:
            if button.count() and button.is_visible() and button.is_enabled():
                return button
        except Exception:
            continue
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", help="Comma-separated image paths, or none")
    parser.add_argument("prompt", type=Path)
    parser.add_argument("output")
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--new", action="store_true")
    parser.add_argument("--url")
    parser.add_argument("--timeout", type=int, default=420)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    prompt_path = args.prompt.expanduser().resolve()
    if not prompt_path.is_file():
        print(f"ERROR: prompt file not found: {prompt_path}", file=sys.stderr)
        return 2
    prompt = prompt_path.read_text(encoding="utf-8").strip()
    output = resolve_output(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    upload = args.images.strip().lower() not in NO_IMAGE
    image_paths: list[str] = []
    if upload:
        for raw in args.images.split(","):
            path = Path(raw.strip()).expanduser().resolve()
            if not path.is_file():
                print(f"ERROR: upload image not found: {path}", file=sys.stderr)
                return 2
            image_paths.append(str(path))

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(CDP, timeout=15000)
        except Exception as exc:
            print(f"ERROR: cannot connect to Edge CDP at {CDP}: {exc}", file=sys.stderr)
            return 3

        if not browser.contexts:
            print("ERROR: Edge has no browser context", file=sys.stderr)
            return 3
        context = browser.contexts[0]
        chat_pages = [page for page in context.pages if "chatgpt.com" in (page.url or "")]
        page = chat_pages[-1] if chat_pages else context.new_page()

        target = args.url or (CHATGPT if args.new else None)
        if target:
            page.goto(target, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
        else:
            page.bring_to_front()
            page.wait_for_timeout(1200)

        # A generated-image lightbox can leave a duplicate prompt textarea open.
        # Close it and target the main thread composer for correction rounds.
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

        baseline = stable_baseline(page)
        print("BASELINE:", (baseline or "none")[:100])

        if upload:
            file_input = page.locator(IMAGE_INPUT).first
            file_input.set_input_files(image_paths)
            print("UPLOADED:", image_paths)
            page.wait_for_timeout(8000)

        composer = page.locator("#thread-bottom #prompt-textarea").last
        if composer.count() == 0:
            composer = page.locator("#prompt-textarea:visible").last
        composer.wait_for(state="visible", timeout=30000)
        composer.click()
        composer.fill(prompt)
        page.wait_for_timeout(800)
        before = screenshot(page, "before_send.png")

        if not args.send:
            payload = {
                "sent": False,
                "output": None,
                "debug": str(before) if before else None,
                "page_url": page.url,
            }
            if args.json:
                print("RESULT_JSON=" + json.dumps(payload, ensure_ascii=False))
            else:
                print("DRY_RUN: composer filled; prompt not sent")
            return 0

        sent = False
        for _ in range(45):
            button = find_send_button(page)
            if button:
                try:
                    button.click()
                    sent = True
                    break
                except Exception:
                    pass
            page.wait_for_timeout(1200)
        if not sent:
            composer.click()
            composer.press("Enter")

        page.wait_for_timeout(2200)
        confirmed = False
        for _ in range(10):
            try:
                text = (composer.inner_text() or "").strip()
                stop = page.locator(
                    "button[data-testid='stop-button'],"
                    "button[aria-label*='Stop'],"
                    "button[aria-label*='停止']"
                ).first
                if not text or (stop.count() and stop.is_visible()):
                    confirmed = True
                    break
            except Exception:
                pass
            page.wait_for_timeout(1200)
        after_submit = screenshot(page, "after_submit.png")
        if not confirmed:
            print("ERROR: send was not confirmed", file=sys.stderr)
            return 4

        send_time = time.time()
        last_source = None
        stable = 0
        result_source = None
        deadline = send_time + max(60, args.timeout)
        while time.time() < deadline:
            page.wait_for_timeout(5000)
            source = latest_generated_source(page)
            if source and source != baseline:
                if source == last_source:
                    stable += 1
                else:
                    stable = 0
                last_source = source
                if stable >= 1 and time.time() - send_time >= 25:
                    result_source = source
                    break
            print(
                f"WAIT new={'Y' if source and source != baseline else 'N'} "
                f"stable={stable}"
            )

        after_send = screenshot(page, "after_send.png")
        if not result_source:
            print("ERROR: timed out waiting for a stable generated image", file=sys.stderr)
            return 5

        encoded = page.evaluate(
            """async url => {
                const response = await fetch(url);
                if (!response.ok) throw new Error(`HTTP ${response.status}`);
                const blob = await response.blob();
                return await new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload = () => resolve(reader.result.split(',')[1]);
                    reader.onerror = reject;
                    reader.readAsDataURL(blob);
                });
            }""",
            result_source,
        )
        output.write_bytes(base64.b64decode(encoded))
        payload = {
            "sent": True,
            "output": str(output),
            "bytes": output.stat().st_size,
            "page_url": page.url,
            "source_url": result_source,
            "debug_before": str(before) if before else None,
            "debug_submit": str(after_submit) if after_submit else None,
            "debug_result": str(after_send) if after_send else None,
        }
        if args.json:
            print("RESULT_JSON=" + json.dumps(payload, ensure_ascii=False))
        else:
            print("SAVED:", output)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
