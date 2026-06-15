r"""Workflow C·生产化批量层（c_batch）：manifest 状态机。
把"逐张出图 + 逐张QC"做成可记账、可断点续跑的生产流程；出图仍走现有 run_one.py / grab_last.py（同一 Edge 通道），本脚本不直接碰浏览器。

⛔ 纪律（与 SKILL.md 铁律对齐）：
  - 不是盲跑批量：run 默认一次只处理 1 单（--max 1），出完该单必须 qc → select 才继续（铁律2）。
  - 用户当次发话才出图：run 必须显式带 --send 才会真出图；不带 = 干跑校验机制（铁律3）。

子命令：
  init <client>                                  扫 input\<client>\ 建 manifest（jobs\<client>\manifest.json）
  set  <client> [--url U] [--key warm|overcast]
       [--no NN --shot S --subjects 1|2 --scene ID [--candidates N]]
                                                 写回客户级/单子级字段（看图判定后用它写，别手改 JSON）
  prompt <client> [--no NN]                      对已填 shot+scene 的单子调 match_scene 装配提示词
  run  <client> [--no NN] [--max 1] [--send|--dry]
                                                 逐单出候选（exit2 自动免费重试一次；exit1 自动 grab_last 补抓）
  qc   <client> --no NN                          生成「原图+候选」对比拼图（output\qc\），按手册打分
  select <client> --no NN (--pick N | --fail) [--notes "..."]
                                                 记选片或判废；选片自动检测是否需 Topaz 放大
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
import urllib.request
from pathlib import Path

import scene_lib  # 场景 plate 统一从共享素材库解析（外置，不随 skill 走）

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
DEF_CAND = {"full": 1, "medium": 1, "close": 1, "closeup": 1}  # 出一张合格即止：默认 1 张/次，不过则 run --more 迭代(上限由 SKILL 控)
SCALE_LABEL = {"full": "全身70-85%", "medium": "腰胯上60-75%", "close": "胸以上", "closeup": "脸肩特写"}
EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".bmp"}
UPSCALE_EDGE = 1900  # 长边低于此像素 → 标记需 Topaz 放大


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


def rank_candidates(shot: str, series: str | None = None) -> list[str]:
    """调 match_scene --rank-only 拿该景别的排序候选 id（供自动选景排重）；可按 series 限定概念池。"""
    cmd = [sys.executable, str(SCRIPTS / "match_scene.py"),
           "--rank-only", "--shot", shot, "--catalog", str(CATALOG)]
    if series:
        cmd += ["--series", series]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]


def load_catalog() -> dict:
    """读 catalog → {id: 条目}，给 plan 取 plate 的 figure_anchor/view_angle/lead_dir。"""
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
        return {s["id"]: s for s in data.get("scenes", [])}
    except Exception:
        return {}


def img_arg(j: dict) -> str:
    """双图上传参数：人物原片[,场景plate]（逗号分隔，run_one 支持多图）。
    plate 优先按场景 id 从共享库解析（机器无关、旧 manifest 也自动外置）；
    再回退旧 manifest 里 ROOT 相对的 scene_file。"""
    person = str((ROOT / j["input"]).resolve())
    plate = None
    if j.get("scene"):
        plate = scene_lib.resolve_plate_by_id(j["scene"])  # 共享库优先
    if (plate is None or not plate.exists()) and j.get("scene_file"):
        cand = (ROOT / j["scene_file"]).resolve()           # 旧 manifest 兼容
        if cand.exists():
            plate = cand
    if plate is not None and plate.exists():
        return f"{person},{plate}"
    return person


def plate_ok(j: dict) -> tuple[bool, str]:
    """出图前校验：场景已选时 plate 必须能从共享库解析到真实文件。
    外置后 plate 是 UNC 网络依赖；库不可达/缺失若不拦，会静默出单图、白烧共用额度、破双图铁律。"""
    sid = j.get("scene")
    if not sid:
        return True, ""  # 无场景 = 不强制双图，放行
    p = scene_lib.resolve_plate_by_id(sid)
    if p is not None and p.exists():
        return True, str(p)
    return False, (f"场景 {sid} 的 plate 解析不到（共享库不可达或 catalog.source 缺失）：{p}\n"
                   f"   先确认库可达：{scene_lib.library_root()}（UNC/共享盘/WBG_LIBRARY_ROOT）")


# ---------- 子命令 ----------

def cmd_init(a):
    src = ROOT / "input" / a.client
    frm = getattr(a, "from_dir", None)
    if frm:  # 批量：把指定文件夹下所有图片收进 input/<客户>/（保留原文件名=身份），再建单
        fsrc = Path(frm)
        if not fsrc.is_dir():
            raise SystemExit(f"--from 不是文件夹：{fsrc}")
        src.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in sorted(fsrc.iterdir()):
            if f.is_file() and f.suffix.lower() in EXTS:
                dst = src / f.name
                if not dst.exists():
                    shutil.copy2(f, dst)
                    n += 1
        print(f"📥 从 {fsrc} 收入 {n} 张 → {src}")
    if not src.exists():
        raise SystemExit(f"请先把这位客户的人物原片放到 {src}\\ 再 init（或用 init <客户> --from <文件夹> 批量收入）")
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
            "orig_name": f.stem,    # 原图名(去扩展)，成片规范命名用身份
            "subjects": None,       # 1|2，看图填
            "shot": None,           # full|medium|close|closeup，按《景别判定与QC手册》判
            "scene": None,          # catalog.json 的场景 id；不填则 prompt 时自动选景(排重)
            "scene_file": None,     # 自动/手动选景后记录的 plate 相对路径（双图上传用）
            "candidates": None,     # 不填则一次 1 张（出一张合格即止；不过 run --more 迭代）
            "prompt": None,
            "tpl_md5": None,
            "status": "pending",
            "outputs": [],
            "selected": None,
            "needs_upscale": None,
            "qc_notes": "",
            "attrs": None,          # person_attrs(看图判定的人物侧维度)，set --attrs '{...}' 写
            "plan": None,           # plan 步写：选中场景+比例参数+低置信，排片速览的单一真源
            "conversation_url": None,  # 本图专属对话(run 自动 --new 开+固化)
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
            job["candidates"] = a.candidates
            changed = True
        if a.attrs:
            try:
                job["attrs"] = json.loads(a.attrs)
                changed = True
            except Exception as e:
                raise SystemExit(f"--attrs 不是合法 JSON：{e}")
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
            cands = rank_candidates(j["shot"], d.get("series"))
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
        j["scene_file"] = scene_lib.plate_record(j["scene"]) or f"scenes/{scene_file(j['scene'])}"
        j["tpl_md5"] = h
        j["status"] = "prompted"
        print(f"✅ {j['no']} 双图提示词就绪 → {outp.name}  场景={j['scene']}→{j['scene_file']}  (tpl_md5={h})")
    save(a.client, d)


def cmd_plan(a):
    """排片速览：逐单(自动)选景、把 选中plate+比例参数+低置信 写进每单 plan 字段(单一真源)，并渲染成表。
    用户改＝改字段(set)，prompt 永远读字段，杜绝'审过的≠出的'。"""
    d = load(a.client)
    cat = load_catalog()
    rows = []
    for j in d["jobs"]:
        if not j["shot"]:
            continue
        if not j["scene"]:  # 自动选景(排重)，和 prompt 同逻辑
            cands = rank_candidates(j["shot"], d.get("series"))
            used = {x["scene"] for x in d["jobs"] if x.get("scene") and x["no"] != j["no"]}
            pick = next((c for c in cands if c not in used), cands[0] if cands else None)
            if pick:
                j["scene"] = pick
                j["scene_file"] = scene_lib.plate_record(pick) or f"scenes/{scene_file(pick)}"
        plate = cat.get(j["scene"] or "", {})
        fa = plate.get("figure_anchor") or {}
        conf = (j.get("attrs") or {}).get("confidence") or {}
        low = [k for k, v in conf.items() if v == "low"]
        j["plan"] = {
            "scene": j["scene"], "scene_file": j.get("scene_file"),
            "view_angle": plate.get("view_angle"), "lead_dir": plate.get("lead_dir"),
            "max_shot": fa.get("max_shot"), "scale": SCALE_LABEL.get(j["shot"]),
            "subjects": j.get("subjects"), "low_conf": low,
        }
        rows.append(j)
    save(a.client, d)
    print(f"客户 {d['client']} | 概念 {d.get('series') or '未定'} | 基调 {d.get('key') or '默认natural'} | 共 {len(rows)} 单")
    print(f"{'no':<4}{'shot':<8}{'subj':<5}{'scene':<18}{'机位':<6}{'走向':<7}{'占比':<13}{'低置信'}")
    for j in rows:
        p = j["plan"]
        print(f"{j['no']:<4}{(j['shot'] or '-'):<8}{str(p['subjects'] or '-'):<5}{(p['scene'] or '-'):<18}"
              f"{(p['view_angle'] or '-'):<6}{(p['lead_dir'] or '-'):<7}{(p['scale'] or '-'):<13}"
              f"{(','.join(p['low_conf']) if p['low_conf'] else '-')}")
    print("\n排片速览=manifest 的 plan 字段(单一真源)。要改某单：set --no NN --scene/--shot/--subjects/--attrs 后再 plan 刷新；满意后 prompt → run。")


def _run_once(cmd: list[str]) -> int:
    print("  $", " ".join(cmd[1:]))
    return subprocess.run(cmd).returncode


def _cdp_convo_urls() -> set:
    """从 CDP 列出当前所有 ChatGPT 对话页 /c/ URL（用于捕获 --new 后新开对话的地址）。"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        return {t.get("url", "") for t in data
                if t.get("type") == "page" and "/c/" in (t.get("url") or "")}
    except Exception:
        return set()


