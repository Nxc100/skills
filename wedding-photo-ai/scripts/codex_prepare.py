"""Prepare one isolated Codex run for a wedding portrait."""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from match_scene import CATALOG, SHOTS, TONES, prepare

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "output" / "runs"
FINAL = ROOT / "output" / "final"


def slug(value: str) -> str:
    cleaned = re.sub(r"[^\w.-]+", "-", value, flags=re.UNICODE).strip("-_.")
    return cleaned or "image"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--shot", required=True, choices=SHOTS)
    parser.add_argument("--subjects", required=True, type=int, choices=[1, 2])
    parser.add_argument("--tone", default="natural", choices=TONES)
    parser.add_argument("--series", default="bbsh")
    parser.add_argument("--scene")
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--run-id")
    args = parser.parse_args()

    source = args.source.expanduser().resolve()
    if not source.is_file():
        print(f"ERROR: source image not found: {source}", file=sys.stderr)
        return 2

    try:
        result = prepare(
            shot=args.shot,
            tone=args.tone,
            subjects=args.subjects,
            catalog=args.catalog.resolve(),
            series=args.series,
            scene_id=args.scene,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    run_id = args.run_id or (
        datetime.now().strftime("%Y%m%d-%H%M%S")
        + "-"
        + slug(source.stem)
        + "-"
        + result["scene"]["id"]
    )
    run_dir = (RUNS / run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=False)
    prompt_path = run_dir / "prompt.md"
    metadata_path = run_dir / "run.json"
    prompt_path.write_text(result["prompt"], encoding="utf-8")

    final_dir = (FINAL / slug(source.stem)).resolve()
    final_name = f"{slug(source.stem)}_{result['scene']['id']}_{args.tone}_final.png"
    payload = {
        "run_id": run_id,
        "source": str(source),
        "shot": args.shot,
        "subjects": args.subjects,
        "tone": args.tone,
        "series": args.series,
        "scene_id": result["scene"]["id"],
        "scene_notes": result["scene"].get("notes", ""),
        "plate": result["plate"],
        "prompt": str(prompt_path),
        "run_dir": str(run_dir),
        "metadata": str(metadata_path),
        "round_1": str(run_dir / "round-01.png"),
        "suggested_final": str(final_dir / final_name),
        "ranked_scene_ids": result["ranked_scene_ids"],
    }
    metadata_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("RESULT_JSON=" + json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
