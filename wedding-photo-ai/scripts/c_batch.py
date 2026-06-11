r"""Workflow C·生产化批量层（c_batch）：manifest 状态机。
把"逐张出图 + 逐张QC"做成可记账、可断点续跑的生产流程；出图仍走现有 run_one.py / grab_last.py（同一 Edge 通道），本脚本不直接碰浏览器。

⛔ 纪律（与 SKILL.md 铁律对齐）：
  - 不是盲跑批量：run 默认一次只处理 1 单（--max 1）且只生成 1 张，出完必须 qc → select 才继续。
  - 用户当次发话才出图：run 必须显式带 --send 才会真出图；不带 = 干跑校验机制（铁律3）。

子命令：
  init <client>                                  扫 input\<client>\ 建 manifest（jobs\<client>\manifest.json）
  set  <client> [--url U] [--key warm|overcast]
       [--no NN --shot S --subjects 1|2 --scene ID [--candidates 1]]
                                                 写回客户级/单子级字段（看图判定后用它写，别手改 JSON）
  prompt <client> [--no NN]                      对已填 shot+scene 的单子调 match_scene 装配提示词
  run  <client> [--no NN] [--max 1] [--send|--dry]
                                                 逐单生成一个结果（exit2 自动免费重试一次；exit1 自动 grab_last 补抓）
  qc   <client> --no NN                          生成「原图+本轮结果」对比图（output\qc\），按手册打分
  select <client> --no NN (--pick 1 | --fail) [--notes "..."]
                                                 记录本轮通过或判废；只接受 QC 合格结果
  collect <client>                               已选片归集到 output\final\<client>\，列待放大清单
  status <client>                                看全部单子状态

状态流：pending → prompted → awaiting_qc → selected → done
        （qc_fail：用 set 改 shot/scene 后重新 prompt，自动清空旧候选记录）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
JOBS = ROOT / "jobs"
GEN = ROOT / "output" / "generated"
FINAL = ROOT / "output" / "final"
QCDIR = ROOT / "output" / "qc"
PROMPTS = ROOT / "output" / "prompts"
SCENES = ROOT / "scenes"
CATALOG = ROOT / "scenes" / "catalog.json"
TPL = ROOT / "templates" / "人物入景_通用块与模板.md"
TPL_REF = ROOT / "templates" / "人物入景_双图暖金版.md"

SHOT_SET = {"full", "medium", "close", "closeup"}
EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".bmp"}


def mpath(client: str) -> Path:
    return JOBS / client / "manifest.json"


def load(client: str) -> dict:
    p = mpath(client)
    if not p.exists():
        raise SystemExit(f"找不到 {p}，先跑 init {client}")
    return json.loads(p.read_text(encoding="utf-8"))


def save(client: str, d: dict) -> None:
    p = mpath(client)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def pick_jobs(d: dict, no: str | None, statuses: set[str]) -> list[dict]:
    out = []
    for j in d["jobs"]:
        if no and j["no"] != no:
            continue
        if j["status"] in statuses:
            out.append(j)
    return out


def tpl_md5() -> str:
    h = hashlib.md5()
    for p in (TPL, TPL_REF):
        try:
            h.update(p.read_bytes())
        except Exception:
            pass
    return h.hexdigest()[:8]


def scene_file(scene_id: str) -> str:
    """从 catalog 取场景 id 对应的 plate 文件名（双图上传用）。"""
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
        for s in data.get("scenes", []):
            if s.get("id") == scene_id:
                return s.get("file", scene_id + ".jpg")
    except Exception:
        pass
    return scene_id + ".jpg"


def rank_candidates(shot: str, series: str | None = None, tone: str = "natural") -> list[str]:
    """调 match_scene --rank-only 拿该景别的排序候选 id（供自动选景排重）；可按 series 限定概念池。"""
    cmd = [sys.executable, str(SCRIPTS / "match_scene.py"),
           "--rank-only", "--shot", shot, "--tone", tone, "--catalog", str(CATALOG)]
    if series:
        cmd += ["--series", series]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]


def img_arg(j: dict) -> str:
    """双图上传参数：人物原片[,场景plate]（逗号分隔，run_one 支持多图）。"""
    person = str((ROOT / j["input"]).resolve())
    if j.get("scene_file"):
        plate = (ROOT / j["scene_file"]).resolve()
        if plate.exists():
            return f"{person},{plate}"
    return person


# ---------- 子命令 ----------

def cmd_init(a):
    src = ROOT / "input" / a.client
    if not src.exists():
        raise SystemExit(f"请先把这位客户的人物原片放到 {src}\\ 再 init")
    files = sorted([f for f in src.iterdir() if f.suffix.lower() in EXTS])
    if not files:
        raise SystemExit(f"{src}\\ 里没有图片（支持 {'/'.join(sorted(EXTS))}）")
    if mpath(a.client).exists():
        raise SystemExit(f"{mpath(a.client)} 已存在，不覆盖。要重建请先手动删除该文件。")
    d = {
        "client": a.client,
        "conversation_url": None,   # set --url 填（每客户一个专属对话，铁律：防串味）
        "key": "natural",           # 默认自然写实(SHENBAI)调；set --key 自然|暖|冷 可改（全册统一一种）
        "series": None,             # set --series 填（全册锁一个场景概念池，如 bbsh；不填=用全部场景）
        "jobs": [],
    }
    for i, f in enumerate(files, 1):
        d["jobs"].append({
            "no": f"{i:02d}",
            "input": f"input/{a.client}/{f.name}",
            "subjects": None,       # 1|2，看图填
            "shot": None,           # full|medium|close|closeup，按《景别判定与QC手册》判
            "scene": None,          # catalog.json 的场景 id；不填则 prompt 时自动选景(排重)
            "scene_file": None,     # 自动/手动选景后记录的 plate 相对路径（双图上传用）
            "candidates": 1,        # 兼容字段；流程固定每次只生成 1 张并立即 QC
            "prompt": None,
            "tpl_md5": None,
            "status": "pending",
            "outputs": [],
            "selected": None,
            "needs_upscale": None,
            "qc_notes": "",
        })
    save(a.client, d)
    print(f"✅ 已建 manifest：{mpath(a.client)}（{len(files)} 单）")
    print("下一步（按顺序）：")
    print("  1) 逐张看人物原片，按 templates\\景别判定与QC手册.md 判景别/人数（场景可不填，prompt 时自动选景排重）：")
    print(f"     python c_batch.py set {a.client} --url <对话URL> --key <warm|overcast>")
    print(f"     python c_batch.py set {a.client} --no 01 --shot full --subjects 2   （--scene 可选，不填=自动选景）")
    print(f"  2) python c_batch.py prompt {a.client}   （双图暖金版：自动选景+装配，记录要上传的plate）")
    print(f"  3) python c_batch.py run {a.client} --send   （默认一次 1 单，出完立即 qc）")


def cmd_set(a):
    d = load(a.client)
    changed = False
    if a.url:
        d["conversation_url"] = a.url
        changed = True
    if a.key:
        d["key"] = {"golden": "warm", "暖": "warm", "cool": "overcast", "冷": "overcast",
                    "自然": "natural", "写实": "natural", "原色": "natural", "real": "natural"}.get(a.key, a.key)
        changed = True
    if a.series:
        d["series"] = a.series
        changed = True
    if a.no:
        job = next((j for j in d["jobs"] if j["no"] == a.no), None)
        if not job:
            raise SystemExit(f"没有单子 no={a.no}")
        if a.shot:
            if a.shot not in SHOT_SET:
                raise SystemExit(f"--shot 必须是 {sorted(SHOT_SET)}")
            job["shot"] = a.shot
            changed = True
        if a.subjects:
            job["subjects"] = a.subjects
            changed = True
        if a.scene:
            dup = [j["no"] for j in d["jobs"] if j["scene"] == a.scene and j["no"] != a.no]
            if dup:
                print(f"⚠️ 场景 {a.scene} 已被单子 {','.join(dup)} 占用（排片规则：复用须换景别、成册隔开）")
            job["scene"] = a.scene
            changed = True
        if a.candidates:
            if a.candidates != 1:
                raise SystemExit("--candidates 只允许 1：每次生成一张并立即 QC，合格即停止")
            job["candidates"] = a.candidates
            changed = True
        # 改过 shot/scene 的废单 → 允许重新走 prompt
        if job["status"] == "qc_fail" and (a.shot or a.scene):
            job["status"] = "pending"
            job["outputs"], job["selected"], job["needs_upscale"] = [], None, None
            print(f"单子 {a.no}：qc_fail → pending（旧候选记录已清，重新 prompt 即可）")
    if not changed:
        print("没有要写的字段。用 --url/--key 或 --no + --shot/--subjects/--scene/--candidates")
    else:
        save(a.client, d)
        print("✅ 已写回 manifest")


def cmd_prompt(a):
    d = load(a.client)
    if not d.get("key"):
        raise SystemExit("manifest 还没定全册基调：先 set --key warm|overcast（全册统一一种）")
    todo = pick_jobs(d, a.no, {"pending"})
    if not todo:
        print("没有待装配的单子（pending）。")
        return
    h = tpl_md5()
    for j in todo:
        if not j["shot"]:
            print(f"跳过 {j['no']}：shot 未填（先 set --shot）")
            continue
        # 自动选景（排重）：未手动指定 scene 时，按景别排序候选挑第一个未被占用的
        if not j["scene"]:
            cands = rank_candidates(j["shot"], d.get("series"), d.get("key") or "natural")
            if not cands:
                print(f"跳过 {j['no']}：catalog 里没有适配 {j['shot']} 的场景")
                continue
            used = {x["scene"] for x in d["jobs"] if x.get("scene") and x["no"] != j["no"]}
            pick = next((c for c in cands if c not in used), cands[0])
            j["scene"] = pick
            print(f"  自动选景 {j['no']} → {pick}（{'排重' if pick not in used else '候选耗尽·复用'}）")
        subj = j.get("subjects") or 2
        if not j.get("subjects"):
            print(f"  ⚠️ {j['no']} 未填 subjects，默认按双人(2)装配；单人请先 set --subjects 1 再 prompt")
        outp = PROMPTS / f"{a.client}_{j['no']}.md"
        cmd = [sys.executable, str(SCRIPTS / "match_scene.py"),
               "--ref", "--shot", j["shot"], "--key", d["key"],
               "--subjects", str(subj), "--scene", j["scene"], "--out", str(outp)]
        r = subprocess.run(cmd)
        if r.returncode != 0:
            print(f"❌ {j['no']} 装配失败（看上方 match_scene 报错）")
            continue
        j["prompt"] = f"output/prompts/{a.client}_{j['no']}.md"
        j["scene_file"] = f"scenes/{scene_file(j['scene'])}"
        j["tpl_md5"] = h
        j["status"] = "prompted"
        print(f"✅ {j['no']} 双图提示词就绪 → {outp.name}  场景={j['scene']}→{j['scene_file']}  (tpl_md5={h})")
    save(a.client, d)


def _run_once(cmd: list[str]) -> int:
    print("  $", " ".join(cmd[1:]))
    return subprocess.run(cmd).returncode


def cmd_run(a):
    d = load(a.client)
    url = d.get("conversation_url")
    if a.send and not url:
        raise SystemExit("manifest 还没固化对话 URL：先 set --url <该客户专属对话>（防串味/贴错）")
    todo = pick_jobs(d, a.no, {"prompted"})[: max(1, a.max)]
    if not todo:
        print("没有可跑的单子（prompted）。先 prompt，或确认 --no。")
        return
    if not a.send:
        # 干跑：只对第一单填词截图、不发送、不耗额度、不改状态（铁律3 的"先验机制"习惯）
        j = todo[0]
        cmd = [sys.executable, str(SCRIPTS / "run_one.py"),
               img_arg(j), str((ROOT / j["prompt"]).resolve()),
               f"{a.client}_{j['no']}_dry.png"]
        if url:
            cmd += ["--url", url]
        _run_once(cmd)
        print("（干跑完成：看 output\\_debug\\before_send.png 确认词已填。正式出图加 --send。）")
        return
    for j in todo:
        n = 1
        print(f"=== 单子 {j['no']}（{j['shot']} / {j['scene']}）生成 1 张并立即 QC ===")
        outs = []
        for i in range(1, n + 1):
            name = f"{a.client}_{j['no']}_c{i}.png"
            cmd = [sys.executable, str(SCRIPTS / "run_one.py"),
                   img_arg(j), str((ROOT / j["prompt"]).resolve()),
                   name, "--send", "--url", url]
            rc = _run_once(cmd)
            if rc == 2:  # 发送被吞，未耗额度 → 免费重试一次（已知坑4）
                print("  exit 2：发送未确认提交，免费重试一次…")
                rc = _run_once(cmd)
            if rc == 1:  # 超时没抓到 → 用 grab_last 补抓（已知坑/兜底）
                print("  exit 1：轮询超时，grab_last 补抓…")
                subprocess.run([sys.executable, str(SCRIPTS / "grab_last.py"), name])
            if (GEN / name).exists():
                outs.append(name)
                print(f"  ✅ 本轮结果：{name}")
            else:
                print("  ❌ 本轮未拿到文件（看 _debug 截图诊断）")
        j["outputs"] = outs
        j["status"] = "awaiting_qc" if outs else "prompted"
        save(a.client, d)
        if outs:
            print(f"→ 该单出完，请立即 QC（铁律2）：python c_batch.py qc {a.client} --no {j['no']}")
        else:
            print("→ 本轮未取得结果，状态留在 prompted，排障后重跑。")


def cmd_qc(a):
    d = load(a.client)
    j = next((x for x in d["jobs"] if x["no"] == a.no), None)
    if not j:
        raise SystemExit(f"没有单子 no={a.no}")
    if not j["outputs"]:
        raise SystemExit("该单还没有本轮结果（先 run）")
    QCDIR.mkdir(parents=True, exist_ok=True)
    out = QCDIR / f"{a.client}_{a.no}_qc.png"
    imgs = [str((ROOT / j["input"]).resolve())] + [str(GEN / o) for o in j["outputs"]]
    rc = subprocess.run([sys.executable, str(SCRIPTS / "qc_sheet.py"), str(out)] + imgs).returncode
    if rc != 0:
        raise SystemExit("拼 QC 对比图失败")
    print(f"✅ QC 对比图：{out}")
    print("对照 templates\\景别判定与QC手册.md 逐项检查（全部通过才可 select）；")
    print(f"  通过并结束该单：python c_batch.py select {a.client} --no {a.no} --pick 1 [--notes \"...\"]")
    print(f"  不通过：python c_batch.py select {a.client} --no {a.no} --fail --notes \"失败项和原因\"")


def cmd_select(a):
    d = load(a.client)
    j = next((x for x in d["jobs"] if x["no"] == a.no), None)
    if not j:
        raise SystemExit(f"没有单子 no={a.no}")
    if a.fail:
        j["status"] = "qc_fail"
        j["qc_notes"] = (j["qc_notes"] + " | " if j["qc_notes"] else "") + (a.notes or "qc_fail")
        save(a.client, d)
        print(f"已判废 {a.no}。请用 set --no {a.no} --scene/--shot 调整，再重新 prompt；qc_fail 不能直接 run。")
        return
    if not a.pick:
        raise SystemExit("要么 --pick N 选片，要么 --fail 判废")
    name = f"{a.client}_{a.no}_c{a.pick}.png"
    if name not in j.get("outputs", []):
        raise SystemExit(f"{name} 不是该单本轮结果，拒绝接受旧文件或未 QC 文件")
    p = GEN / name
    if not p.exists():
        raise SystemExit(f"找不到本轮结果文件 {p}")
    j["selected"] = name
    j["needs_upscale"] = False
    j["status"] = "selected"
    if a.notes:
        j["qc_notes"] = (j["qc_notes"] + " | " if j["qc_notes"] else "") + a.notes
    save(a.client, d)
    print(f"✅ {a.no} 本轮 QC 通过：{name}。该单立即结束，不再生成其他候选。")


def cmd_collect(a):
    d = load(a.client)
    dst = FINAL / a.client
    dst.mkdir(parents=True, exist_ok=True)
    done = []
    for j in d["jobs"]:
        if j["status"] != "selected":
            continue
        src = GEN / j["selected"]
        if not src.exists():
            print(f"⚠️ {j['no']} 选片文件丢失：{src}")
            continue
        shutil.copy2(src, dst / f"{j['no']}.png")
        j["status"] = "done"
        done.append(j["no"])
    save(a.client, d)
    print(f"✅ 归集 {len(done)} 张 → {dst}")
    print("全部保留模型原生分辨率，不执行 Topaz、锐化或重采样。")
    print(r"拼套图样片：python make_grid.py ..\output\final\%s --nogap <左上> <右上> <左下> <右下>" % a.client)


def cmd_status(a):
    d = load(a.client)
    print(f"客户 {d['client']} | 基调 {d.get('key') or '未定'} | 对话 {'已固化' if d.get('conversation_url') else '未填'}")
    print(f"{'no':<4}{'shot':<9}{'scene':<16}{'status':<13}{'cand':<5}{'sel':<22}{'ups':<5}notes")
    for j in d["jobs"]:
        print(f"{j['no']:<4}{(j['shot'] or '-'):<9}{(j['scene'] or '-'):<16}{j['status']:<13}"
              f"{len(j['outputs']):<5}{(j['selected'] or '-'):<22}"
              f"{('Y' if j['needs_upscale'] else '-' if j['needs_upscale'] is None else 'N'):<5}"
              f"{(j['qc_notes'][:30] or '')}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Workflow C 生产化批量层（manifest 状态机）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init"); p.add_argument("client")
    p = sub.add_parser("set"); p.add_argument("client")
    p.add_argument("--url"); p.add_argument("--series"); p.add_argument("--key", choices=["warm", "overcast", "natural",
                   "golden", "cool", "暖", "冷", "自然", "写实", "原色", "real"])
    p.add_argument("--no"); p.add_argument("--shot"); p.add_argument("--subjects", type=int, choices=[1, 2])
    p.add_argument("--scene"); p.add_argument("--candidates", type=int)
    p = sub.add_parser("prompt"); p.add_argument("client"); p.add_argument("--no")
    p = sub.add_parser("run"); p.add_argument("client"); p.add_argument("--no")
    p.add_argument("--max", type=int, default=1); p.add_argument("--send", action="store_true")
    p.add_argument("--dry", action="store_true")
    p = sub.add_parser("qc"); p.add_argument("client"); p.add_argument("--no", required=True)
    p = sub.add_parser("select"); p.add_argument("client"); p.add_argument("--no", required=True)
    p.add_argument("--pick", type=int); p.add_argument("--fail", action="store_true"); p.add_argument("--notes")
    p = sub.add_parser("collect"); p.add_argument("client")
    p = sub.add_parser("status"); p.add_argument("client")

    a = ap.parse_args()
    return {"init": cmd_init, "set": cmd_set, "prompt": cmd_prompt, "run": cmd_run,
            "qc": cmd_qc, "select": cmd_select, "collect": cmd_collect, "status": cmd_status}[a.cmd](a) or 0


if __name__ == "__main__":
    raise SystemExit(main())
