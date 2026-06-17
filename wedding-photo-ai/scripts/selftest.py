r"""工程自检（离线·不碰浏览器·不出图·不耗额度）：python selftest.py
检查项：
  ① 全部脚本可编译（py_compile）
  ② 编码体检：.py/.json/模板.md 不得有 BOM；start_edge.ps1 必须有 BOM（PS5.1 无 BOM 中文会炸）
  ③ catalog.json 数据完整性：id 唯一 / plate 文件在 / fits_shot 合法 / comp_prompt 非空且无光照天气词 / figure_anchor 数值
  ④ match_scene 装配矩阵：双图版 4景别×3基调×2人数 + 文字版 4景别×2基调 → 无残留 {占位符}、PLATE 存在；
     natural+文字版应明确报错（而不是误导性崩溃）
  ⑤ c_batch 状态机干跑：合成客户 init→set→plan→prompt→失效回退→status，结束自动清理
任何 FAIL → exit 1。run/qc/select 涉及浏览器与真图，不在本自检范围。
"""
from __future__ import annotations

import hashlib
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCENES = ROOT / "scenes"
CATALOG = SCENES / "catalog.json"
TEMPLATES = ROOT / "templates"

FAILS: list[str] = []

# ---- --if-stale 缓存：skill 文件指纹未变且上次通过 → 跳过全量自检（别每次出图都全量跑） ----
_FP_EXTS = {".py", ".md", ".json", ".ps1", ".yaml", ".yml"}


def _fingerprint() -> str:
    """skill 源文件(脚本/模板/场景元数据/配置/SKILL)的 路径+mtime+大小 指纹；任一改动即变。"""
    h = hashlib.md5()
    files = []
    for r in (SCRIPTS, TEMPLATES, SCENES):
        files += [p for p in r.rglob("*") if p.is_file() and p.suffix.lower() in _FP_EXTS
                  and "__pycache__" not in p.parts]
    files += [ROOT / "config.yaml", ROOT / "SKILL.md"]
    for p in sorted(files, key=lambda x: str(x)):
        try:
            st = p.stat()
            h.update(f"{p}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8"))
        except Exception:
            pass
    return h.hexdigest()


def _stamp_path() -> Path:
    base = os.environ.get("WBG_WORK_DIR") or str(Path(tempfile.gettempdir()) / "wedding-photo-ai")
    return Path(base) / "_selftest_stamp.json"


def _stamp_fresh() -> bool:
    try:
        st = json.loads(_stamp_path().read_text(encoding="utf-8"))
        return bool(st.get("passed")) and st.get("fp") == _fingerprint()
    except Exception:
        return False


def _stamp_save_pass() -> None:
    try:
        p = _stamp_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"fp": _fingerprint(), "passed": True}), encoding="utf-8")
    except Exception:
        pass


def ok(msg: str) -> None:
    print(f"  PASS  {msg}")


def fail(msg: str) -> None:
    FAILS.append(msg)
    print(f"  FAIL  {msg}")


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


# ---------- ① 编译 ----------
def check_compile():
    print("① 脚本编译")
    for p in sorted(SCRIPTS.glob("*.py")):
        try:
            py_compile.compile(str(p), doraise=True)
            ok(p.name)
        except Exception as e:
            fail(f"{p.name} 编译失败：{e}")


# ---------- ② BOM/编码 ----------
def check_bom():
    print("② 编码（BOM）")
    no_bom = list(SCRIPTS.glob("*.py")) + [CATALOG] + list(TEMPLATES.glob("*.md"))
    for p in no_bom:
        if not p.exists():
            continue
        if p.read_bytes()[:3] == b"\xef\xbb\xbf":
            fail(f"{p.relative_to(ROOT)} 带 BOM（json/py/模板必须无 BOM，会破坏解析/注入提示词）")
        else:
            ok(f"{p.relative_to(ROOT)} 无 BOM")
    ps1 = SCRIPTS / "start_edge.ps1"
    if ps1.exists():
        if ps1.read_bytes()[:3] == b"\xef\xbb\xbf":
            ok("start_edge.ps1 有 BOM（PS5.1 中文必需）")
        else:
            fail("start_edge.ps1 丢失 BOM —— PowerShell 5.1 会把中文注释当 ANSI 解析报 Missing closing '}'")


