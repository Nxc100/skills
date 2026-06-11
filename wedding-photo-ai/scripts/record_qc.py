"""Write a complete pass/fail QC record for one generated round."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


REQUIRED_CHECKS = (
    "identity",
    "people",
    "pose",
    "clothing",
    "hands",
    "framing",
    "grounding",
    "lighting",
    "depth",
    "cleanliness",
    "quality",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_checks(raw: str) -> dict[str, str]:
    checks: dict[str, str] = {}
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        if "=" not in token:
            raise ValueError(f"invalid check entry: {token!r}")
        name, status = (part.strip().lower() for part in token.split("=", 1))
        if name not in REQUIRED_CHECKS:
            raise ValueError(f"unknown QC check: {name}")
        if status not in {"pass", "fail"}:
            raise ValueError(f"{name} must be pass or fail")
        if name in checks:
            raise ValueError(f"duplicate QC check: {name}")
        checks[name] = status

    missing = [name for name in REQUIRED_CHECKS if name not in checks]
    if missing:
        raise ValueError("missing QC checks: " + ", ".join(missing))
    return checks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--round", required=True, type=int)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--tone", required=True, choices=["natural", "warm", "overcast"])
    parser.add_argument("--checks", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    source = args.source.expanduser().resolve()
    result = args.result.expanduser().resolve()
    output = args.out.expanduser().resolve()
    if not source.is_file():
        print(f"ERROR: source not found: {source}", file=sys.stderr)
        return 2
    if not result.is_file():
        print(f"ERROR: generated result not found: {result}", file=sys.stderr)
        return 2
    if args.round < 1:
        print("ERROR: --round must be at least 1", file=sys.stderr)
        return 2

    try:
        checks = parse_checks(args.checks)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    failed = [name for name, status in checks.items() if status == "fail"]
    if failed and not args.notes.strip():
        print("ERROR: --notes is required when any QC check fails", file=sys.stderr)
        return 2

    with Image.open(result) as image:
        width, height = image.size

    report = {
        "schema": "wedding-photo-ai.qc.v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": str(source),
        "result": str(result),
        "result_sha256": sha256(result),
        "round": args.round,
        "scene": args.scene,
        "tone": args.tone,
        "width": width,
        "height": height,
        "checks": checks,
        "failed_checks": failed,
        "overall": "passed" if not failed else "failed",
        "notes": args.notes.strip(),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESULT_JSON=" + json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
