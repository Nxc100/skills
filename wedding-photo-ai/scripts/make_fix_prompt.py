"""Create a focused same-conversation correction prompt."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BLOCKS = {
    "identity": (
        "锁定人物身份为最高优先级：恢复为图A原片中的同一个人。严格保持脸型宽度、"
        "下颌弧度、眼型与眼距、眼睛大小、鼻梁鼻头、唇形、年龄感、妆容与神态；"
        "不要瘦脸、削尖下巴、放大眼睛或变成网红脸。"
    ),
    "hands": (
        "只修复手部解剖：每只可见手恰好五指，指节与关节方向自然，手指不粘连、"
        "不缺失、不重复，不融进衣物或捧花；保持原图手势、戒指、指甲和抓握关系。"
    ),
    "people": (
        "保持图A中的主体人数和人物关系：不得漏人、加人、复制脸、合体或互换身份；"
        "两人的相对位置、遮挡和互动必须与原图一致。"
    ),
    "clothing": (
        "恢复图A中的服装和配饰：婚纱/西装款式、领口、颜色、刺绣、头纱、皇冠、"
        "捧花、首饰、手套、领结和拖尾都不得改款、丢失或变形。"
    ),
    "framing": (
        "恢复与图A完全一致的景别、人物占比、裁切和机位高度；不要推近、拉远、"
        "补全原图未出现的身体，也不要裁掉原图已有的裙摆或拖尾。"
    ),
    "background": (
        "只修复人景融合：保持图B的真实空间结构、地平线、透视、花径/花丛走向与"
        "前后遮挡；人物必须正确接地，有自然接触阴影，无悬浮、白边、绿边或贴图感。"
    ),
    "lighting": (
        "统一人物与场景的光向、色温、软硬、曝光、反差、投影和环境反光，像同一台"
        "相机同一次曝光；不要给人物单独套滤镜或不符合场景的轮廓光。"
    ),
    "text": (
        "移除所有文字、水印、logo、乱码标牌和类似文字的纹理；画面保持纯净摄影成片。"
    ),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--issues",
        required=True,
        help="Comma-separated: " + ",".join(BLOCKS),
    )
    parser.add_argument("--details", default="")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    issues = [item.strip() for item in args.issues.split(",") if item.strip()]
    unknown = [item for item in issues if item not in BLOCKS]
    if unknown:
        print(f"ERROR: unknown issues: {', '.join(unknown)}", file=sys.stderr)
        return 2

    lines = [
        "上一版已有可取之处，请在同一张构图基础上重做一版，只修复下面明确指出的问题；"
        "未点名的脸、姿势、服装、配饰、人物关系、场景结构和构图全部保持不变。",
        "",
    ]
    for index, issue in enumerate(issues, 1):
        lines.append(f"{index}. {BLOCKS[issue]}")
    if args.details.strip():
        lines.extend(["", "本轮实际问题：", args.details.strip()])
    lines.extend(
        [
            "",
            "输出一张新的最高原生画质照片。不要解释，不要输出文字，只生成修正后的图片。",
        ]
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(args.out.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