def _md5_file(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def _gen_one(client: str, d: dict, j: dict, idx: int, jurl):
    """出 1 张候选 c{idx}（本图专属对话）。返回 (name|None, jurl)。
    含**内容哈希去重**：若与本单已有候选字节相同（如回退 grab_last 抓到上一张旧图），判"没真出"→丢弃。"""
    name = f"{client}_{j['no']}_c{idx}.png"
    base = str((ROOT / j["prompt"]).resolve())
    cmd = [sys.executable, str(SCRIPTS / "run_one.py"), img_arg(j), base, name, "--send"]
    before = set()
    if jurl:
        cmd += ["--url", jurl]                 # 复用本图已开的专属对话
    else:
        before = _cdp_convo_urls()
        cmd += ["--new"]                       # 本图首张：新开专属对话
    rc = _run_once(cmd)
    if rc == 2:  # 发送被吞，未耗额度 → 免费重试一次
        print("  exit 2：发送未确认提交，免费重试一次…")
        rc = _run_once(cmd)
    if rc == 1:  # 超时没抓到 → grab_last 补抓
        print("  exit 1：轮询超时，grab_last 补抓…")
        subprocess.run([sys.executable, str(SCRIPTS / "grab_last.py"), name])
    if not jurl:  # 首张 --new 后捕获并固化本图对话 URL
        newu = sorted(_cdp_convo_urls() - before)
        if newu:
            jurl = j["conversation_url"] = newu[-1]
            save(client, d)
            print(f"  本图专属对话已固化 → {jurl}")
    f = GEN / name
    if not f.exists():
        print(f"  ❌ 候选 {idx} 未拿到文件（看 _debug 截图诊断）")
        return None, jurl
    h = _md5_file(f)
    for prev in j.get("outputs", []):
        pf = GEN / prev
        if pf.exists() and _md5_file(pf) == h:
            f.unlink(missing_ok=True)
            print(f"  ⚠️ 候选 {idx} 与 {prev} 字节相同（疑似回退抓到旧图）→ 判未真出、丢弃")
            return None, jurl
    print(f"  ✅ 候选 {idx}：{name}")
    return name, jurl


def cmd_run(a):
    d = load(a.client)
    if not a.send:
        # 干跑：填词+双图上传、不发送、不耗额度（排障用）；留在当前对话即可
        todo = pick_jobs(d, a.no, {"prompted"})
        if not todo:
            print("没有可跑的单子（prompted）。先 prompt，或确认 --no。")
            return
        j = todo[0]
        ok, msg = plate_ok(j)
        if not ok:
            raise SystemExit(f"❌ 单子 {j['no']}：{msg}")
        cmd = [sys.executable, str(SCRIPTS / "run_one.py"),
               img_arg(j), str((ROOT / j["prompt"]).resolve()),
               f"{a.client}_{j['no']}_dry.png"]
        if j.get("conversation_url"):
            cmd += ["--url", j["conversation_url"]]
        _run_once(cmd)
        print("（干跑完成：看 output\\_debug\\before_send.png 确认词已填。正式出图加 --send。）")
        return
    # --more：给某图(awaiting_qc/qc_fail)在它自己的对话里补 1 张候选（自动迭代用）
    more = getattr(a, "more", False)
    if more:
        if not a.no:
            raise SystemExit("--more 需指定 --no NN（给某图补一张候选）")
        todo = pick_jobs(d, a.no, {"awaiting_qc", "qc_fail", "prompted"})
    else:
        todo = pick_jobs(d, a.no, {"prompted"})[: max(1, a.max)]
    if not todo:
        print("没有可跑的单子。--more 需该图已出过(awaiting_qc/qc_fail)，普通 run 需 prompted。")
        return
    for j in todo:
        ok, msg = plate_ok(j)
        if not ok:
            print(f"❌ 跳过单子 {j['no']}：{msg}")
            print("   为防静默出单图/浪费共用额度，未发送。修好库可达后重跑。")
            continue
        jurl = j.get("conversation_url")
        outs = list(j.get("outputs", []))         # --more 续接已有候选；普通 run 从空开始
        start = len(outs) + 1
        count = 1 if more else (j.get("candidates") or DEF_CAND[j["shot"]])
        tag = "补出" if more else "出"
        print(f"=== 单子 {j['no']}（{j['shot']} / {j['scene']}）{tag} {count} 张候选 — 本图专属对话(防串味) ===")
        for k in range(count):
            name, jurl = _gen_one(a.client, d, j, start + k, jurl)
            if name:
                outs.append(name)
        j["outputs"] = outs
        j["status"] = "awaiting_qc" if outs else ("qc_fail" if more else "prompted")
        save(a.client, d)
        if outs:
            print(f"→ 出图完成，自动 QC（合格即 select+collect；不过则 run --more 再补，上限见 SKILL）：{a.client} --no {j['no']}")
        else:
            print("→ 本次未拿到有效候选（失败或重复），排障后用 run --more 重试。")


def cmd_qc(a):
    d = load(a.client)
    j = next((x for x in d["jobs"] if x["no"] == a.no), None)
    if not j:
        raise SystemExit(f"没有单子 no={a.no}")
    if not j["outputs"]:
        raise SystemExit("该单还没有候选（先 run）")
    QCDIR.mkdir(parents=True, exist_ok=True)
    out = QCDIR / f"{a.client}_{a.no}_qc.png"
    imgs = [str((ROOT / j["input"]).resolve())] + [str(GEN / o) for o in j["outputs"]]
    rc = subprocess.run([sys.executable, str(SCRIPTS / "qc_sheet.py"), str(out)] + imgs).returncode
    if rc != 0:
        raise SystemExit("拼 QC 对比图失败")
    print(f"✅ QC 对比图：{out}")
    print("对照 templates\\景别判定与QC手册.md 的 2C 评分单逐项打勾（9 项全✓才可 select）；")
    print(f"  通过：python c_batch.py select {a.client} --no {a.no} --pick <N> [--notes \"...\"]")
    print(f"  全废：python c_batch.py select {a.client} --no {a.no} --fail --notes \"原因\"")


def cmd_select(a):
    from PIL import Image
    d = load(a.client)
    j = next((x for x in d["jobs"] if x["no"] == a.no), None)
    if not j:
        raise SystemExit(f"没有单子 no={a.no}")
    if a.fail:
        j["status"] = "qc_fail"
        j["qc_notes"] = (j["qc_notes"] + " | " if j["qc_notes"] else "") + (a.notes or "qc_fail")
        save(a.client, d)
        print(f"已判废 {a.no}。改打法：set --no {a.no} --scene/--shot 调整后重新 prompt；或直接重 run 换候选。")
        return
    if not a.pick:
        raise SystemExit("要么 --pick N 选片，要么 --fail 判废")
    name = f"{a.client}_{a.no}_c{a.pick}.png"
    p = GEN / name
    if not p.exists():
        raise SystemExit(f"找不到候选文件 {p}")
    with Image.open(p) as im:
        long_edge = max(im.size)
    j["selected"] = name
    j["needs_upscale"] = bool(long_edge < UPSCALE_EDGE)
    j["status"] = "selected"
    # P2 落盘：候选 + 最终选择（供以后用你的人工选片校匹配权重；维度分 scores 待 P2 填）
    try:
        plog = ROOT / "output" / "picks"; plog.mkdir(parents=True, exist_ok=True)
        rec = {"no": a.no, "shot": j.get("shot"), "subjects": j.get("subjects"),
               "scene": j.get("scene"), "attrs": j.get("attrs"),
               "candidates": j.get("outputs", []), "picked": name, "scores": None}
        with open(plog / f"{a.client}_picks.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    if a.notes:
        j["qc_notes"] = (j["qc_notes"] + " | " if j["qc_notes"] else "") + a.notes
    save(a.client, d)
    ups = f"长边 {long_edge}px → 需 Topaz 放大" if j["needs_upscale"] else f"长边 {long_edge}px，达标"
    print(f"✅ {a.no} 选定 {name}（{ups}）")


KEY_LABEL = {"natural": "自然", "warm": "暖", "overcast": "冷"}


def _final_name(j: dict, d: dict) -> str:
    """成片规范名：<原图名>__<素材库>__<色调>__final.png（带身份+场景库+色调）。"""
    stem = j.get("orig_name") or Path(j["input"]).stem  # 原图名(去扩展)=身份；导入改名前的原名优先
    lib = scene_lib.library_label() or (d.get("series") or "lib")
    key = KEY_LABEL.get(d.get("key") or "natural", d.get("key") or "natural")
    return f"{stem}__{lib}__{key}__final.png"


def cmd_collect(a):
    d = load(a.client)
    root = getattr(a, "outdir", None) or scene_lib.output_root()   # 成片落工作/配置输出根，不埋 skill 里
    dst = Path(root) / d["client"]
    dst.mkdir(parents=True, exist_ok=True)
    done, ups = [], []
    for j in d["jobs"]:
        if j["status"] != "selected":
            continue
        src = GEN / j["selected"]
        if not src.exists():
            print(f"⚠️ {j['no']} 选片文件丢失：{src}")
            continue
        out = dst / _final_name(j, d)
        if out.exists() and _md5_file(out) != _md5_file(src):   # 同名不同图 → 加序号防覆盖
            i = 2
            while (dst / f"{out.stem}_{i}{out.suffix}").exists():
                i += 1
            out = dst / f"{out.stem}_{i}{out.suffix}"
        shutil.copy2(src, out)                                   # 原生像素，不放大
        j["final"] = str(out)
        j["status"] = "done"
        done.append(out.name)
        if j["needs_upscale"]:
            ups.append(j["no"])
    save(a.client, d)
    print(f"✅ 归集 {len(done)} 张成片 → {dst}")
    for nm in done:
        print(f"   {nm}")
    if ups:
        print("需 Topaz 放大兜底（长边不足 ~2K）：", ", ".join(ups))
    print(f'拼套图样片：python make_grid.py "{dst}" --nogap <左上> <右上> <左下> <右下>')


def cmd_add(a):
    """把单张新原片作为新单 append 进既有 manifest（每图独立成单、独立对话）。
    取代临时脚本：复制图进 input/<client>/NN.<ext> + 追加 job 骨架；可选直接带 shot/subjects/scene/attrs。"""
    d = load(a.client)
    src = Path(a.image)
    if not src.exists():
        raise SystemExit(f"找不到图片：{src}")
    nos = [int(j["no"]) for j in d["jobs"] if str(j["no"]).isdigit()]
    no = f"{(max(nos) + 1) if nos else 1:02d}"
    dst_dir = ROOT / "input" / a.client
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{no}{src.suffix.lower()}"
    shutil.copy2(src, dst)
    attrs = None
    if a.attrs:
        try:
            attrs = json.loads(a.attrs)
        except Exception as e:
            raise SystemExit(f"--attrs 不是合法 JSON：{e}")
    d["jobs"].append({
        "no": no, "input": f"input/{a.client}/{dst.name}", "orig_name": src.stem,
        "subjects": a.subjects, "shot": a.shot, "scene": a.scene,
        "scene_file": None, "candidates": None, "prompt": None, "tpl_md5": None,
        "status": "pending", "outputs": [], "selected": None, "needs_upscale": None,
        "qc_notes": "", "attrs": attrs, "plan": None, "conversation_url": None,
    })
    save(a.client, d)
    print(f"✅ 已加单 {no} ← {src.name}  shot={a.shot or '待set'} subjects={a.subjects or '待set'} scene={a.scene or '自动选'}")
    print(f"   下一步：plan {a.client} → prompt {a.client} --no {no} → run {a.client} --no {no} --send")


def cmd_status(a):
    d = load(a.client)
    convo = sum(1 for j in d["jobs"] if j.get("conversation_url"))
    print(f"客户 {d['client']} | 基调 {d.get('key') or '未定'} | 对话=每图独立（已开 {convo}/{len(d['jobs'])}）")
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
    p.add_argument("--from", dest="from_dir", help="批量：把该文件夹下所有图片收进 input/<客户>/ 再建单")
    p = sub.add_parser("add"); p.add_argument("client"); p.add_argument("--image", required=True, help="单张新原片路径")
    p.add_argument("--shot"); p.add_argument("--subjects", type=int, choices=[1, 2])
    p.add_argument("--scene"); p.add_argument("--attrs", help="person_attrs JSON")
    p = sub.add_parser("set"); p.add_argument("client")
    p.add_argument("--url"); p.add_argument("--series"); p.add_argument("--key", choices=["warm", "overcast", "natural",
                   "golden", "cool", "暖", "冷", "自然", "写实", "原色", "real"])
    p.add_argument("--no"); p.add_argument("--shot"); p.add_argument("--subjects", type=int, choices=[1, 2])
    p.add_argument("--scene"); p.add_argument("--candidates", type=int)
    p.add_argument("--attrs", help="person_attrs JSON(看图判定)，如 '{\"facing\":\"left\",\"open_space\":\"right\",\"has_train\":true}'")
    p = sub.add_parser("plan"); p.add_argument("client")
    p = sub.add_parser("prompt"); p.add_argument("client"); p.add_argument("--no")
    p = sub.add_parser("run"); p.add_argument("client"); p.add_argument("--no")
    p.add_argument("--max", type=int, default=1); p.add_argument("--send", action="store_true")
    p.add_argument("--dry", action="store_true")
    p.add_argument("--more", action="store_true", help="给某图(--no)在其专属对话里补1张候选(自动迭代用)")
    p = sub.add_parser("qc"); p.add_argument("client"); p.add_argument("--no", required=True)
    p = sub.add_parser("select"); p.add_argument("client"); p.add_argument("--no", required=True)
    p.add_argument("--pick", type=int); p.add_argument("--fail", action="store_true"); p.add_argument("--notes")
    p = sub.add_parser("collect"); p.add_argument("client")
    p.add_argument("--outdir", help="成片输出根(覆盖 config paths.outputs / WBG_OUTPUT_ROOT)")
    p = sub.add_parser("status"); p.add_argument("client")

    a = ap.parse_args()
    return {"init": cmd_init, "add": cmd_add, "set": cmd_set, "plan": cmd_plan, "prompt": cmd_prompt,
            "run": cmd_run, "qc": cmd_qc, "select": cmd_select, "collect": cmd_collect,
            "status": cmd_status}[a.cmd](a) or 0


if __name__ == "__main__":
    raise SystemExit(main())
