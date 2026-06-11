"""Select a compatible scene plate and assemble a wedding composite prompt.

The default path is dual-image composition: source portrait + real scene plate.
Legacy --ref remains accepted as a no-op. Use --text-only only for the older
single-image prompt template.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_REF = ROOT / "templates" / "人物入景_双图暖金版.md"
TEMPLATE_TEXT = ROOT / "templates" / "人物入景_通用块与模板.md"
CATALOG = ROOT / "scenes" / "catalog.json"
SCENES_DIR = ROOT / "scenes"
SHOTS = ("full", "medium", "close", "closeup")
TONES = ("natural", "warm", "overcast")

ALIASES = {
    "golden": "warm",
    "暖": "warm",
    "cool": "overcast",
    "冷": "overcast",
    "自然": "natural",
    "写实": "natural",
    "原色": "natural",
    "real": "natural",
}


def normalize_tone(value: str) -> str:
    tone = ALIASES.get(value, value)
    if tone not in TONES:
        raise ValueError(f"tone must be one of {TONES}, got {value!r}")
    return tone


def section(text: str, tag: str, src: str = "template") -> str:
    match = re.search(
        rf"==={re.escape(tag)}===\s*\n(.*?)\n===/{re.escape(tag)}===",
        text,
        re.S,
    )
    if not match:
        raise ValueError(f"{src} is missing block ==={tag}===")
    return match.group(1).strip()


def load_shots(text: str) -> dict[str, dict[str, str]]:
    shots: dict[str, dict[str, str]] = {}
    for raw in section(text, "SHOTS").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) >= 6:
            shots[parts[0]] = {
                "name": parts[1],
                "aspect": parts[2],
                "visible": parts[3],
                "dof": parts[4],
                "placement": parts[5],
            }
    return shots


def load_catalog(path: Path = CATALOG) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = data.get("scenes", data if isinstance(data, list) else [])
    if not isinstance(scenes, list):
        raise ValueError(f"invalid scene catalog: {path}")
    return scenes


def is_enabled(scene: dict) -> bool:
    return scene.get("enabled", True) is not False


def scene_path(scene: dict) -> Path:
    return SCENES_DIR / scene.get("file", f"{scene.get('id')}.jpg")


def _composition_rank(shot: str, scene: dict) -> int:
    composition = scene.get("composition")
    has_path = bool(scene.get("has_foreground_path"))
    if shot == "full":
        if has_path and composition in {"long_path_Scurve", "straight_path"}:
            return 0
        if has_path:
            return 1
        return 5
    if shot == "medium":
        return {"scattered_petals": 0, "dense_field": 1}.get(composition, 4)
    if shot == "close":
        return {"dense_field": 0, "scattered_petals": 1}.get(composition, 4)
    return 0 if composition == "dense_field" else 4


def _light_rank(tone: str, scene: dict) -> int:
    light = scene.get("light", "neutral")
    order = {
        "natural": {"neutral": 0, "overcast_cool": 1, "warm_golden": 4},
        "warm": {"warm_golden": 0, "neutral": 1, "overcast_cool": 3},
        "overcast": {"overcast_cool": 0, "neutral": 1, "warm_golden": 4},
    }
    return order[tone].get(light, 2)


def rank_scenes(
    scenes: list[dict],
    shot: str,
    tone: str,
    series: str | None = None,
    avoid: set[str] | None = None,
) -> list[dict]:
    avoid = avoid or set()
    candidates = [
        scene
        for scene in scenes
        if is_enabled(scene)
        and shot in scene.get("fits_shot", [])
        and (not series or scene.get("series") == series)
        and scene.get("id") not in avoid
        and scene_path(scene).is_file()
    ]
    return sorted(
        candidates,
        key=lambda scene: (
            _composition_rank(shot, scene),
            _light_rank(tone, scene),
            int(scene.get("priority", 100)),
            str(scene.get("id", "")),
        ),
    )


def choose_scene(
    scenes: list[dict],
    shot: str,
    tone: str,
    series: str | None = None,
    scene_id: str | None = None,
    avoid: set[str] | None = None,
) -> tuple[dict, list[dict]]:
    ranked = rank_scenes(scenes, shot, tone, series, avoid)
    if scene_id:
        scene = next((item for item in scenes if item.get("id") == scene_id), None)
        if not scene:
            raise ValueError(f"scene id not found: {scene_id}")
        if not is_enabled(scene):
            reason = scene.get("disabled_reason", "disabled")
            raise ValueError(f"scene {scene_id} is disabled: {reason}")
        if series and scene.get("series") != series:
            raise ValueError(f"scene {scene_id} is not in series {series}")
        if shot not in scene.get("fits_shot", []):
            raise ValueError(
                f"scene {scene_id} does not support shot {shot}; "
                f"supported={scene.get('fits_shot', [])}"
            )
        if not scene_path(scene).is_file():
            raise ValueError(f"scene plate is missing: {scene_path(scene)}")
        return scene, ranked
    if not ranked:
        raise ValueError(
            f"no enabled scene matches shot={shot}, tone={tone}, series={series or '*'}"
        )
    return ranked[0], ranked


def assemble_prompt(
    shot: str,
    tone: str,
    subjects: int,
    scene: dict,
    *,
    text_only: bool = False,
) -> str:
    template_path = TEMPLATE_TEXT if text_only else TEMPLATE_REF
    template = template_path.read_text(encoding="utf-8")
    skeleton = section(template, "SKELETON", template_path.name)
    key_block = section(template, f"KEY:{tone}", template_path.name)
    shot_data = load_shots(template).get(shot)
    if not shot_data:
        raise ValueError(f"{template_path.name} has no SHOTS entry for {shot}")

    prompt = (
        skeleton.replace("{SHOT_NAME}", shot_data["name"])
        .replace("{ASPECT}", shot_data["aspect"])
        .replace("{VISIBLE_RANGE}", shot_data["visible"])
        .replace("{DOF_CLAUSE}", shot_data["dof"])
        .replace("{PLACEMENT_CLAUSE}", shot_data["placement"])
        .replace("{SCENE_COMP}", (scene.get("comp_prompt") or "").strip())
        .replace("{KEY_BLOCK}", key_block)
    )

    if not text_only:
        prompt = (
            prompt.replace(
                "{SUBJECTS_DESC}",
                section(template, f"SUBJDESC:{subjects}", template_path.name),
            )
            .replace(
                "{SUBJECTS_NOUN}",
                section(template, f"SUBJNOUN:{subjects}", template_path.name),
            )
            .replace(
                "{SUBJECTS_BLOCK}",
                section(template, f"SUBJBLOCK:{subjects}", template_path.name),
            )
        )
    return prompt


def prepare(
    *,
    shot: str,
    tone: str,
    subjects: int,
    catalog: Path = CATALOG,
    series: str | None = None,
    scene_id: str | None = None,
    avoid: set[str] | None = None,
    text_only: bool = False,
) -> dict:
    tone = normalize_tone(tone)
    scenes = load_catalog(catalog)
    chosen, ranked = choose_scene(
        scenes,
        shot=shot,
        tone=tone,
        series=series,
        scene_id=scene_id,
        avoid=avoid,
    )
    prompt = assemble_prompt(
        shot=shot,
        tone=tone,
        subjects=subjects,
        scene=chosen,
        text_only=text_only,
    )
    return {
        "shot": shot,
        "tone": tone,
        "subjects": subjects,
        "scene": chosen,
        "plate": str(scene_path(chosen).resolve()),
        "prompt": prompt,
        "ranked_scene_ids": [item.get("id") for item in ranked],
        "text_only": text_only,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shot", required=True, choices=SHOTS)
    parser.add_argument(
        "--key",
        "--tone",
        dest="tone",
        default="natural",
        choices=[*TONES, *ALIASES],
    )
    parser.add_argument("--subjects", type=int, choices=[1, 2], default=2)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--series")
    parser.add_argument("--scene")
    parser.add_argument("--avoid", action="append", default=[])
    parser.add_argument("--n", type=int, default=5)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--rank-only", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--text-only", action="store_true")
    parser.add_argument(
        "--ref",
        action="store_true",
        help="Deprecated compatibility flag; dual-image mode is now the default.",
    )
    args = parser.parse_args()

    try:
        result = prepare(
            shot=args.shot,
            tone=args.tone,
            subjects=args.subjects,
            catalog=args.catalog,
            series=args.series,
            scene_id=args.scene,
            avoid=set(args.avoid),
            text_only=args.text_only,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.rank_only:
        for scene_id in result["ranked_scene_ids"]:
            print(scene_id)
        return 0

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(result["prompt"], encoding="utf-8")

    payload = {
        "shot": result["shot"],
        "tone": result["tone"],
        "subjects": result["subjects"],
        "scene_id": result["scene"]["id"],
        "scene_notes": result["scene"].get("notes", ""),
        "plate": result["plate"],
        "prompt_path": str(args.out.resolve()) if args.out else None,
        "ranked_scene_ids": result["ranked_scene_ids"][: args.n],
    }
    if args.json:
        print("RESULT_JSON=" + json.dumps(payload, ensure_ascii=False))
    else:
        print(
            f"shot={payload['shot']} tone={payload['tone']} "
            f"scene={payload['scene_id']}"
        )
        for index, scene_id in enumerate(payload["ranked_scene_ids"], 1):
            print(f"  {index}. {scene_id}")
        print("PLATE:", payload["plate"])
        if args.out:
            print("PROMPT:", payload["prompt_path"])
        else:
            print("\n" + result["prompt"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
