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

    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from match_scene import SHOTS, TONES, load_catalog, prepare

        scenes = load_catalog()
        enabled = [scene for scene in scenes if scene.get("enabled", True) is not False]
        disabled = [scene for scene in scenes if scene.get("enabled", True) is False]
        print(f"OK catalog: {len(enabled)} enabled, {len(disabled)} disabled")
        for shot in SHOTS:
            for tone in TONES:
                prepare(
                    shot=shot,
                    tone=tone,
                    subjects=2,
                    series="bbsh",
                )
        print("OK prompt assembly: all shot/tone combinations")
    except Exception as exc:
        print(f"FAIL catalog/template validation: {exc}")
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
