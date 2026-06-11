---
name: wedding-photo-ai
description: Use ChatGPT web image generation through a logged-in local Edge browser to place wedding portrait subjects into curated real-scene plates while preserving identity, pose, clothing, framing, hands, and couple relationships. Explicit invocation only. Use when the user selects $wedding-photo-ai (or /skills) and provides wedding portrait image paths for automated scene matching, dual-image upload, per-round visual QC, defect correction only when needed, and immediate delivery of the first QC-passing native-resolution result.
---

# Wedding Photo AI

Run a high-quality wedding portrait compositing workflow from Codex CLI. Upload:

- image A: the user's original wedding portrait;
- image B: a clean scene plate selected from `scenes/catalog.json`.

Drive the logged-in ChatGPT website through the dedicated Edge CDP profile. Do not call an image API and do not perform local face replacement.

## Invocation Boundary

Only run this skill after explicit selection with `$wedding-photo-ai` or `/skills`.

Treat an explicit request such as `$wedding-photo-ai process C:\photos\01.jpg` as authorization to upload that named image and the selected bundled scene plate to `https://chatgpt.com/`. If the user asks only to inspect, plan, prepare, or dry-run, do not send.

Preferred Codex CLI invocation:

```powershell
codex -i "C:\photos\01.jpg" '$wedding-photo-ai process C:\photos\01.jpg --tone natural'
```

Interactive invocation:

```text
$wedding-photo-ai process C:\photos\01.jpg --tone natural
```

Supported intent flags:

- `--tone natural|warm|overcast`, default `natural`;
- `--series bbsh`, default `bbsh`;
- `--scene <id>` to force one compatible clean plate;
- `--max-rounds <N>`, default `3`; this is a failure-safety cap, not a target number of images;
- `--dry-run` to prepare and fill the composer without sending;
- `--batch <folder>` to use the manifest workflow for multiple originals.

## Non-Negotiable Rules

1. Always use the original human photo as the identity anchor. Never use an AI result as a new anchor.
2. Preserve every subject's face structure, expression, pose, body orientation, clothing, accessories, hands, and relative position.
3. Preserve the original shot range. Never extend a cropped body or change full/medium/close/closeup framing.
4. Use only catalog scenes with `enabled != false`, an existing file, no visible watermark, and a matching `fits_shot`.
5. Start one fresh ChatGPT conversation per source image and target scene. Keep correction rounds in that same conversation.
6. Generate exactly one result at a time and run the complete QC checklist immediately.
7. Download and deliver the model's native generated image. Do not upscale, sharpen, or resample it.
8. The first round that passes every applicable QC item is final. Stop immediately; do not generate extra rounds or compare passing rounds.
9. If a round fails, correct only its observed defects in the same conversation, then perform the complete QC checklist again.
10. If no round passes by `--max-rounds`, stop without creating a `_final` deliverable. Preserve failed rounds for diagnosis and report the failed checks. Never promote a relatively better but still failing round.

## Default Single-Image Workflow

### 1. Resolve And Inspect Input

Resolve the source to an absolute path. If an attached CLI image has no discoverable source path, ask for the path instead of guessing.

Use `view_image` to inspect the original and determine:

- `shot`: `full`, `medium`, `close`, or `closeup`;
- `subjects`: actual number of principal people, normally `1` or `2`;
- critical identity anchors, clothing details, accessories, hand poses, and crop boundaries.

Read `references/qc-and-corrections.md` when the shot boundary is ambiguous or before judging a generated result.

### 2. Check The Runtime

Run:

```powershell
python scripts\doctor.py
```

If CDP port `9222` is closed, start the dedicated profile:

```powershell
powershell -File scripts\start_edge.ps1
```

The first run may require the user to log into ChatGPT in that Edge window. Never delete or replace `edge_profile`.

### 3. Prepare A Run

Create an isolated run directory and machine-readable metadata:

```powershell
python scripts\codex_prepare.py "<source>" `
  --shot <shot> `
  --subjects <1|2> `
  --tone <natural|warm|overcast> `
  --series <series> `
  [--scene <id>]
