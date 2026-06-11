# Batch Manifest Workflow

Use this only for an explicitly requested multi-image album.

## State Model

`pending -> prompted -> awaiting_qc -> selected -> done`

`qc_fail` returns to `pending` only after changing `shot` or `scene` and regenerating the prompt.

## Procedure

1. Put originals under `input/<client>/`.
2. Run `python scripts/c_batch.py init <client>`.
3. Set one album tone, one scene series, and one dedicated conversation URL.
4. Inspect each original and set `shot` and `subjects`.
5. Run `prompt`; scene selection excludes disabled and incompatible plates.
6. Run one job with `run --send`.
7. Generate one result, create the QC sheet, and inspect it against the original immediately.
8. If it passes every check, accept it and stop that job. If it fails, correct the observed defects before generating another result.
9. Continue to the next job only after the current job has a passing result.
10. Collect only QC-passing native-resolution outputs. Do not automatically upscale them.

Do not generate a fixed set of three or four candidates and rank them. The first fully passing result ends the job.

## Commands

```powershell
python scripts/c_batch.py status <client>
python scripts/c_batch.py set <client> --url <url> --key natural --series bbsh
python scripts/c_batch.py set <client> --no 01 --shot full --subjects 2
python scripts/c_batch.py prompt <client> --no 01
python scripts/c_batch.py run <client> --no 01 --send
python scripts/c_batch.py qc <client> --no 01
python scripts/c_batch.py select <client> --no 01 --pick 1
python scripts/c_batch.py collect <client>
```
