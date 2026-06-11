"""Copy a QC-passing native generated image to its final delivery path."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


REQUIRED_CHECKS = {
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
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("accepted", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--tone", required=True)
    parser.add_argument("--round", required=True, type=int)
    parser.add_argument("--qc-report", required=True, type=Path)
    args = parser.parse_args()

    accepted = args.accepted.expanduser().resolve()
    destination = args.destination.expanduser().resolve()
    source = args.source.expanduser().resolve()
    qc_report = args.qc_report.expanduser().resolve()
    if not accepted.is_file():
        print(f"ERROR: accepted result not found: {accepted}", file=sys.stderr)
        return 2
    if not source.is_file():
        print(f"ERROR: source not found: {source}", file=sys.stderr)
        return 2
    if not qc_report.is_file():
        print(f"ERROR: QC report not found: {qc_report}", file=sys.stderr)
        return 2

    try:
        qc = json.loads(qc_report.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: invalid QC report: {exc}", file=sys.stderr)
        return 2

    checks = qc.get("checks") or {}
    missing = sorted(REQUIRED_CHECKS - set(checks))
    failed = sorted(name for name in REQUIRED_CHECKS if checks.get(name) != "pass")
    mismatches = []
    if qc.get("overall") != "passed":
        mismatches.append("overall is not passed")
    if missing:
        mismatches.append("missing checks: " + ", ".join(missing))
    if failed:
        mismatches.append("non-passing checks: " + ", ".join(failed))
    if qc.get("result_sha256") != sha256(accepted):
        mismatches.append("result file hash does not match QC report")
    if Path(qc.get("source", "")).resolve() != source:
        mismatches.append("source does not match QC report")
    if qc.get("round") != args.round:
        mismatches.append("round does not match QC report")
    if qc.get("scene") != args.scene:
        mismatches.append("scene does not match QC report")
    if qc.get("tone") != args.tone:
        mismatches.append("tone does not match QC report")
    if mismatches:
        print("ERROR: delivery blocked: " + "; ".join(mismatches), file=sys.stderr)
        return 2

    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(accepted, destination)
    with Image.open(destination) as image:
        width, height = image.size

    manifest = {
        "source": str(source),
        "accepted_round": args.round,
        "accepted_file": str(accepted),
        "final_file": str(destination),
        "scene": args.scene,
        "tone": args.tone,
        "qc": "passed",
        "qc_report": str(qc_report),
        "width": width,
        "height": height,
        "resampled": False,
    }
    manifest_path = destination.with_suffix(".json")
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("RESULT_JSON=" + json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