```

The command prints `RESULT_JSON=...`. Use its absolute `prompt`, `plate`, `run_dir`, and `suggested_final` values. Inspect the selected plate with `view_image` before upload. If it contains text, a watermark, implausible geometry, or a poor composition for the source, prepare again with another `--scene`.

### 4. Generate Round 1

For a real run:

```powershell
python scripts\run_one.py "<source>,<plate>" "<prompt>" "<run_dir>\round-01.png" --new --send --json
```

For `--dry-run`, omit `--send`. Confirm `output/_debug/before_send.png`, then stop.

Do not ask for an additional confirmation when the user's explicit invocation already requested processing and upload to ChatGPT. Ask only when the destination or source image differs from the user's request.

### 5. Visual QC

Use `view_image` on the original and generated round. Reject a round when any critical item fails:

- identity or facial structure drift;
- wrong person count or changed couple relationship;
- changed pose, clothing, accessory, bouquet, veil, or train;
- malformed hands, fingers, limbs, or object grip;
- changed shot range or crop;
- floating subject, wrong perspective, missing contact shadow, cutout edge;
- light direction, white balance, contrast, depth of field, or texture inconsistent with the plate;
- text, watermark, logo, repeated texture, or obvious generated-image artifacts.

Read `references/qc-and-corrections.md` for the complete checklist.

Any visible identity drift or hand/finger anomaly, even if described as slight, is a failed round. Never report `QC: passed` together with a residual face or hand limitation.

The decision is binary:

- all applicable checks pass: record the QC result and go directly to delivery;
- any check fails: do not finalize; go to correction;
- never run another round merely to see whether it might be better.

Write `qc-round-N.json` after every inspection. For a failed round, mark every failed item as `fail` and include concrete `--notes`; never call `finalize_result.py` with that report.

### 6. Correct In The Same Conversation

When a round fails, create a focused correction prompt:

```powershell
python scripts\make_fix_prompt.py `
  --issues identity,hands,framing,background,lighting,text `
  --details "<only the defects actually observed>" `
  --out "<run_dir>\fix-02.md"
```

Include only applicable issue names. Then continue without re-uploading:

```powershell
python scripts\run_one.py none "<run_dir>\fix-02.md" "<run_dir>\round-02.png" --send --json
```

Inspect every correction round against the original and the complete checklist. A round being better than an earlier failed round is not enough. As soon as one round passes all checks, stop and deliver it. If the cap is reached without a pass, stop without a production deliverable.

### 7. Deliver

Record the first passing round:

```powershell
python scripts\record_qc.py `
  --source "<source>" `
  --result "<run_dir>\round-02.png" `
  --round 2 `
  --scene <scene-id> `
  --tone <tone> `
  --checks "identity=pass,people=pass,pose=pass,clothing=pass,hands=pass,framing=pass,grounding=pass,lighting=pass,depth=pass,cleanliness=pass,quality=pass" `
  --out "<run_dir>\qc-round-02.json"
```

Then finalize that same QC-passing round:

```powershell
python scripts\finalize_result.py `
  "<run_dir>\round-02.png" `
  "<suggested_final>" `
  --source "<source>" `
  --scene <scene-id> `
  --tone <tone> `
  --round 2 `
  --qc-report "<run_dir>\qc-round-02.json"
```

`finalize_result.py` must reject missing, incomplete, failed, or file-hash-mismatched QC reports.

Report:

- final absolute file path;
- native pixel dimensions;
- scene ID and tone;
- number of rounds;
- concise QC result. A delivered result must have no unresolved QC failure.

## Batch Workflow

Use batch mode only when the user explicitly requests multiple images. Read `references/batch-workflow.md`, then use:

```powershell
python scripts\c_batch.py init <client>
python scripts\c_batch.py set <client> --key natural --series bbsh --url <conversation-url>
python scripts\c_batch.py set <client> --no 01 --shot full --subjects 2
python scripts\c_batch.py prompt <client>
python scripts\c_batch.py run <client> --send
python scripts\c_batch.py qc <client> --no 01
python scripts\c_batch.py select <client> --no 01 --pick 1
python scripts\c_batch.py collect <client>
```

Batch mode still processes one job at a time, generates one result at a time, and requires immediate visual QC. A passing result ends that job; a failing result is corrected before the next job.

## Resource Map

- `使用说明.md`: Chinese Codex CLI invocation and processing-mode guide for end users;
- `templates/人物入景_双图暖金版.md`: active dual-image prompt template for all three tones;
- `scenes/catalog.json`: scene metadata and compatibility;
- `references/qc-and-corrections.md`: shot classification, QC, and correction policy;
- `references/batch-workflow.md`: optional manifest workflow;
- `scripts/codex_prepare.py`: create a single-image run;
- `scripts/run_one.py`: attach to Edge, upload, send, wait, and download;
- `scripts/make_fix_prompt.py`: create correction prompts;
- `scripts/record_qc.py`: write a complete per-round pass/fail QC record;
- `scripts/finalize_result.py`: native-resolution delivery;
- `scripts/doctor.py`: environment and catalog checks.

## Failure Handling

- CDP unavailable: run `start_edge.ps1`; if login is required, wait for the user to complete it.
- Upload or send not confirmed: stop and inspect `_debug/before_send.png` and `_debug/after_submit.png`.
- Generation exceeds the configured timeout: run `grab_last.py` only after confirming the page has finished.
- No generated asset found: selectors may have changed; inspect the page and update `run_one.py` centrally.
- A forced scene is incompatible or disabled: choose another scene; never bypass this for production output.
- No round passes before `--max-rounds`: do not create a final deliverable; report failed checks and wait for an explicit retry, scene change, or higher cap.
- ChatGPT full-image regeneration cannot guarantee pixel-identical faces or hands. State this limitation honestly.