# ---------- ③ catalog ----------
LIGHT_WORDS = ["光", "阳", "夕", "晨", "霞", "雾", "黄昏", "日落", "晴天", "阴天"]
VALID_SHOTS = {"full", "medium", "close", "closeup"}


def check_catalog():
    print("③ catalog.json 数据")
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
    except Exception as e:
        fail(f"catalog.json 解析失败：{e}")
        return
    scenes = data.get("scenes", [])
    ids = [s.get("id") for s in scenes]
    if len(ids) != len(set(ids)):
        fail("场景 id 有重复")
    else:
        ok(f"{len(ids)} 条场景，id 唯一")
    cover = {k: 0 for k in VALID_SHOTS}
    for s in scenes:
        sid = s.get("id", "?")
        f = SCENES / s.get("file", sid + ".jpg")
        if not f.exists():
            fail(f"{sid}: plate 文件缺失 {f.name}")
        fits = s.get("fits_shot", [])
        if not fits or not set(fits) <= VALID_SHOTS:
            fail(f"{sid}: fits_shot 非法 {fits}")
        for k in fits:
            cover[k] += 1
        comp = (s.get("comp_prompt") or "").strip()
        if not comp:
            fail(f"{sid}: comp_prompt 为空")
        hit = [w for w in LIGHT_WORDS if w in comp]
        if hit:
            fail(f"{sid}: comp_prompt 残留光照/天气词 {hit}（会和统一基调块打架，建目录时要删）")
        fa = s.get("figure_anchor") or {}
        nums = list(fa.get("foot", [])) + list(fa.get("zone", [])) + [fa.get("ground_y", 0.5)]
        if not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in nums):
            fail(f"{sid}: figure_anchor 数值越界 {fa}")
        if not s.get("series"):
            fail(f"{sid}: 缺 series（概念池）标签")
    ok(f"景别覆盖 full={cover['full']} medium={cover['medium']} close={cover['close']} closeup={cover['closeup']}")
    if cover["closeup"] < 3:
        print("  NOTE  closeup 池较小（特写脸漂高发要多候选），扩库时优先补 field 类")


# ---------- ④ 装配矩阵 ----------
PLACEHOLDER = re.compile(r"\{[A-Z_]+\}")


