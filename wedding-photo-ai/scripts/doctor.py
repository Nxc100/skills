"""Validate the local runtime, catalog, templates, and Edge CDP endpoint."""
from __future__ import annotations

import json
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent


def check_import(name: str) -> tuple[bool, str]:
    try:
        module = __import__(name)
        version = getattr(module, "__version__", "installed")
        return True, str(version)
    except Exception as exc:
        return False, str(exc)


def main() -> int:
    failures: list[str] = []
    warnings: list[str] = []

    for module_name in ("PIL", "playwright"):
        ok, detail = check_import(module_name)
        print(f"{'OK' if ok else 'FAIL'} import {module_name}: {detail}")
        if not ok:
            failures.append(f"missing Python dependency: {module_name}")

    edge_paths = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    edge = next((path for path in edge_paths if path.is_file()), None)
    print(f"{'OK' if edge else 'FAIL'} Edge executable: {edge or 'not found'}")
    if not edge:
        failures.append("Microsoft Edge executable not found")

    try:
        with urllib.request.urlopen(
            "http://127.0.0.1:9222/json/version",
            timeout=3,
        ) as response:
            version = json.loads(response.read().decode("utf-8"))
        print(f"OK CDP 9222: {version.get('Browser', 'unknown browser')}")
    except (OSError, ValueError, urllib.error.URLError, socket.timeout) as exc:
        print(f"WARN CDP 9222: unavailable ({exc})")
        warnings.append("run scripts/start_edge.ps1 before generation")

    # catalog + 共享库可达性 + plate 解析（场景素材已外置到共享库）
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import subprocess

        import scene_lib

        cat = json.loads((ROOT / "scenes" / "catalog.json").read_text(encoding="utf-8"))
        items = cat.get("scenes", cat if isinstance(cat, list) else [])
        lib_root = scene_lib.library_root()
        theme = scene_lib.theme()
        theme_dir = Path(lib_root) / theme
        lib_ok = theme_dir.is_dir()
        print(f"{'OK' if lib_ok else 'FAIL'} 共享库: {theme_dir}")
        if not lib_ok:
            failures.append(f"共享素材库不可达: {theme_dir}（检查 UNC/共享盘/WBG_LIBRARY_ROOT）")

        miss = [it.get("id") for it in items if not scene_lib.resolve_plate(it).exists()]
        if miss:
            print(f"FAIL plate 解析: {len(items) - len(miss)}/{len(items)} 命中，缺 {miss[:5]}{'…' if len(miss) > 5 else ''}")
            failures.append(f"{len(miss)} 个场景 plate 在共享库解析不到")
        else:
            print(f"OK catalog: {len(items)} 个场景，plate 全部命中共享库")

        # 提示词装配（用当前 match_scene CLI，避免依赖内部符号）
        combos, asm_fail = [("full", "自然"), ("medium", "暖"), ("closeup", "冷")], []
        for shot, key in combos:
            r = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "match_scene.py"),
                 "--ref", "--shot", shot, "--key", key, "--subjects", "2", "--series", "bbsh"],
                capture_output=True, text=True)
            if r.returncode != 0:
                asm_fail.append(f"{shot}/{key}: {(r.stderr or '').strip()[:120]}")
        if asm_fail:
            print(f"FAIL 提示词装配: {asm_fail}")
            failures.append("提示词装配失败: " + "; ".join(asm_fail))
        else:
            print(f"OK 提示词装配: {len(combos)} 组 shot/调 双图均通过")
    except Exception as exc:
        print(f"FAIL catalog/库校验: {exc}")
        failures.append(str(exc))

    status = {
        "ok": not failures,
        "failures": failures,
        "warnings": warnings,
    }
    print("RESULT_JSON=" + json.dumps(status, ensure_ascii=False))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
