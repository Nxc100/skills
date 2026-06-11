r"""Workflow C·人物入景：按景别从场景目录选图 + 装配好提示词（不联网、不调用视觉）。
景别(full/medium/close/closeup)由 Claude Code 看人物原片判定后传入；本脚本只做"查表选图 + 拼提示词"。

两种模板：
  默认（文字版）：人物入景_通用块与模板.md —— 只传人物、场景走文字重生成。
  --ref（双图暖金版）：人物入景_双图暖金版.md —— 图A人物 + 图B真实场景plate 双图上传，
                       黄金时刻侧逆光重打光、浅景深、电影调色、解剖锁脸（实测更协调、有光影）。

用法：
  # 文字版（旧行为，兼容）
  python match_scene.py --shot full --key overcast [--scene id] [--out ..\output\prompts\06.md]
  # 双图暖金版（推荐）：装配双图提示词 + 打印要一起上传的 plate 路径
  python match_scene.py --ref --shot full --key warm --subjects 2 [--scene id] [--out ...]
  # 只列某景别的排序候选 id（供 c_batch 排重选景，不需 --key）
  python match_scene.py --rank-only --shot medium
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path
import scene_lib  # 场景 plate 统一从共享素材库解析（外置，不随 skill 走）

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "人物入景_通用块与模板.md"
TEMPLATE_REF = ROOT / "templates" / "人物入景_双图暖金版.md"
CATALOG = ROOT / "scenes" / "catalog.json"
SCENES_DIR = ROOT / "scenes"


def _section(text: str, tag: str, src: str = "模板") -> str:
    m = re.search(rf"==={re.escape(tag)}===\s*\n(.*?)\n===/{re.escape(tag)}===", text, re.S)
    if not m:
        raise SystemExit(f"{src}缺少区块 ==={tag}===，请检查模板文件")
    return m.group(1).strip()


def load_shots(text: str) -> dict:
    shots = {}
    for line in _section(text, "SHOTS").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = [x.strip() for x in line.split("|")]
        if len(p) >= 6:  # shot|name|aspect|visible|dof|placement
            shots[p[0]] = dict(name=p[1], aspect=p[2], visible=p[3], dof=p[4], placement=p[5])
    return shots


# 选图排序：full 优先有前景引导路径且构图为长路径；medium 优先散花/花海；近景/特写任意。
RANK = {
    "full":    lambda s: (0 if s.get("has_foreground_path") else 1,
                          0 if s.get("composition") in ("long_path_Scurve", "straight_path") else 1),
    "medium":  lambda s: (0 if s.get("composition") in ("scattered_petals", "dense_field") else 1, 0),
    "close":   lambda s: (0, 0),
    "closeup": lambda s: (0, 0),
}


def proportion_clauses(chosen: dict, shot_key: str) -> dict:
    """把场景侧 figure_anchor/view_angle/has_fg_elements + 景别 → 【人景比例·透视】块的具体子句。
    这是 v2.1 的"标签→提示词映射"在装配层的落地（仅描述人物站位/占比/接地/机位，场景长相交给图B）。"""
    fa = chosen.get("figure_anchor") or {}
    foot = fa.get("foot") or [0.5, 0.9]
    fx = foot[0]
    gy = fa.get("ground_y", foot[1])
    xside = "偏左" if fx < 0.4 else ("偏右" if fx > 0.6 else "居中")
    yband = "下三分之一" if gy > 0.66 else ("中部偏下" if gy > 0.45 else "中部")
    anchor = (f"把人物安置在画面{xside}的可信站立区、脚部／裙摆接地线落在画面{yband}、"
              f"与地面有合理接触并落下柔和接地阴影")
    va = chosen.get("view_angle", "eye")
    horizon = {
        "eye": "机位平视、视平线约在画面中部，近大远小自然真实",
        "high": "机位略带俯视（与图B一致）、地面占画面主体，人物从略高角度被自然收入、不变形",
        "low": "机位略带仰视、视平线偏低，仰角不夸张",
    }.get(va, "机位平视、视平线约在画面中部")
    scale = {
        "full": "全身完整入镜、含完整裙摆／拖尾，人物约占画面高度 70–85%",
        "medium": "约腰／胯以上、脚不入镜，人物约占画面高度 60–75%",
        "close": "胸部以上、头肩胸占画面主体",
        "closeup": "脸部与肩颈紧凑特写",
    }.get(shot_key, "按景别合理占比")
    occ = (chosen.get("has_fg_elements") is True)
    occlusion = ("让前景的花瓣／草叶自然遮挡裙摆最下缘，增强真实前后层次与“踩进场景”的实拍感"
                 if occ else "前景无需额外遮挡物，保持人物脚下干净自然")
    return {"ANCHOR_CLAUSE": anchor, "HORIZON_CLAUSE": horizon,
            "SCALE_CLAUSE": scale, "OCCLUSION_CLAUSE": occlusion}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", required=True, choices=["full", "medium", "close", "closeup"])
    ap.add_argument("--key", default="natural",
                    choices=["warm", "overcast", "natural",
                             "golden", "cool", "暖", "冷", "自然", "写实", "原色", "real"],
                    help="光线基调（默认 natural 自然写实/SHENBAI 调）：natural/自然/写实/原色=自然写实·贴合素材真实色调（默认）；warm/golden/暖=暖金黄昏侧逆光；overcast/cool/冷=清新微冷")
    ap.add_argument("--catalog", default=str(CATALOG))
    ap.add_argument("--series", default=None, help="只用该 series 的场景（一本相册一个概念池，如 bbsh）")
    ap.add_argument("--scene", default=None, help="强制指定场景 id（不想用自动选图时）")
    ap.add_argument("--n", type=int, default=3, help="打印候选数")
    ap.add_argument("--out", default=None, help="把装配好的提示词写到这个 .md")
    ap.add_argument("--ref", action="store_true",
                    help="双图·真实场景参考·暖金版（输出双图提示词 + 要上传的 plate 路径）")
    ap.add_argument("--subjects", type=int, choices=[1, 2], default=2, help="--ref 时人数(1单人/2双人)")
    ap.add_argument("--rank-only", dest="rank_only", action="store_true",
                    help="只打印该景别的排序候选 id（每行一个，供 c_batch 排重选景）")
    a = ap.parse_args()
    # 暖/冷别名归一：golden/暖→warm，cool/冷→overcast
    if a.key:
        a.key = {"golden": "warm", "暖": "warm", "cool": "overcast", "冷": "overcast",
                 "自然": "natural", "写实": "natural", "原色": "natural", "real": "natural"}.get(a.key, a.key)

    data = json.loads(Path(a.catalog).read_text(encoding="utf-8"))
    scenes = data.get("scenes", data if isinstance(data, list) else [])
    if a.series:
        scenes = [s for s in scenes if s.get("series") == a.series]
    cands = sorted([s for s in scenes if a.shot in s.get("fits_shot", [])], key=RANK[a.shot])

    # 只列排序候选 id（给 c_batch 排重选景用，不需模板/基调）
    if a.rank_only:
        for s in cands:
            print(s.get("id"))
        return 0

    if not a.key:
        raise SystemExit("需要 --key warm|overcast（除非用 --rank-only）")

    tpl_path = TEMPLATE_REF if a.ref else TEMPLATE
    src = tpl_path.name
    tpl = tpl_path.read_text(encoding="utf-8")
    skeleton = _section(tpl, "SKELETON", src)
    key_block = _section(tpl, f"KEY:{a.key}", src)
    shots = load_shots(tpl)
    shot = shots.get(a.shot)
    if not shot:
        raise SystemExit(f"模板 SHOTS 里没有 {a.shot}")

    if a.scene:
        chosen = next((s for s in scenes if s.get("id") == a.scene), None)
        if not chosen:
            raise SystemExit(f"目录里找不到场景 id={a.scene}")
    elif cands:
        chosen = cands[0]
    else:
        raise SystemExit(f"目录里没有适配 {a.shot} 的场景，请先在 catalog.json 补 fits_shot 标签。")

    print(f"景别={a.shot} 基调={a.key}{' 双图ref' if a.ref else ''} → 场景候选（默认取第1个★，要换用 --scene <id>）：")
    for s in (cands[:a.n] or [chosen]):
        mark = "★" if s.get("id") == chosen.get("id") else " "
        print(f"  {mark} {s.get('id')}  [{s.get('composition')}]  {s.get('notes', '')}")

    comp = (chosen.get("comp_prompt") or "").strip()
    if not comp:
        print(f"⚠️ 场景 {chosen.get('id')} 没填 comp_prompt，请到 catalog.json 补（构图描述、删掉光照句）。")

    prompt = (skeleton
              .replace("{SHOT_NAME}", shot["name"])
              .replace("{ASPECT}", shot["aspect"])
              .replace("{VISIBLE_RANGE}", shot["visible"])
              .replace("{DOF_CLAUSE}", shot["dof"])
              .replace("{PLACEMENT_CLAUSE}", shot["placement"])
              .replace("{SCENE_COMP}", comp)
              .replace("{KEY_BLOCK}", key_block))

    if a.ref:
        # 双图版：填人数相关占位
        prompt = (prompt
                  .replace("{SUBJECTS_DESC}", _section(tpl, f"SUBJDESC:{a.subjects}", src))
                  .replace("{SUBJECTS_NOUN}", _section(tpl, f"SUBJNOUN:{a.subjects}", src))
                  .replace("{SUBJECTS_BLOCK}", _section(tpl, f"SUBJBLOCK:{a.subjects}", src)))
        # 【人景比例·透视】块：由 chosen 的 figure_anchor/view_angle/has_fg_elements + 景别 注入
        for k, v in proportion_clauses(chosen, a.shot).items():
            prompt = prompt.replace("{" + k + "}", v)

    plate = scene_lib.resolve_plate(chosen)  # 共享库优先：<库根>/<theme>/<source>

    if a.out:
        outp = Path(a.out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(prompt, encoding="utf-8")
        print("✅ 已写出提示词：", outp)
        if a.ref:
            print("PLATE:", plate)  # 要和人物一起双图上传的真实场景图
            print(r"→ 下一步(双图上传)：python scripts\run_one.py <人物原片>,%s %s <out.png> --send --url <对话URL>" % (plate, a.out))
        else:
            print(r"→ 下一步：python scripts\run_one.py <人物原片> %s <out.png> --send --url <对话URL>" % a.out)
    else:
        if a.ref:
            print("PLATE:", plate)
        print("\n----- 装配好的提示词（未写文件，加 --out 可保存）-----\n")
        print(prompt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
