r"""Workflow C·生产化批量层（c_batch）：manifest 状态机。
把"逐张出图 + 逐张QC"做成可记账、命令间状态持久的生产流程（init 一律全新建账、不跨次续跑）；出图仍走现有 run_one.py / grab_last.py（同一 Edge 通道），本脚本不直接碰浏览器。

⛔ 产物落盘（优秀 skill 设计：安装目录只读，运行产物不落 skill）：
  - 只读资产随 skill：scripts / templates / scenes / config（不写）。
  - 中间产物（账本/原片副本/候选/QC/草稿/截图）→ 系统临时目录 <temp>/wedding-photo-ai/<客户>/（用完即弃；WBG_WORK_DIR 可覆盖）。
  - 最终成片 → 用户工作目录 <output_root>/<客户>/（默认 <当前目录>/output；WBG_OUTPUT_ROOT/config paths.outputs/--outdir 可覆盖）。

⛔ 纪律（与 SKILL.md 铁律对齐）：
  - 不是盲跑批量：run 默认一次只处理 1 单（--max 1），出完该单必须 qc → select 才继续（铁律2）。
  - 用户当次发话才出图：run 必须显式带 --send 才会真出图；不带 = 干跑校验机制（铁律3）。

子命令：
  init <client> [--from <文件夹>]                建 manifest（临时工作区）；--from 批量收入整文件夹、逐图建单
  add  <client> --image <路径> [--shot/--subjects/--scene/--attrs]   给既有客户加单张
  set  <client> [--url U] [--key natural|warm|overcast] [--series S] [--reuse relaxed|distinct]
       [--no NN --shot S --subjects 1|2 --scene ID [--candidates N] [--attrs JSON]]
                                                 写回客户级/单子级字段（看图判定后用它写，别手改 JSON；
                                                 prompted/qc_fail 单改 shot/scene/subjects 自动作废回 pending）
  plan <client>                                  排片速览：自动选景+把选中plate/比例参数写进每单 plan（单一真源）
  prompt <client> [--no NN]                      对已填 shot 的单子（自动选景·最配优先+排重）装配提示词
  run  <client> [--no NN] [--max 1] [--send] [--dry]
                                                 逐单出候选（每图自动新开专属对话；exit2 免费重试、exit1 grab_last 补抓、
                                                 候选 md5 查重防复述/陈图、exit3 硬错即停；--dry 强制干跑）
  qc   <client> --no NN                          生成「原图+候选」对比拼图（临时工作区），按手册打分
  select <client> --no NN (--pick N | --fail) [--notes "..."]
                                                 记选片或判废；选片自动检测是否需 Topaz 放大
  collect <client> [--outdir DIR]               已选片归集到 <工作目录>/output/<client>/，规范命名、原生像素
  status <client>                                看全部单子状态

状态流：pending → prompted → awaiting_qc → selected → done
        （qc_fail 三条出路：① set 改 shot/scene/subjects → 自动回 pending 重排；
          ② 直接 prompt 重装配（模板更新后用）；③ 直接 run 重出一轮候选）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import scene_lib  # 场景 plate 共享库解析(UNC优先回退本地) + 成片外置交付根/库名

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ---- 只读资产（随 skill 走，永不写） ----
ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCENES = ROOT / "scenes"
CATALOG = ROOT / "scenes" / "catalog.json"
TPL = ROOT / "templates" / "人物入景_通用块与模板.md"
TPL_REF = ROOT / "templates" / "人物入景_双图暖金版.md"


# ---- 运行产物（不落 skill） ----
def work_dir(client: str) -> Path:
    """每客户的临时工作区：<temp>/wedding-photo-ai/<客户>/（中间产物，用完即弃；WBG_WORK_DIR 可覆盖）。"""
    base = os.environ.get("WBG_WORK_DIR") or str(Path(tempfile.gettempdir()) / "wedding-photo-ai")
    return Path(base) / client


def _wsub(client: str, name: str) -> Path:
    p = work_dir(client) / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def gen_dir(client): return _wsub(client, "generated")
def qc_dir(client): return _wsub(client, "qc")
def prompts_dir(client): return _wsub(client, "prompts")
def input_dir(client): return _wsub(client, "input")
def debug_dir(client): return _wsub(client, "_debug")
def picks_path(client): return work_dir(client) / "picks.jsonl"


SHOT_SET = {"full", "medium", "close", "closeup"}
DEF_CAND = {"full": 1, "medium": 1, "close": 1, "closeup": 1}  # 默认每单 1 张（删除"出满3候选挑一"）；要多张 set --candidates N
SCALE_LABEL = {"full": "全身70-85%", "medium": "腰胯上60-75%", "close": "胸以上", "closeup": "脸肩特写"}
EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".bmp"}
UPSCALE_EDGE = 1900  # 长边低于此像素 → 标记需 Topaz 放大

# #2 复用即变构图：某场景被多单共用时，给"第2+次使用"的单追加此句（概念无关，不写死地貌词，守四轴解耦）
VARIATION_TAG = "【同场景·换构图"
VARIATION_SENTENCE = (
    "【同场景·换构图（本张复用了同一参考场景）】本张与另外几张共用同一张图B参考场景，"
    "请当作\"同一地点的不同取景\"来拍：换一个机位高度/取景角度/人物站位与画面比例"
    "（取景更紧或更松、人物左右移位、前后景占比不同、视角偏侧），"
    "使背景构图与共用此场景的其他张明显不同、不雷同复制；但场景本身的真实地貌与光线基调保持一致。"
)


def mpath(client: str) -> Path:
    return work_dir(client) / "manifest.json"


def load(client: str) -> dict:
    p = mpath(client)
    if not p.exists():
        raise SystemExit(f"找不到 {p}，先跑 init {client}")
    return json.loads(p.read_text(encoding="utf-8"))


def save(client: str, d: dict) -> None:
    p = mpath(client)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _empty_manifest(client: str) -> dict:
    """全新 manifest 骨架（init 建账、add 在无账时自动建账共用，保证字段一致）。"""
    return {
        "client": client,
        "conversation_url": None,   # 兼容字段；每图专属对话在 run 时自动开+固化进各单
        "key": "natural",           # 默认自然写实(忠实贴合plate)；set --key 自然|暖|冷 可改（全册统一一种）
        "series": None,             # set --series 填（全册锁一个场景概念池，如 bbsh；不填=用全部场景）
        "reuse_policy": "relaxed",  # 选景复用策略(默认 relaxed)
        "from_dir": None,           # 本账本来源文件夹绝对路径（防不同工作目录重名串用旧状态；init 对账用）
        "jobs": [],
    }


def _job_skeleton(no: str, fname: str, stem: str) -> dict:
    """单子骨架（init/add 共用，字段一致）。"""
    return {
        "no": no, "input": f"input/{fname}", "orig_name": stem, "src_size": None,
        "subjects": None, "shot": None, "scene": None, "scene_file": None,
        "candidates": None, "prompt": None, "tpl_md5": None, "status": "pending",
        "outputs": [], "selected": None, "needs_upscale": None, "qc_notes": "",
        "attrs": None, "plan": None, "conversation_url": None, "final": None,
    }


# 收图即缩：超大原片(数十MB/数千万像素)会撑爆 set_input_files 的本地读取/上传，且 ChatGPT 反正内部缩图。
# 入库即缩到长边≤MAX_INGEST_EDGE(JPEG q90)——副本可丢、原图不动、景别/取景不变(只改像素体积)，根除整类上传超时。
MAX_INGEST_EDGE = 3072
INGEST_JPEG_Q = 90


def _ingest_image(src: Path, dst_dir: Path) -> tuple[Path, list[int], list[int]]:
    """收图进 dst_dir：长边超 MAX_INGEST_EDGE 就缩(JPEG q90)，否则原样拷。
    返回 (落盘路径, 原始[w,h], 落盘[w,h])。打不开则原样拷贝兜底（让后续流程自然报错）。"""
    try:
        from PIL import Image, ImageOps
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)   # 摆正 EXIF 朝向，避免缩后转向
            ow, oh = im.size
            if max(ow, oh) <= MAX_INGEST_EDGE:
                dst = dst_dir / src.name
                shutil.copy2(src, dst)
                return dst, [ow, oh], [ow, oh]
            scale = MAX_INGEST_EDGE / max(ow, oh)
            nw, nh = max(1, round(ow * scale)), max(1, round(oh * scale))
            dst = dst_dir / (src.stem + ".jpg")
            im.convert("RGB").resize((nw, nh), Image.LANCZOS).save(dst, "JPEG", quality=INGEST_JPEG_Q)
            return dst, [ow, oh], [nw, nh]
    except Exception:
        dst = dst_dir / src.name
        shutil.copy2(src, dst)
        return dst, [], []


def _load_attrs(a):
    """解析 person_attrs：优先 --attrs-file（避开 PS5.1 单引号吞 JSON 引号的陷阱），回退 --attrs 内联。
    返回 dict 或 None（都没给）。非法 JSON 直接停。"""
    af = getattr(a, "attrs_file", None)
    if af:
        p = Path(af)
        if not p.exists():
            raise SystemExit(f"--attrs-file 找不到：{p}")
        raw = p.read_text(encoding="utf-8")
    else:
        raw = getattr(a, "attrs", None)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception as e:
        raise SystemExit(f"attrs 不是合法 JSON：{e}（PS5.1 下别用 --attrs '{{...}}'，改 --attrs-file <json路径>）")


def pick_jobs(d: dict, no: str | None, statuses: set[str]) -> list[dict]:
    out = []
    for j in d["jobs"]:
        if no and j["no"] != no:
            continue
        if j["status"] in statuses:
            out.append(j)
    return out


def tpl_md5() -> str:
    """只哈希生产路径真正使用的双图模板（TPL_REF）。
    文字版 TPL 已不在 c_batch 流程内（prompt 一律 --ref 装配），纳入哈希会让改动死模板虚报'旧模板装配'。"""
    h = hashlib.md5()
    try:
        h.update(TPL_REF.read_bytes())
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


_RANK_CACHE: dict[tuple[str, str | None], list[str]] = {}

# 景别层级（与 match_scene 同一规则）：全身>中景>近景>特写；宽图可借给窄景别，窄图不能撑宽景别。
SHOT_ORDER = {"full": 0, "medium": 1, "close": 2, "closeup": 3}


def can_serve(entry: dict, shot: str) -> bool:
    """plate 能否服务 shot：支持的最宽景别 ≤ 请求景别（宽→窄可借，窄→宽不行）。"""
    idxs = [SHOT_ORDER[f] for f in (entry or {}).get("fits_shot", []) if f in SHOT_ORDER]
    return (min(idxs) if idxs else 99) <= SHOT_ORDER.get(shot, 99)


def rank_candidates(shot: str, series: str | None = None) -> list[str]:
    """调 match_scene --rank-only 拿该景别的排序候选 id（供自动选景排重）；可按 series 限定概念池。"""
    key = (shot, series)
    if key not in _RANK_CACHE:
        cmd = [sys.executable, str(SCRIPTS / "match_scene.py"),
               "--rank-only", "--shot", shot, "--catalog", str(CATALOG)]
        if series:
            cmd += ["--series", series]
        r = subprocess.run(cmd, capture_output=True, text=True)
        _RANK_CACHE[key] = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    return _RANK_CACHE[key]


def attr_score(attrs: dict | None, plate: dict, shot: str | None = None) -> int:
    """person_attrs ↔ plate 标签契合度（手册§八「最配优先」）：分越高越配。
    ⚠️ 景别感知：拖尾只在 full 可见（medium/close/closeup 脚不入镜、根本看不到拖尾），
    故 has_train 仅在 shot=full 时计分——否则它（权重最高 ±2）会把"支持拖尾"的花径全身图
    顶进窄景别，出现 SKILL 明令禁止的"medium 套 path（花径浮腰后）"。"""
    if not attrs or not plate:
        return 0
    s = 0
    if attrs.get("has_train") is True and shot == "full":
        s += 2 if plate.get("supports_train") else -2
    osp, ld = attrs.get("open_space"), plate.get("lead_dir")
    if osp in ("left", "right"):
        if ld == osp:
            s += 2
        elif ld == "center":
            s += 1
        elif ld in ("left", "right"):
            s -= 1
    if attrs.get("view_angle") and plate.get("view_angle") == attrs["view_angle"]:
        s += 1
    if attrs.get("mood") and plate.get("mood") == attrs["mood"]:
        s += 1
    return s


def auto_pick_scene(d: dict, j: dict, cat: dict) -> tuple[str | None, str]:
    """自动选景（手册§八）：原生景别优先 → 最配优先(attr_score) → 排重 → 目录序兜底。
    reuse_policy='distinct'：没用过 > 跨景别复用 > 同景别复用。
    reuse_policy='relaxed'(默认)：跨景别复用同一场景视为与没用过同等可接受（只避免同景别重复）。
    返回 (场景id|None, 选择原因)。"""
    cands = rank_candidates(j["shot"], d.get("series"))
    if not cands:
        return None, "无候选"
    relaxed = d.get("reuse_policy") == "relaxed"
    used: dict[str, set] = {}
    for x in d["jobs"]:
        if x.get("scene") and x["no"] != j["no"]:
            used.setdefault(x["scene"], set()).add(x.get("shot"))
    base = {c: i for i, c in enumerate(cands)}

    def native(c: str) -> int:
        # 原生景别(fits_shot 含该 shot)=0 排前、借来的宽图=1 排后；提为**最高排序键**：
        # 借来的宽图绝不该仅凭某个属性分(如 has_train)就被顶到原生窄图之前（那会 medium 套 path）。
        return 0 if j["shot"] in (cat.get(c, {}).get("fits_shot") or []) else 1

    def reuse_tier(c: str) -> int:
        if c not in used:
            return 0
        if j["shot"] not in used[c]:
            return 0 if relaxed else 1
        return 2

    ordered = sorted(cands, key=lambda c: (native(c), -attr_score(j.get("attrs"), cat.get(c, {}), j["shot"]),
                                           reuse_tier(c), base[c]))
    pick = ordered[0]
    if pick not in used:
        why = "排重·未用过"
    elif j["shot"] not in used[pick]:
        why = "复用·跨景别(relaxed允许)" if relaxed else "复用·已换景别"
    else:
        why = "⚠️候选耗尽·同景别复用，成册请隔开"
    if native(pick):
        why += "·借宽图"
    if j.get("attrs"):
        why += f"·契合分{attr_score(j.get('attrs'), cat.get(pick, {}), j['shot'])}"
    return pick, why


def _md5_file(p: Path) -> str:
    h = hashlib.md5()
    h.update(p.read_bytes())
    return h.hexdigest()


def load_catalog() -> dict:
    """读 catalog → {id: 条目}，给 plan 取 plate 的 figure_anchor/view_angle/lead_dir。"""
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
        return {s["id"]: s for s in data.get("scenes", [])}
    except Exception:
        return {}


def _resolve_plate(j: dict):
    """该单的 plate 绝对路径：优先按场景 id 从共享库解析(UNC·机器无关)，回退本地 skill/scenes/<file>。"""
    plate = None
    if j.get("scene"):
        plate = scene_lib.resolve_plate_by_id(j["scene"])  # 共享库优先
    if (plate is None or not plate.exists()) and j.get("scene_file"):
        cand = (ROOT / j["scene_file"]).resolve()           # 本地回退（scene_file 是 skill 内只读资产）
        if cand.exists():
            plate = cand
    return plate


def img_arg(client: str, j: dict) -> str:
    """双图上传参数：人物原片[,场景plate]（逗号分隔，run_one 支持多图）。
    人物原片在临时工作区；plate 共享库优先、回退本地。任一文件缺失直接停：缺图出图必废+白耗额度。"""
    person = (work_dir(client) / j["input"]).resolve()
    if not person.exists():
        raise SystemExit(f"人物原片缺失：{person}（临时工作区被清了？重新 init/add 收入原片再 run）")
    if j.get("scene") or j.get("scene_file"):
        plate = _resolve_plate(j)
        if plate is None or not plate.exists():
            raise SystemExit(f"场景 plate 缺失：scene={j.get('scene')} / {j.get('scene_file')}\n"
                             f"  共享库不可达且本地无回退。提示词按双图装配，缺 plate 出图必废——"
                             f"确认库可达（{scene_lib.library_root()}）或恢复本地 scenes/ 文件，或重新 prompt 换场景。")
        return f"{person},{plate}"
    return str(person)


def plate_ok(j: dict) -> tuple[bool, str]:
    """出图前校验：已选场景的 plate 必须能解析到真实文件（共享库或本地回退）。
    外置后 plate 是网络依赖；不拦会静默出'只有人物'的单图、白烧共用额度、破双图铁律。"""
    if not j.get("scene") and not j.get("scene_file"):
        return True, ""
    p = _resolve_plate(j)
    if p is not None and p.exists():
        return True, str(p)
    return False, (f"场景 {j.get('scene') or j.get('scene_file')} 的 plate 解析不到（共享库不可达且本地无回退）。\n"
                   f"   先确认库可达：{scene_lib.library_root()}（UNC/共享盘/WBG_LIBRARY_ROOT）或恢复本地 scenes/ 文件")


# ---------- 子命令 ----------

def cmd_init(a):
    # ⛔ 无续跑机制（用户决策 2026-06-17）：init 一律**全新建账**——先清空该客户残留工作区，
    # 杜绝上次运行(含跑飞/已 done)的状态串入造成干扰。每次 /wedding-photo-ai 都是干净一本。
    wd = work_dir(a.client)
    prev = None
    mp = mpath(a.client)
    if mp.exists():
        try:
            prev = len(json.loads(mp.read_text(encoding="utf-8")).get("jobs", []))
        except Exception:
            prev = "?"
    if wd.exists():
        shutil.rmtree(wd, ignore_errors=True)   # 清空旧账本 + 中间产物（不续跑、不对账、不复用）
        if prev is not None:
            print(f"🧹 已清空「{a.client}」上次残留（旧账本 {prev} 单 + 中间产物）——init 一律全新建账、不续跑。")
    src = input_dir(a.client)  # 临时工作区 input/（已清空，全部新收入）
    frm = getattr(a, "from_dir", None)
    abs_from = str(Path(frm).resolve()) if frm else None
    by_stem: dict[str, tuple[str, list[int] | None]] = {}  # 原图 stem(身份) → (落盘名, 原始[w,h])
    if frm:  # 收入图源：单张图(单图入口) 或 整文件夹(批量·只认顶层、不递归)；原文件名 stem=身份
        fsrc = Path(frm)
        if fsrc.is_file():
            if fsrc.suffix.lower() not in EXTS:
                raise SystemExit(f"--from 文件不是支持的图片：{fsrc}（{sorted(EXTS)}）")
            picks = [fsrc]
        elif fsrc.is_dir():
            picks = [f for f in sorted(fsrc.iterdir()) if f.is_file() and f.suffix.lower() in EXTS]
        else:
            raise SystemExit(f"--from 路径不存在：{fsrc}")
        if not picks:
            raise SystemExit(f"{fsrc} 里没有支持的顶层图片（{'/'.join(sorted(EXTS))}）。"
                             "注意：只认顶层文件、不递归子目录；手机 .heic 等需先转 .jpg。")
        scaled = 0
        for f in picks:
            if "," in f.name:
                raise SystemExit(f"文件名含逗号会破坏双图上传参数（run_one 用逗号分隔多图），请改名后重试：{f.name}")
            dpath, owh, dwh = _ingest_image(f, src)   # 工作区已清空 → 全部新收入（超大原片收图即缩）
            by_stem[f.stem] = (dpath.name, owh)
            if owh and dwh and owh != dwh:
                scaled += 1
        print(f"📥 从 {fsrc} 收入 {len(picks)} 张照片"
              + (f"（{scaled} 张超大已缩到长边≤{MAX_INGEST_EDGE}px，防上传超时）" if scaled else ""))

    # ===== 全新建账（无对账、无复用） =====
    if frm:
        items = sorted(by_stem.items())               # 从文件夹建单（身份=原 stem，顺序稳定）
        d = _empty_manifest(a.client); d["from_dir"] = abs_from
        for i, (stem, (nm, owh)) in enumerate(items, 1):
            job = _job_skeleton(f"{i:02d}", nm, stem); job["src_size"] = owh
            d["jobs"].append(job)
        njobs = len(items)
    else:
        files = sorted([f for f in src.iterdir() if f.suffix.lower() in EXTS])
        if not files:
            raise SystemExit(f"没有可建单的原片。用 init {a.client} --from <文件夹或图> 收入，或 add {a.client} --image <图>。")
        bad = [f.name for f in files if "," in f.name]
        if bad:
            raise SystemExit("以下文件名含逗号，会破坏双图上传参数，请改名后重 init：\n  " + "\n  ".join(bad))
        d = _empty_manifest(a.client)
        for i, f in enumerate(files, 1):
            d["jobs"].append(_job_skeleton(f"{i:02d}", f.name, f.stem))
        njobs = len(files)
    save(a.client, d)
    print(f"✅ 已建 manifest：{mpath(a.client)}（{njobs} 单·全新）来源 {abs_from or src}")
    print(f"   中间产物落临时工作区：{work_dir(a.client)}（用完即弃）；成片落 <工作目录>/output/{a.client}/")
    print("下一步：set --series bbsh [--key 暖|冷] → 逐张 set --no NN --shot.. --subjects.. → plan → prompt → run --send")


def cmd_add(a):
    """把单张新原片作为新单 append 进 manifest（每图独立成单、独立对话）。
    无 manifest 时自动建账（全新客户+单图也能直接 add，不必先 init）；可选带 shot/subjects/scene/attrs。"""
    if mpath(a.client).exists():
        d = load(a.client)
    else:
        d = _empty_manifest(a.client)   # 全新客户+单图：自动建账，消除"文档说先 init、init 又要先有图"的入口错位
        print(f"（{a.client} 无 manifest，自动建账：{mpath(a.client)}）")
    src = Path(a.image)
    if not src.exists():
        raise SystemExit(f"找不到图片：{src}")
    if "," in src.name:
        raise SystemExit(f"文件名含逗号会破坏双图上传参数，请改名后再 add：{src.name}")
    in_dir = input_dir(a.client)
    if (in_dir / src.name).exists() or (in_dir / (src.stem + ".jpg")).exists():
        raise SystemExit(f"工作区 input 里已有同名文件（{src.stem}），换名或先处理旧单。")
    nos = [int(j["no"]) for j in d["jobs"] if str(j["no"]).isdigit()]
    no = f"{(max(nos) + 1) if nos else 1:02d}"
    dpath, owh, dwh = _ingest_image(src, in_dir)   # 超大原片收图即缩，防上传超时
    if owh and dwh and owh != dwh:
        print(f"  超大原片已缩到长边≤{MAX_INGEST_EDGE}px（{owh}→{dwh}）")
    attrs = _load_attrs(a)
    job = _job_skeleton(no, dpath.name, src.stem)
    job["src_size"] = owh
    job.update({"subjects": a.subjects, "shot": a.shot, "scene": a.scene, "attrs": attrs})
    if a.scene:
        cat = load_catalog()
        if cat and a.scene not in cat:
            raise SystemExit(f"catalog 里没有场景 id={a.scene}")
        ent = cat.get(a.scene, {})
        job["scene_file"] = f"scenes/{ent.get('file', a.scene + '.jpg')}"
    d["jobs"].append(job)
    save(a.client, d)
    print(f"✅ 已加单 {no} ← {src.name}  shot={a.shot or '待set'} subjects={a.subjects or '待set'} scene={a.scene or '自动选'}")
    print(f"   下一步：plan {a.client} → prompt {a.client} --no {no} → run {a.client} --no {no} --send")


def cmd_set(a):
    d = load(a.client)
    changed = False
    if a.url:
        d["conversation_url"] = a.url
        changed = True
    if a.key:
        new_key = {"golden": "warm", "暖": "warm", "cool": "overcast", "冷": "overcast",
                   "自然": "natural", "写实": "natural", "原色": "natural", "real": "natural"}.get(a.key, a.key)
        # 消歧（别名脚坑）：用户口中的"冷调/自然"多指 natural(忠实贴合plate)，不是 overcast(蓝冷调日光)。
        if a.key in ("冷", "cool") or new_key == "overcast":
            print("ℹ️ --key=overcast＝清冷蓝调自然日光（白平衡压到微冷 6000-6500K）。"
                  "若你想要的是『忠实贴合plate本身真实色调、消除人景色差』的自然写实，请改用 --key natural。")
        if new_key != d.get("key"):
            stale = [j["no"] for j in d["jobs"] if j["status"] == "prompted"]
            if stale:
                print(f"⚠️ 基调改为 {new_key}：单子 {','.join(stale)} 的提示词是旧基调装配的，请重新 prompt"
                      "（全册基调应一次定死，别中途换）")
        d["key"] = new_key
        changed = True
    if a.series:
        if a.series != d.get("series"):
            stale = [j["no"] for j in d["jobs"] if j["status"] == "prompted"]
            if stale:
                print(f"⚠️ 概念池改为 {a.series}：单子 {','.join(stale)} 已按旧池选景装配，请检查 scene 或重新 prompt")
        d["series"] = a.series
        changed = True
    if a.reuse:
        d["reuse_policy"] = a.reuse
        changed = True
        print("✅ 选景复用策略 = " + a.reuse +
              ("（允许跨景别复用同一场景；复用的单 prompt 时自动加'换构图'句）" if a.reuse == "relaxed"
               else "（尽量不重样）"))
        print("  注：已选景的单不会自动改场景；要让其按新策略重选，set 改 shot 或清 scene 后重新 prompt。")
    if a.no:
        job = next((j for j in d["jobs"] if j["no"] == a.no), None)
        if not job:
            raise SystemExit(f"没有单子 no={a.no}")
        plan_change = ((a.shot and a.shot != job["shot"])
                       or (a.scene and a.scene != job["scene"])
                       or (a.subjects and a.subjects != job["subjects"]))
        if plan_change and job["status"] in {"awaiting_qc", "selected", "done"}:
            raise SystemExit(f"单子 {a.no} 状态={job['status']}：已出候选/已选片，不允许直接改 shot/scene/subjects。\n"
                             f"  要改打法先判废：python c_batch.py select {a.client} --no {a.no} --fail --notes \"原因\"")
        if a.shot:
            if a.shot not in SHOT_SET:
                raise SystemExit(f"--shot 必须是 {sorted(SHOT_SET)}")
            job["shot"] = a.shot
            changed = True
        if a.subjects:
            job["subjects"] = a.subjects
            changed = True
        if a.scene:
            cat = load_catalog()
            if cat and a.scene not in cat:
                raise SystemExit(f"catalog 里没有场景 id={a.scene}（查 scenes\\catalog.json，或先扩库）")
            if not cat:
                print("⚠️ catalog.json 读不到，跳过场景校验")
            entry = cat.get(a.scene, {})
            plate = SCENES / entry.get("file", a.scene + ".jpg")
            if not plate.exists() and not scene_lib.resolve_plate_by_id(a.scene):
                print(f"⚠️ plate 解析不到（本地 {plate} 无、共享库也没命中），run 前请恢复或确认库可达。")
            chk_shot = a.shot or job["shot"]
            if chk_shot and entry and not can_serve(entry, chk_shot):
                print(f"⚠️ 场景 {a.scene} 偏窄（fits_shot={entry.get('fits_shot')}），可能撑不起更宽的 {chk_shot}"
                      "（景深易塌/穿帮，自检留意）")
            dup = [j2["no"] for j2 in d["jobs"] if j2["scene"] == a.scene and j2["no"] != a.no]
            if dup:
                print(f"⚠️ 场景 {a.scene} 已被单子 {','.join(dup)} 占用（排片规则：复用须换景别、成册隔开）")
            job["scene"] = a.scene
            if entry:
                job["scene_file"] = f"scenes/{entry.get('file', a.scene + '.jpg')}"
            changed = True
        if a.candidates:
            job["candidates"] = a.candidates
            changed = True
        _av = _load_attrs(a)
        if _av is not None:
            job["attrs"] = _av
            changed = True
        if plan_change and job["status"] in {"prompted", "qc_fail"}:
            old = job["status"]
            job["status"] = "pending"
            job["prompt"], job["tpl_md5"] = None, None
            job["outputs"], job["selected"], job["needs_upscale"] = [], None, None
            if a.shot and job["scene"] and not a.scene:
                ent = load_catalog().get(job["scene"], {})
                if ent and not can_serve(ent, a.shot):
                    print(f"  场景 {job['scene']} 偏窄、撑不起更宽的 {a.shot}，已清空待自动重选")
                    job["scene"], job["scene_file"] = None, None
            print(f"单子 {a.no}：{old} → pending（旧提示词/候选记录已作废，重新 prompt 即可）")
    if not changed:
        print("没有要写的字段。用 --url/--key/--series/--reuse 或 --no + --shot/--subjects/--scene/--candidates/--attrs")
    else:
        save(a.client, d)
        print("✅ 已写回 manifest")


def cmd_prompt(a):
    d = load(a.client)
    if not d.get("key"):
        raise SystemExit("manifest 还没定全册基调：先 set --key natural|warm|overcast（默认 natural，全册统一一种）")
    todo = pick_jobs(d, a.no, {"pending", "qc_fail"})
    if not todo:
        print("没有待装配的单子（pending/qc_fail）。")
        return
    h = tpl_md5()
    cat = load_catalog()
    for j in todo:
        if not j["shot"]:
            print(f"跳过 {j['no']}：shot 未填（先 set --shot）")
            continue
        if not j["scene"]:
            pick, why = auto_pick_scene(d, j, cat)
            if not pick:
                print(f"跳过 {j['no']}：catalog 里没有适配 {j['shot']} 的场景")
                continue
            j["scene"] = pick
            print(f"  自动选景 {j['no']} → {pick}（{why}）")
        subj = j.get("subjects") or 2
        if not j.get("subjects"):
            print(f"  ⚠️ {j['no']} 未填 subjects，默认按双人(2)装配；单人请先 set --subjects 1 再 prompt")
        outp = prompts_dir(a.client) / f"{a.client}_{j['no']}.md"
        cmd = [sys.executable, str(SCRIPTS / "match_scene.py"),
               "--ref", "--shot", j["shot"], "--key", d["key"],
               "--subjects", str(subj), "--scene", j["scene"], "--out", str(outp)]
        r = subprocess.run(cmd)
        if r.returncode != 0:
            print(f"❌ {j['no']} 装配失败（看上方 match_scene 报错）")
            continue
        j["prompt"] = f"prompts/{a.client}_{j['no']}.md"   # 相对临时工作区
        j["scene_file"] = f"scenes/{scene_file(j['scene'])}"
        j["tpl_md5"] = h
        if j["status"] == "qc_fail":
            j["outputs"], j["selected"], j["needs_upscale"] = [], None, None
        j["status"] = "prompted"
        print(f"✅ {j['no']} 双图提示词就绪 → {outp.name}  场景={j['scene']}→{j['scene_file']}  (tpl_md5={h})")
    # #2 复用即变构图：某场景被多单共用 → 给"第2+次使用"的单尾部追加换构图句（幂等）。
    scene_order: dict[str, list[str]] = {}
    for x in sorted(d["jobs"], key=lambda y: y["no"]):
        if x.get("scene"):
            scene_order.setdefault(x["scene"], []).append(x["no"])
    appended = []
    for j in todo:
        if j.get("status") != "prompted" or not j.get("prompt") or not j.get("scene"):
            continue
        order = scene_order.get(j["scene"], [])
        if j["no"] in order and order.index(j["no"]) >= 1:
            pf = work_dir(a.client) / j["prompt"]
            txt = pf.read_text(encoding="utf-8")
            if VARIATION_TAG not in txt:
                pf.write_text(txt.rstrip("\n") + "\n\n" + VARIATION_SENTENCE + "\n", encoding="utf-8")
                appended.append(j["no"])
    if appended:
        print(f"  #2 复用即变构图：单 {','.join(appended)} 与他单共用场景，已追加'换构图'句（同地点不同取景）。")
    save(a.client, d)


def cmd_plan(a):
    """排片速览：逐单(自动)选景、把 选中plate+比例参数+低置信 写进每单 plan 字段(单一真源)，并渲染成表。"""
    d = load(a.client)
    cat = load_catalog()
    rows = []
    for j in d["jobs"]:
        if not j["shot"]:
            continue
        if not j["scene"]:
            pick, _why = auto_pick_scene(d, j, cat)
            if pick:
                j["scene"] = pick
                j["scene_file"] = f"scenes/{scene_file(pick)}"
        plate = cat.get(j["scene"] or "", {})
        fa = plate.get("figure_anchor") or {}
        conf = (j.get("attrs") or {}).get("confidence") or {}
        low = [k for k, v in conf.items() if v == "low"]
        j["plan"] = {
            "scene": j["scene"], "scene_file": j.get("scene_file"),
            "view_angle": plate.get("view_angle"), "lead_dir": plate.get("lead_dir"),
            "max_shot": fa.get("max_shot"), "scale": SCALE_LABEL.get(j["shot"]),
            "subjects": j.get("subjects"), "low_conf": low,
            "backdrop": plate.get("backdrop"),   # 背景类型(open/hills/none)：供整册背景一致性过目
        }
        rows.append(j)
    save(a.client, d)
    print(f"客户 {d['client']} | 概念 {d.get('series') or '未定'} | 基调 {d.get('key') or '默认natural'} | 共 {len(rows)} 单")
    print(f"{'no':<4}{'shot':<8}{'subj':<5}{'scene':<18}{'机位':<6}{'走向':<7}{'背景':<7}{'占比':<13}{'低置信'}")
    for j in rows:
        p = j["plan"]
        print(f"{j['no']:<4}{(j['shot'] or '-'):<8}{str(p['subjects'] or '-'):<5}{(p['scene'] or '-'):<18}"
              f"{(p['view_angle'] or '-'):<6}{(p['lead_dir'] or '-'):<7}{(p.get('backdrop') or '-'):<7}"
              f"{(p['scale'] or '-'):<13}{(','.join(p['low_conf']) if p['low_conf'] else '-')}")
    bks = [j["plan"].get("backdrop") for j in rows if j["plan"].get("backdrop")]
    if len(set(bks)) > 1:
        from collections import Counter
        print("⚠️ 整册背景不一致：" + "、".join(f"{k}×{v}" for k, v in Counter(bks).items())
              + "（'像同一次拍摄'靠背景一致；open/hills/none 混排会像换了外景地——过目时统一或隔开）")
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


def cmd_run(a):
    d = load(a.client)
    if a.dry:
        a.send = False  # --dry 永远干跑，即使误带了 --send
    todo = pick_jobs(d, a.no, {"prompted", "qc_fail"})[: max(1, a.max)]
    if not todo:
        print("没有可跑的单子（prompted/qc_fail）。先 prompt，或确认 --no。")
        return
    if getattr(a, "fresh_convo", False):  # 串味自愈：清掉旧专属对话，在全新干净对话里重出
        for j in todo:
            j["conversation_url"] = None
        save(a.client, d)
        print("🧹 --fresh-convo：已清掉选中单的旧专属对话，本轮在全新对话出图（串味/跑飞自愈）。")
    os.environ["WBG_DEBUG_DIR"] = str(debug_dir(a.client))  # run_one 截图落临时工作区，不污染 skill
    gen = gen_dir(a.client)
    wd = work_dir(a.client)
    h = tpl_md5()
    if not a.send:
        # 干跑：只对第一单填词截图、不发送、不耗额度、不改状态
        j = next((x for x in todo if x.get("prompt") and (wd / x["prompt"]).exists()), None)
        if not j:
            print("没有带可用提示词的单子（先 prompt）。")
            return
        ok, msg = plate_ok(j)
        if not ok:
            raise SystemExit(f"❌ 单子 {j['no']}：{msg}")
        cmd = [sys.executable, str(SCRIPTS / "run_one.py"),
               img_arg(a.client, j), str((wd / j["prompt"]).resolve()),
               str(gen / f"{a.client}_{j['no']}_dry.png")]
        if j.get("conversation_url"):
            cmd += ["--url", j["conversation_url"]]
        _run_once(cmd)
        print(f"（干跑完成：看 {debug_dir(a.client)}\\before_send.png 确认词已填。正式出图加 --send。）")
        return
    hard_fail = False
    for j in todo:
        if not j.get("prompt") or not (wd / j["prompt"]).exists():
            print(f"跳过 {j['no']}：提示词文件缺失（重新 prompt）")
            continue
        ok, msg = plate_ok(j)
        if not ok:
            print(f"❌ 跳过单子 {j['no']}：{msg}\n   为防静默出单图/浪费共用额度，未发送。修好库可达或恢复文件后重跑。")
            continue
        if j.get("tpl_md5") and j["tpl_md5"] != h:
            print(f"⚠️ {j['no']} 的提示词是旧模板装配的（{j['tpl_md5']} ≠ 当前 {h}），建议先重新 prompt 再出图")
        n = j.get("candidates") or DEF_CAND[j["shot"]]
        jurl = j.get("conversation_url")
        print(f"=== 单子 {j['no']}（{j['shot']} / {j['scene']}）出 {n} 张候选 — 本图专属对话(防串味) ===")
        # 查重底：上传素材（人物/plate）的 md5 也算"已见"，防补抓误抓素材图
        seen: dict[str, str] = {}
        for part in img_arg(a.client, j).split(","):
            try:
                seen[_md5_file(Path(part))] = "上传素材(人物原片/plate)"
            except Exception:
                pass
        outs = []
        for i in range(1, n + 1):
            name = f"{a.client}_{j['no']}_c{i}.png"
            dest = gen / name
            cmd = [sys.executable, str(SCRIPTS / "run_one.py"),
                   img_arg(a.client, j), str((wd / j["prompt"]).resolve()), str(dest), "--send"]
            before = set()
            if jurl:
                cmd += ["--url", jurl]              # 复用本图已开的专属对话
            else:
                before = _cdp_convo_urls()
                cmd += ["--new"]                    # 本图首张：新开专属对话
            rc = _run_once(cmd)
            if rc == 2:
                print("  exit 2：发送未确认提交，免费重试一次…")
                rc = _run_once(cmd)
            if rc == 1:
                print("  exit 1：轮询超时，grab_last 补抓…")
                subprocess.run([sys.executable, str(SCRIPTS / "grab_last.py"), str(dest)])
            elif rc == 3:
                print("  ❌ exit 3：硬错误（通道/文件/页面结构），停止本轮批量，先排障（看上方报错与 _debug 截图）")
                hard_fail = True
                break
            if not jurl:  # 首张 --new 后捕获并固化本图对话 URL
                newu = sorted(_cdp_convo_urls() - before)
                if newu:
                    jurl = j["conversation_url"] = newu[-1]
                    save(a.client, d)
                    print(f"  本图专属对话已固化 → {jurl}")
            if dest.exists():
                dg = _md5_file(dest)
                if dg in seen:
                    dup = gen / (name[:-4] + "_dup.png")
                    dest.replace(dup)
                    print(f"  ⚠️ 候选 {i}/{n} 与「{seen[dg]}」内容完全相同（复述旧图/补抓陈图），已改名 {dup.name}、不计入候选")
                else:
                    seen[dg] = name
                    outs.append(name)
                    print(f"  ✅ 候选 {i}/{n}：{name}")
            else:
                print(f"  ❌ 候选 {i}/{n} 未拿到文件（看 _debug 截图诊断）")
        j["outputs"] = outs
        j["status"] = "awaiting_qc" if outs else "prompted"
        save(a.client, d)
        if outs:
            print(f"→ 该单出完，请立即 QC（铁律2）：python c_batch.py qc {a.client} --no {j['no']}")
        else:
            print("→ 本轮没有有效候选，状态回 prompted，排障后重跑。")
        if hard_fail:
            break


def cmd_qc(a):
    d = load(a.client)
    j = next((x for x in d["jobs"] if x["no"] == a.no), None)
    if not j:
        raise SystemExit(f"没有单子 no={a.no}")
    if not j["outputs"]:
        raise SystemExit("该单还没有候选（先 run）")
    out = qc_dir(a.client) / f"{a.client}_{a.no}_qc.jpg"
    gen = gen_dir(a.client)
    imgs = [str((work_dir(a.client) / j["input"]).resolve())] + [str(gen / o) for o in j["outputs"]]
    # 传 shot+subjects：qc_sheet 据此加一排"脸部放大"对比（脸漂是最高频判项，一张图看全身+脸、agent 不必再现写裁图脚本）
    cmd = [sys.executable, str(SCRIPTS / "qc_sheet.py"), str(out),
           "--shot", j.get("shot") or "full", "--subjects", str(j.get("subjects") or 2)] + imgs
    rc = subprocess.run(cmd).returncode
    if rc != 0:
        raise SystemExit("拼 QC 对比图失败")
    print(f"✅ QC 对比图（含脸部放大排）：{out} —— 只需 Read 这一张做 QC，别再逐图/裁图重复读")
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
        print(f"已判废 {a.no}。出路：① set --no {a.no} --shot/--scene/--subjects 改打法（自动回 pending 再 prompt）；"
              "② 直接 prompt 重装配（模板更新后用）；③ 直接 run 重出一轮候选。")
        return
    if not a.pick:
        raise SystemExit("要么 --pick N 选片，要么 --fail 判废")
    name = f"{a.client}_{a.no}_c{a.pick}.png"
    if j["outputs"] and name not in j["outputs"]:
        raise SystemExit(f"候选 {name} 不在该单的有效候选里：{j['outputs']}\n"
                         "  （--pick 按文件名里的 cN 填；被查重剔除的 *_dup 不可选）")
    p = gen_dir(a.client) / name
    if not p.exists():
        raise SystemExit(f"找不到候选文件 {p}")
    with Image.open(p) as im:
        long_edge = max(im.size)
    j["selected"] = name
    j["needs_upscale"] = bool(long_edge < UPSCALE_EDGE)
    j["status"] = "selected"
    try:
        pp = picks_path(a.client); pp.parent.mkdir(parents=True, exist_ok=True)
        rec = {"no": a.no, "shot": j.get("shot"), "subjects": j.get("subjects"),
               "scene": j.get("scene"), "attrs": j.get("attrs"),
               "candidates": j.get("outputs", []), "picked": name, "scores": None}
        with open(pp, "a", encoding="utf-8") as f:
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
    stem = j.get("orig_name") or Path(j["input"]).stem
    lib = scene_lib.library_label() or (d.get("series") or "lib")
    key = KEY_LABEL.get(d.get("key") or "natural", d.get("key") or "natural")
    return f"{stem}__{lib}__{key}__final.png"


def cmd_collect(a):
    d = load(a.client)
    root = getattr(a, "outdir", None) or scene_lib.output_root()   # 默认 <工作目录>/output；不落 skill
    dst = Path(root) / d["client"]
    dst.mkdir(parents=True, exist_ok=True)
    gen = gen_dir(a.client)
    done, ups = [], []
    for j in d["jobs"]:
        if j["status"] != "selected":
            continue
        src = gen / j["selected"]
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


def cmd_status(a):
    d = load(a.client)
    convo = sum(1 for j in d["jobs"] if j.get("conversation_url"))
    print(f"客户 {d['client']} | 基调 {d.get('key') or '未定'} | 对话=每图独立（已开 {convo}/{len(d['jobs'])}）")
    print(f"工作区(中间产物) {work_dir(a.client)}")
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
    p.add_argument("--from", dest="from_dir", help="把该路径下图片收进临时工作区 input/ 再逐图建单；可为单张图(单图入口)或整文件夹(批量)")
    p.add_argument("--fresh", action="store_true", help="（保留兼容·已无额外作用：init 现一律全新建账、每次都自动清空重来）")
    p = sub.add_parser("add"); p.add_argument("client"); p.add_argument("--image", required=True, help="单张新原片路径（无 manifest 时自动建账）")
    p.add_argument("--shot"); p.add_argument("--subjects", type=int, choices=[1, 2])
    p.add_argument("--scene"); p.add_argument("--attrs", help="person_attrs JSON 内联（PS5.1 会吞引号→改用 --attrs-file）")
    p.add_argument("--attrs-file", dest="attrs_file", help="从 JSON 文件读 person_attrs（避开 PS5.1 引号陷阱，首选）")
    p = sub.add_parser("set"); p.add_argument("client")
    p.add_argument("--url"); p.add_argument("--series"); p.add_argument("--key", choices=["warm", "overcast", "natural",
                   "golden", "cool", "暖", "冷", "自然", "写实", "原色", "real"])
    p.add_argument("--no"); p.add_argument("--shot"); p.add_argument("--subjects", type=int, choices=[1, 2])
    p.add_argument("--scene"); p.add_argument("--candidates", type=int)
    p.add_argument("--reuse", choices=["relaxed", "distinct"],
                   help="选景复用策略：relaxed=允许跨景别复用同一场景+复用即自动变构图(默认)；distinct=尽量不重样")
    p.add_argument("--attrs", help="person_attrs JSON 内联（PS5.1 会吞单引号里的引号→改用 --attrs-file）")
    p.add_argument("--attrs-file", dest="attrs_file", help="从 JSON 文件读 person_attrs（避开 PS5.1 引号陷阱，首选）")
    p = sub.add_parser("plan"); p.add_argument("client")
    p = sub.add_parser("prompt"); p.add_argument("client"); p.add_argument("--no")
    p = sub.add_parser("run"); p.add_argument("client"); p.add_argument("--no")
    p.add_argument("--max", type=int, default=1); p.add_argument("--send", action="store_true",
                   help="真出图（不带=干跑：只填词截图不发送）")
    p.add_argument("--dry", action="store_true", help="强制干跑（即使误带了 --send 也不发送）")
    p.add_argument("--fresh-convo", dest="fresh_convo", action="store_true",
                   help="重出前清掉该图旧专属对话→在全新干净对话出图（串味/跑飞自愈用）")
    p = sub.add_parser("qc"); p.add_argument("client"); p.add_argument("--no", required=True)
    p = sub.add_parser("select"); p.add_argument("client"); p.add_argument("--no", required=True)
    p.add_argument("--pick", type=int); p.add_argument("--fail", action="store_true"); p.add_argument("--notes")
    p = sub.add_parser("collect"); p.add_argument("client")
    p.add_argument("--outdir", help="成片输出根(覆盖 默认<工作目录>/output / config paths.outputs / WBG_OUTPUT_ROOT)")
    p = sub.add_parser("status"); p.add_argument("client")

    a = ap.parse_args()
    return {"init": cmd_init, "add": cmd_add, "set": cmd_set, "plan": cmd_plan, "prompt": cmd_prompt,
            "run": cmd_run, "qc": cmd_qc, "select": cmd_select, "collect": cmd_collect,
            "status": cmd_status}[a.cmd](a) or 0


if __name__ == "__main__":
    raise SystemExit(main())
