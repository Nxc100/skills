"""scene_lib.py — 场景 plate 路径统一解析（外置到共享素材库）。

设计：plate 像素不再随 skill 走，统一从共享库读取
  <库根>/<theme>/<catalog.source>
库根优先级：环境变量 WBG_LIBRARY_ROOT > config.yaml paths.libraries > 本地 scenes/（回退）。
catalog.json（含 P1 打标）仍留在 skill 里，只是它的 source 字段指向库内原始文件名。
对齐《完整方案》的库约定（主题库 = 库根下子目录），便于后续向 API 版无缝过渡。
"""
from __future__ import annotations
import json
import os
from pathlib import Path

try:
    import yaml
except Exception:
    yaml = None

ROOT = Path(__file__).resolve().parent.parent
_CATALOG = ROOT / "scenes" / "catalog.json"

_CFG: dict = {}
_cfg_path = ROOT / "config.yaml"
if yaml is not None and _cfg_path.exists():
    try:
        _CFG = yaml.safe_load(_cfg_path.read_text(encoding="utf-8")) or {}
    except Exception:
        _CFG = {}


def library_root() -> str:
    """共享库根：env 优先 → config → 回退本地 scenes（兼容未外置）。"""
    return (os.environ.get("WBG_LIBRARY_ROOT")
            or (_CFG.get("paths") or {}).get("libraries")
            or str(ROOT / "scenes"))


def theme() -> str:
    return (_CFG.get("scenes") or {}).get("theme", "")


def output_root() -> str:
    """成片交付根：env WBG_OUTPUT_ROOT > config paths.outputs(非空) > 默认 <当前工作目录>/output。
    优秀 skill 设计：安装目录只读，成片落用户工作目录、不埋进 skill。"""
    cfg = (_CFG.get("paths") or {}).get("outputs")
    return (os.environ.get("WBG_OUTPUT_ROOT")
            or (cfg if (cfg and str(cfg).strip()) else None)
            or str(Path.cwd() / "output"))


def library_label() -> str:
    """素材库人类可读短名（命名用）：从 theme 去掉'素材…/-…'后缀，回退 theme。"""
    t = theme() or ""
    for sep in ("素材", "-"):
        if sep in t:
            return t.split(sep)[0] or t
    return t


def resolve_plate(entry: dict) -> Path:
    """场景条目 → plate 绝对路径：优先共享库 <root>/<theme>/<source>，回退本地 scenes/<file>。"""
    src = entry.get("source")
    if src:
        p = Path(library_root()) / theme() / src
        if p.exists():
            return p.resolve()
    return (ROOT / "scenes" / entry.get("file", entry.get("id", "") + ".jpg")).resolve()


def _catalog_index() -> dict:
    try:
        data = json.loads(_CATALOG.read_text(encoding="utf-8"))
        items = data.get("scenes", data if isinstance(data, list) else [])
        return {s["id"]: s for s in items}
    except Exception:
        return {}


def resolve_plate_by_id(scene_id: str) -> Path | None:
    """按场景 id 从 catalog 解析 plate 绝对路径（共享库优先）；找不到返回 None。"""
    e = _catalog_index().get(scene_id)
    return resolve_plate(e) if e else None


def plate_record(scene_id: str) -> str | None:
    """写进 manifest 的可读、机器无关记录：'<theme>/<source>'（库相对）。回退本地文件名。"""
    e = _catalog_index().get(scene_id)
    if not e:
        return None
    src = e.get("source")
    if src:
        return f"{theme()}/{src}"
    return f"scenes/{e.get('file', scene_id + '.jpg')}"