def check_assembly():
    print("④ match_scene 装配矩阵")
    tmp = Path(tempfile.mkdtemp(prefix="ws_selftest_"))
    ms = str(SCRIPTS / "match_scene.py")
    try:
        n_ok = 0
        for shot in ["full", "medium", "close", "closeup"]:
            for key in ["natural", "warm", "overcast"]:
                for subj in ["1", "2"]:
                    out = tmp / f"ref_{shot}_{key}_{subj}.md"
                    r = run([sys.executable, ms, "--ref", "--shot", shot, "--key", key,
                             "--subjects", subj, "--out", str(out)])
                    if r.returncode != 0:
                        fail(f"双图 {shot}/{key}/{subj} 装配失败：{(r.stderr or r.stdout)[-150:]}")
                        continue
                    text = out.read_text(encoding="utf-8")
                    left = PLACEHOLDER.findall(text)
                    if left:
                        fail(f"双图 {shot}/{key}/{subj} 残留占位符 {left}")
                        continue
                    m = re.search(r"^PLATE: (.+)$", r.stdout, re.M)
                    if not m or not Path(m.group(1).strip()).exists():
                        fail(f"双图 {shot}/{key}/{subj} PLATE 缺失或文件不存在")
                        continue
                    n_ok += 1
        ok(f"双图版 24 组合：{n_ok}/24 通过") if n_ok == 24 else None
        n_ok = 0
        for shot in ["full", "medium", "close", "closeup"]:
            for key in ["warm", "overcast"]:
                out = tmp / f"txt_{shot}_{key}.md"
                r = run([sys.executable, ms, "--shot", shot, "--key", key, "--out", str(out)])
                if r.returncode != 0:
                    fail(f"文字版 {shot}/{key} 装配失败：{(r.stderr or r.stdout)[-150:]}")
                    continue
                left = PLACEHOLDER.findall(out.read_text(encoding="utf-8"))
                if left:
                    fail(f"文字版 {shot}/{key} 残留占位符 {left}")
                    continue
                n_ok += 1
        ok(f"文字版 8 组合：{n_ok}/8 通过") if n_ok == 8 else None
        r = run([sys.executable, ms, "--shot", "full"])  # 默认 natural + 文字版 → 必须明确报错
        if r.returncode != 0 and "natural" in (r.stderr + r.stdout):
            ok("natural+文字版：明确报错引导（非误导性崩溃）")
        else:
            fail("natural+文字版没有按预期报错（默认参数矛盾防护失效）")
        r = run([sys.executable, ms, "--rank-only", "--shot", "full", "--series", "bbsh"])
        full_ids = r.stdout.split()
        if r.returncode == 0 and full_ids:
            ok(f"rank-only 正常（full 候选 {len(full_ids)} 个）")
        else:
            fail("rank-only 无输出")

        # ④c 景别层级（宽借窄/窄不撑宽/原生优先）——照 ④b 范式用合成探针 catalog，不押生产 ID
        # （生产库洗牌/精简时不该误伤本逻辑用例）。
        hier = {"scenes": [
            {"id": "_wide", "file": "_wide.jpg", "series": "_hier", "composition": "long_path_Scurve",
             "has_foreground_path": True, "fits_shot": ["full"], "comp_prompt": "x",
             "figure_anchor": {"foot": [0.5, 0.9], "zone": [0.3, 0.5, 0.7, 0.95], "ground_y": 0.9, "max_shot": "full"}},
            {"id": "_narrow", "file": "_narrow.jpg", "series": "_hier", "composition": "dense_field",
             "has_foreground_path": False, "fits_shot": ["closeup", "close", "medium"], "comp_prompt": "x",
             "figure_anchor": {"foot": [0.5, 0.95], "zone": [0.2, 0.55, 0.8, 0.99], "ground_y": 0.95, "max_shot": "medium"}},
        ]}
        hierp = tmp / "catalog_hier.json"
        hierp.write_text(json.dumps(hier, ensure_ascii=False), encoding="utf-8")
        f_ids = run([sys.executable, ms, "--rank-only", "--shot", "full",
                     "--series", "_hier", "--catalog", str(hierp)]).stdout.split()
        c_ids = run([sys.executable, ms, "--rank-only", "--shot", "closeup",
                     "--series", "_hier", "--catalog", str(hierp)]).stdout.split()
        # 1) 窄图不撑全身：全身池只有 _wide
        ok("④c 窄→宽阻断：窄图不进全身池") if f_ids == ["_wide"] \
            else fail(f"④c 窄→宽阻断失败（full 池={f_ids}）")
        # 2) 宽图可借给特写：特写池含 _wide 且比全身池大
        ok(f"④c 宽→窄复用：特写池纳入借来的全身图，{len(f_ids)}→{len(c_ids)}") \
            if ("_wide" in c_ids and len(c_ids) > len(f_ids)) else fail(f"④c 宽→窄复用失败（closeup 池={c_ids}）")
        # 3) 原生景别优先：特写里原生 _narrow 排在借来的 _wide 之前
        ok("④c 原生景别优先：特写里 _narrow 排在借来的 _wide 之前") \
            if ("_narrow" in c_ids and "_wide" in c_ids and c_ids.index("_narrow") < c_ids.index("_wide")) \
            else fail(f"④c 原生优先失效（closeup 池={c_ids}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------- ⑤ c_batch 状态机 ----------
def check_cbatch():
    print("⑤ c_batch 状态机干跑（合成客户 _selftest·隔离临时工作区，产物不落 skill）")
    from PIL import Image
    client = "_selftest"
    cb = str(SCRIPTS / "c_batch.py")
    base = Path(tempfile.mkdtemp(prefix="ws_cbatch_"))   # 隔离的 WBG_WORK_DIR（中间产物不落 skill）
    srcdir = Path(tempfile.mkdtemp(prefix="ws_src_"))     # 模拟用户的原片文件夹
    old_wd = os.environ.get("WBG_WORK_DIR")
    os.environ["WBG_WORK_DIR"] = str(base)
    work = base / client
    man = work / "manifest.json"

    def cleanup():
        os.environ.pop("WBG_WORK_DIR", None)
        if old_wd is not None:
            os.environ["WBG_WORK_DIR"] = old_wd
        shutil.rmtree(base, ignore_errors=True)
        shutil.rmtree(srcdir, ignore_errors=True)

    try:
        for i, c in enumerate([(200, 60, 60), (60, 200, 60), (60, 60, 200)], 1):
            Image.new("RGB", (40, 60), c).save(srcdir / f"p{i}.jpg")

        r = run([sys.executable, cb, "init", client, "--from", str(srcdir)])
        if r.returncode == 0 and man.exists():
            ok("init --from 建账（落临时工作区，不落 skill）")
        else:
            fail(f"init 失败：{(r.stderr or r.stdout)[-150:]}")
            return
        if (ROOT / "jobs" / client).exists() or (ROOT / "input" / client).exists():
            fail("产物落进了 skill/jobs 或 skill/input（应只在临时工作区）")
        else:
            ok("产物不落 skill：_selftest 未在 skill/jobs、skill/input 留痕")
        run([sys.executable, cb, "set", client, "--series", "bbsh"])
        run([sys.executable, cb, "set", client, "--no", "01", "--shot", "full", "--subjects", "2",
             "--attrs", '{"has_train":true,"open_space":"right","view_angle":"eye"}'])
        run([sys.executable, cb, "set", client, "--no", "02", "--shot", "medium", "--subjects", "1"])
        run([sys.executable, cb, "set", client, "--no", "03", "--shot", "closeup", "--subjects", "1"])

        r = run([sys.executable, cb, "set", client, "--no", "02", "--scene", "不存在的场景id"])
        ok("set --scene 拦截非法场景 id") if r.returncode != 0 else fail("set --scene 没拦住非法场景 id")

        r = run([sys.executable, cb, "plan", client])
        d = json.loads(man.read_text(encoding="utf-8"))
        if r.returncode == 0 and all(j["scene"] for j in d["jobs"]):
            scs = [j["scene"] for j in d["jobs"]]
            ok(f"plan 自动选景（{', '.join(scs)}）" + ("·已排重" if len(set(scs)) == len(scs) else ""))
        else:
            fail(f"plan 失败：{(r.stderr or r.stdout)[-150:]}")

        r = run([sys.executable, cb, "prompt", client])
        d = json.loads(man.read_text(encoding="utf-8"))
        if r.returncode == 0 and all(j["status"] == "prompted" for j in d["jobs"]):
            ok("prompt 全部装配 → prompted")
        else:
            fail(f"prompt 失败：{(r.stderr or r.stdout)[-200:]}")
        for j in d["jobs"]:
            ptxt = (work / j["prompt"]).read_text(encoding="utf-8") if j.get("prompt") else ""
            left = PLACEHOLDER.findall(ptxt)
            if left or not ptxt:
                fail(f"单子 {j['no']} 提示词异常（占位符 {left}）")
            if not j.get("scene_file") or not (ROOT / j["scene_file"]).exists():
                fail(f"单子 {j['no']} scene_file 缺失：{j.get('scene_file')}")

        # prompted 改 shot 两个方向（景别层级）：提示词必失效回 pending；场景按"宽可服务窄"决定保留/清空
        before = json.loads(man.read_text(encoding="utf-8"))["jobs"][0]["scene"]
        run([sys.executable, cb, "set", client, "--no", "01", "--shot", "medium"])
        j1 = json.loads(man.read_text(encoding="utf-8"))["jobs"][0]
        if j1["status"] == "pending" and not j1["prompt"] and before and j1["scene"] == before:
            ok("改 shot 宽→窄：作废提示词回 pending、宽场景保留可服务窄景别（系列感）")
        else:
            fail(f"宽→窄应保留场景却异常（status={j1['status']} prompt={j1['prompt']} scene={j1['scene']} 期望={before}）")
        run([sys.executable, cb, "set", client, "--no", "03", "--scene", "bbsh_field01"])
        run([sys.executable, cb, "set", client, "--no", "03", "--shot", "full"])
        j3 = json.loads(man.read_text(encoding="utf-8"))["jobs"][2]
        if j3["status"] == "pending" and not j3["scene"]:
            ok("改 shot 窄→宽：窄场景撑不起全身 → 清空待重选")
        else:
            fail(f"窄→宽应清空场景却没清（status={j3['status']} scene={j3['scene']}）")

        r = run([sys.executable, cb, "status", client])
        ok("status 可渲染") if r.returncode == 0 else fail("status 渲染失败")

        # #1+#2：relaxed + 两单同场景 → 第2单提示词追加'换构图'句、第1单不加
        run([sys.executable, cb, "set", client, "--reuse", "relaxed"])
        run([sys.executable, cb, "set", client, "--no", "01", "--shot", "closeup", "--scene", "bbsh_field01"])
        run([sys.executable, cb, "set", client, "--no", "02", "--shot", "closeup", "--scene", "bbsh_field01"])
        run([sys.executable, cb, "prompt", client])
        dd = json.loads(man.read_text(encoding="utf-8"))
        jp = {j["no"]: j for j in dd["jobs"]}
        TAG = "同场景·换构图"
        t1 = (work / jp["01"]["prompt"]).read_text(encoding="utf-8") if jp["01"].get("prompt") else ""
        t2 = (work / jp["02"]["prompt"]).read_text(encoding="utf-8") if jp["02"].get("prompt") else ""
        if TAG in t2 and TAG not in t1:
            ok("#1+#2 复用即变构图：同场景第2单加换构图句、第1单不加")
        else:
            fail(f"#2 复用变构图异常（第1单含={TAG in t1} 第2单含={TAG in t2}）")
    finally:
        cleanup()


def check_decouple():
    """四轴拆开·沙滩探针：用临时 catalog+配置卡(beach)装配，验证场景词完全来自配置卡。
    反向：不得含 草地/草坪/花瓣/花径(及花丛/三叶草)；正向：必须含注入的 沙滩/海(防占位符填空假绿)。"""
    print("④b 四轴拆开·沙滩探针(正反双断言)")
    import tempfile, json as _json
    tmp = Path(tempfile.mkdtemp(prefix="ws_probe_"))
    ms = str(SCRIPTS / "match_scene.py")
    GRASS = ["草地", "草坪", "花瓣", "花径", "花丛", "三叶草"]
    BEACH = ["沙滩", "海"]
    try:
        real = json.loads(CATALOG.read_text(encoding="utf-8"))
        probe_scene = {
            "id": "_probe01", "file": "_probe01.jpg", "series": "_probe",
            "composition": "beach", "fits_shot": ["full", "medium", "close", "closeup"],
            "has_foreground_path": False, "has_fg_elements": True, "view_angle": "eye",
            "comp_prompt": "开阔海滩、湿润沙面与海平线、礁石点缀",
            "figure_anchor": {"foot": [0.5, 0.9], "zone": [0.3, 0.5, 0.7, 0.95], "ground_y": 0.9, "max_shot": "full"},
        }
        cat = dict(real); cat["scenes"] = real.get("scenes", []) + [probe_scene]
        catp = tmp / "catalog_probe.json"; catp.write_text(_json.dumps(cat, ensure_ascii=False), encoding="utf-8")
        prof = {"_probe": {
            "scene_label": "黄昏海滩外景", "scene_structure": "海平线、沙滩纹理、礁石与浪花的空间结构",
            "ground_feat": "沙滩/浪线", "ground_feat2": "沙滩或礁石", "color_anchor": "暖金沙色与海蓝",
            "scene_area": "沙滩", "scene_elements": "沙滩与浪花", "overcast_color": "沙滩的清新固有色",
            "overcast_color2": "海色与天光", "dof_scene_full": "海面与远景", "dof_scene_medium": "沙滩海浪",
            "placement_full": "让人物站在湿润沙滩上、拖尾铺在沙面、身后是开阔海平线",
            "placement_medium": "让人物处在沙滩海浪环境中、画面下半部由沙滩与浪花柔和填充",
            "occlusion_fg": "浪花泡沫", "default_key": "warm",
        }}
        profp = tmp / "profiles_probe.json"; profp.write_text(_json.dumps(prof, ensure_ascii=False), encoding="utf-8")
        combined = ""
        for shot, key in [("full", "natural"), ("full", "warm"), ("full", "overcast"), ("medium", "natural")]:
            out = tmp / f"probe_{shot}_{key}.md"
            r = run([sys.executable, ms, "--ref", "--shot", shot, "--key", key, "--subjects", "2",
                     "--series", "_probe", "--scene", "_probe01",
                     "--catalog", str(catp), "--profiles", str(profp), "--out", str(out)])
            if r.returncode != 0 or not out.exists():
                fail(f"沙滩探针 {shot}/{key} 装配失败：{(r.stderr or r.stdout)[-150:]}"); return
            combined += out.read_text(encoding="utf-8") + "\n"
        leaked = [w for w in GRASS if w in combined]
        fail(f"反向断言失败：沙滩探针仍含草坪词 {leaked}（模板/占位符没填干净）") if leaked \
            else ok("反向断言：沙滩探针不含 草地/草坪/花瓣/花径(及花丛/三叶草)")
        missing = [w for w in BEACH if w not in combined]
        fail(f"正向断言失败：沙滩探针缺注入词 {missing}（占位符填空→假绿风险）") if missing \
            else ok("正向断言：沙滩探针含配置卡注入的 沙滩/海")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_shot_blind():
    """⑥ attr_score 景别感知 + 原生优先：拖尾(has_train)只在 full 计分，且原生景别压过属性分。
    回归 SKILL 'medium 别套 path'——防 has_train 把花径全身图顶进 medium/close/closeup。"""
    print("⑥ attr_score 景别感知（has_train 仅 full 计分 + medium 不选 path 图）")
    sys.path.insert(0, str(SCRIPTS))
    import importlib
    cb = importlib.import_module("c_batch")
    # 1) 纯函数：拖尾只在 full 拉开分（花径+2/散花-2），窄景别一律 0
    a, tp, fp = {"has_train": True}, {"supports_train": True}, {"supports_train": False}
    pure_ok = (cb.attr_score(a, tp, "full") == 2 and cb.attr_score(a, fp, "full") == -2
               and all(cb.attr_score(a, tp, s) == 0 and cb.attr_score(a, fp, s) == 0
                       for s in ("medium", "close", "closeup")))
    ok("attr_score：has_train 仅 full 计分、窄景别清零") if pure_ok \
        else fail("attr_score 景别感知失效（has_train 在窄景别仍计分→会把 path 图顶进窄景别）")
    # 2) 集成：medium + has_train 跑真实 catalog 的 auto_pick_scene，选中的必须不是 path 图（属性断言、不押 ID）
    cat = cb.load_catalog()
    d = {"series": "bbsh", "reuse_policy": "relaxed",
         "jobs": [{"no": "01", "shot": "medium", "scene": None,
                   "attrs": {"has_train": True, "view_angle": "eye"}}]}
    pick, why = cb.auto_pick_scene(d, d["jobs"][0], cat)
    if pick and not cat.get(pick, {}).get("has_foreground_path", False):
        ok(f"medium+has_train 选中原生非 path 图 {pick}（{why}）")
    else:
        fail(f"medium+has_train 选中了 path 图 {pick}（has_foreground_path=True）——景别盲未修好")


def check_init_fresh():
    print("⑦ init 一律全新建账（无续跑：重跑清空上次 done/跑飞状态、不串入）")
    from PIL import Image
    cb = str(SCRIPTS / "c_batch.py")
    base = Path(tempfile.mkdtemp(prefix="ws_fresh_"))
    s1 = Path(tempfile.mkdtemp(prefix="ws_fs1_"))
    old = os.environ.get("WBG_WORK_DIR"); os.environ["WBG_WORK_DIR"] = str(base)
    client = "_fresh"; man = base / client / "manifest.json"

    def cleanup():
        os.environ.pop("WBG_WORK_DIR", None)
        if old is not None:
            os.environ["WBG_WORK_DIR"] = old
        for p in (base, s1):
            shutil.rmtree(p, ignore_errors=True)

    try:
        for n in ("aaa", "bbb"):
            Image.new("RGB", (40, 60), (80, 90, 100)).save(s1 / f"{n}.jpg")
        run([sys.executable, cb, "init", client, "--from", str(s1)])
        # 注入"上次跑过"的旧状态：把 job01 标 done（模拟上次跑飞/已完成）
        d = json.loads(man.read_text(encoding="utf-8"))
        d["jobs"][0]["status"] = "done"; d["jobs"][0]["selected"] = "x.png"
        man.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        Image.new("RGB", (40, 60), (200, 50, 50)).save(s1 / "ccc.jpg")   # 文件夹加第 3 张
        r = run([sys.executable, cb, "init", client, "--from", str(s1)])  # 重跑 → 应全新建账
        d2 = json.loads(man.read_text(encoding="utf-8"))
        sts = {j["status"] for j in d2["jobs"]}
        out = r.stdout + r.stderr
        if r.returncode == 0 and len(d2["jobs"]) == 3 and sts == {"pending"} and "已清空" in out:
            ok("重跑=全新建账（3 单全 pending，上次注入的 done 被清、不串入）")
        else:
            fail(f"init 未全新建账：jobs={len(d2['jobs'])} statuses={sts} 清空提示={'已清空' in out}")
    finally:
        cleanup()


def main() -> int:
    # --if-stale：skill 文件自上次通过未变 → 秒过（每次 /wedding-photo-ai 启动用它，改了 skill 才全量跑）
    if "--if-stale" in sys.argv and _stamp_fresh():
        print("✅ selftest 跳过：skill 文件自上次通过未变（--if-stale；改 skill 后会自动重跑）")
        return 0
    print(f"=== wedding-photo-ai 工程自检 @ {ROOT} ===")
    check_compile()
    check_bom()
    check_catalog()
    check_assembly()
    check_decouple()
    check_cbatch()
    check_shot_blind()
    check_init_fresh()
    print("=" * 46)
    if FAILS:
        print(f"❌ {len(FAILS)} 项 FAIL：")
        for f in FAILS:
            print("  -", f)
        return 1
    _stamp_save_pass()   # 通过才记指纹，供下次 --if-stale 跳过
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
