# 人物入景·婚纱实景合成 skill — 设计与流程（现状基线）

> 版本基线：2026-06-11。本文档记录 skill 当前的**工作环节 / 具体流程 / 设计原理 / 权衡 / 已知脆弱点**，供下次改造与优化时快速接手。改代码/模板前务必先读《SKILL.md》铁律与本文「设计原理」「已知脆弱点」两节。

---

## 0. 用途与定位

把**一组同一对/同一人**的婚纱人物原片，**双图上传**（图A人物原片 + 图B真实场景 plate）到 ChatGPT 网页版 **image2（创建图片）**，让模型把人**真实合成进固定场景库**（"步步生花"花径/散花/花毯），**保全人**（脸+姿势+衣饰+手）、**按景别配场景**、**整册统一色调**，出像同一次拍摄的实景套图。

- **通道**：Playwright + CDP 挂接**已登录的本地 Edge**（端口 9222）。**不走 API**（后期才迁，见 §11）。
- **质量来源**：判图 / 选景 / QC / 迭代决策**全由 agent（Claude/Codex）亲自看图完成**；脚本只做"装配提示词 + 驱动浏览器出图 + 记账"，**无判断**。

---

## 1. 架构总览（agent + scripts 分工）

| 角色 | 职责 |
|---|---|
| **agent（你）** | 亲自看图：判景别/人数/person_attrs · 在库内选最配场景 · 写/校提示词 · **逐张 QC** · 判合格/迭代 · 决定交付 |
| `scripts/c_batch.py` | **状态机/编排**：建单、选景排片、装配提示词、驱动出图、记账、归集交付（不做视觉判断） |
| `scripts/run_one.py` | **唯一出图执行**：进对话→上传双图→填词→发送→轮询新图→下载（无判断） |
| `scripts/match_scene.py` | 按景别从 catalog 选景 + 装配双图提示词（含【人景比例·透视】块） |
| `scripts/scene_lib.py` | 共享库/输出根**路径解析**（plate 外置的核心） |
| `scripts/index_library.py` | 免模型给主题库建 `_index.json`+`_thumbs`（选背景预处理，对齐《完整方案》） |
| `scripts/doctor.py` | 高可用自检（deps/Edge/CDP/共享库可达/plate 全命中/装配） |
| `scripts/grab_last.py` | 出图超时时的兜底补抓（**有缺陷，见 §10**） |
| `scripts/qc_sheet.py` / `make_grid.py` | 拼「原图+候选」对比图 / 拼套图样片 |
| ChatGPT 网页 image2 | 仅出图 |
| 共享素材库 | 只读；plate 像素源 + `_index/_thumbs` 全员复用 |

---

## 2. 调用方式

```
/wedding-photo-ai  <图片|文件夹>  <素材库名称>  [色调]
```

| 位 | 参数 | 取值 | 缺省 |
|---|---|---|---|
| ① | `<图片>` | 单张人物原片**绝对路径**，或**一个文件夹**（=批量逐张） | 必填 |
| ② | `<素材库名称>` | `步步生花`/`bbsh`/`步步生花素材-第二季` → series=`bbsh`；以后新库=新 series/theme | 必填 |
| ③ | `[色调]` | `自然`/`暖`/`冷` = natural/warm/overcast | **缺省=自然** |

- frontmatter：`disable-model-invocation: true`（**仅显式 `/wedding-photo-ai` 触发**，不自动跑）、`argument-hint`。
- 例：`/wedding-photo-ai D:\ai_work\skill_test 步步生花 自然`（整文件夹批量）。

---

## 3. 目录与关键文件

```
%USERPROFILE%\.claude\skills\wedding-photo-ai\
├── SKILL.md            # 技能脑：调用格式/铁律/全流程（agent 第一手）
├── config.yaml         # 库根 + 主题 + 输出根（少量可调项）
├── DESIGN_设计与流程.md  # 本文档
├── scripts\            # 全部脚本（见 §1）
├── templates\          # 提示词模板（通用块 / 双图版 / 《景别判定与QC手册》）
├── scenes\catalog.json # 场景**元数据+P1打标**（plate 像素不在这，外置共享库）
├── input\<客户>\        # 人物原片（init/add 导入）
├── jobs\<客户>\manifest.json  # 批量账本（状态机单一真源）
├── output\generated\   # 候选/中间图（草稿区，不交付）
├── output\{qc,prompts,_debug,picks}\  # QC对比/装配词/截图/选片落盘
└── edge_profile\       # 浏览器登录态（别删）

共享素材库（只读）：<库根>\<theme>\  例 \\DESKTOP-66773HC\ai_work\library\步步生花素材-第二季\
  ├── 微信：PSYOUYA …(N).jpg  # 108 张源图（catalog.source 指向它）
  ├── _index.json             # index_library 生成：每张 w/h/ratio/orientation
  └── _thumbs\                # 长边256缩略图（免模型选背景用）

成片交付根（出 skill）：config paths.outputs，默认 D:\xc_work\skill_auto\outputs\<客户>\
```

---

## 4. 配置（config.yaml + 环境变量）

```yaml
paths:
  libraries: '\\DESKTOP-66773HC\ai_work\library'   # 共享库根（UNC 多机稳）
  outputs:   'D:\xc_work\skill_auto\outputs'        # 成片交付根
scenes:
  theme: 步步生花素材-第二季                          # 主题库 = 库根下子目录
```
环境变量覆盖（优先级最高，多机/换盘用）：`WBG_LIBRARY_ROOT`（库根）、`WBG_OUTPUT_ROOT`（输出根）。
解析逻辑全在 `scene_lib.py`：`library_root() / theme() / output_root() / library_label() / resolve_plate(_by_id)`。

---

## 5. 场景库设计（plate 外置 + 元数据/打标分离）

**原则：素材图不随 skill 走。** `scenes\` 只留 `catalog.json`（23 条精选 plate 的元数据 + P1 打标），plate **像素**由 catalog 每条的 **`source` 字段**从共享库 `<库根>\<theme>\<source>` 解析（`scene_lib.resolve_plate`）。

- catalog 每条字段：`id/file/series/source/composition/fits_shot/comp_prompt` + **P1 打标** `lead_dir/supports_train/view_angle/ground_amount/backdrop/figure_anchor/has_fg_elements/mood/depth`。
- **景别×场景**（避免违和）：full→花径(long_path_Scurve) / medium·close→散花(scatter) / closeup→花毯(field)。
- **扩库**：把无水印图放共享库 `<theme>\`、catalog 加条目（`source` 填库内文件名 + P1 打标）、`index_library.py` 刷新索引。带第三方水印的图**绝不当 plate 上传**。
- **匹配=最配优先**：在选定 series 内按 person_attrs↔plate 标签挑最契合，排重只是并列 tiebreak；配不到报 coverage gap 转人工。（P1 由 agent 看图按手册挑；P2 才上代码多维打分，未做。）

---

## 6. 端到端流程（具体环节）

```
/wedding-photo-ai <图片|文件夹> <素材库> [色调]
        │
[环节0] 解析三参数（图片/素材库→series/色调→key；色调缺省=自然）
        │
[环节1] 环境准备（每会话一次）
        ├─ takeover_login_edge.ps1 探测 9222；没开经同意 -Restart 接管已登录 Edge
        ├─ doctor.py 自检：deps/Edge/CDP/共享库可达/plate 23-23 命中/装配
        └─ 确认原作者没在跑 GPT（共用账户错峰）   ── 任一不过→停下报用户
        │
[环节2] 分流建账
        ├─ 单图   → c_batch add <客户> --image <路径>（既有客户加单）
        └─ 文件夹 → c_batch init <客户> --from <文件夹>（收入夹内所有图、逐图建单、留原名）
        └─ set <客户> --series bbsh --key <色调>
        │
[环节3] 逐图判图（批量＝对每张都判，质量关键）
        └─ 看每张原片 → set --no NN --shot <景别> --subjects <1|2> [--attrs '{...}']
        │
[环节4] 选最配景（一次为全册）
        └─ plan <客户>：库内 person_attrs↔plate 最配 + 跨册排重；把选中plate/机位/占比/低置信写进每单 plan（单一真源），渲染排片表
        │
[环节5] 逐图出图＝出一张合格即止（对每个单 NN 顺序跑闭环）
        ├─ prompt --no NN：match_scene 装配双图提示词（锁人/锁手/锁景别 + 重打光成色调 + 人景比例透视块）
        ├─ run --no NN --send：默认出 1 张
        │     · 自动 --new 开【本图专属对话】，CDP 捕获 /c/.. 固化进该单 conversation_url
        │     · run_one：上传[人物,plate]→填词→发送→轮询(≠baseline,稳定两次)→下载
        │     · 守卫 plate_ok：plate 不可达→响亮拒绝(不静默出单图)
        │     · 去重：与本单已有候选字节相同→判"未真出"丢弃(治 grab_last 抓旧图)
        ├─ agent 亲自 QC 这一张：2C 九项 + ⑩比例透视可信 + ⑪空侧无冲突
        ├─ 全✓ → select --no NN --pick <候选号> → 下一张
        └─ 有硬伤 → run --no NN --more --send（同对话补1张）→ 重 QC
              · 上限 3 次/单（含去重/失败计数）；仍不过→记录该单、继续其余图(不卡整批)
        │
[环节6] 交付（自动，无人工选片菜单）
        ├─ 全部 selected → collect <客户>
        │     成片落 输出根\<客户>\，规范命名 <原图名>__<素材库>__<色调>__final.png（原生像素不放大）
        ├─ make_grid 拼套图样片
        └─ 把成片/样片亮给用户 + 报哪几单顺利/补过/没过
```

**出图技术细节（run_one）**：MIN_WAIT 30s 内不取图（防误抓上传图/旧图）；只认 `alt` 以「已生成图片」开头、`src` 含 `backend-api/estuary/content` 的真生成图；轮询上限 600s；退出码 **2**=发送未确认（c_batch 免费重试一次）、**1**=超时（c_batch 调 grab_last 补抓）。image2 思考可达 3-5 分钟。

---

## 7. c_batch 状态机

**状态流**：`pending → prompted → awaiting_qc → (selected|qc_fail) → done`。manifest 是单一真源、可断点续跑。

| 命令 | 作用 |
|---|---|
| `init <客户> [--from <文件夹>]` | 建账；`--from` 批量收入整文件夹、逐图建单（留原名 orig_name） |
| `add <客户> --image <路径> [--shot/--subjects/--scene/--attrs]` | 给既有客户加单张（取代临时脚本） |
| `set <客户> [--series/--key] [--no NN --shot/--subjects/--scene/--attrs]` | 写全册/单级字段 |
| `plan <客户>` | 全册自动选景+排重，写每单 plan 字段并渲染排片表 |
| `prompt <客户> [--no NN]` | 装配双图提示词（调 match_scene --ref），记 plate 与 tpl_md5 |
| `run <客户> --no NN --send [--more]` | 出图：默认 1 张；`--more` 给某图在其专属对话补 1 张（迭代用）；不带 --send=干跑验机制 |
| `qc <客户> --no NN` | 拼「原图+候选」对比图供 agent 审 |
| `select <客户> --no NN (--pick N | --fail --notes)` | 选片/废单；落 picks.jsonl |
| `collect <客户> [--outdir]` | 归集成片到输出根、规范命名、原生像素 |
| `status <客户>` | 看进度（含每图专属对话已开几个） |

每单关键字段：`no/input/orig_name/subjects/shot/scene/scene_file/candidates/prompt/tpl_md5/status/outputs/selected/needs_upscale/attrs/plan/conversation_url/final`。

---

## 8. 关键设计原理与权衡

1. **走网页 image2、不走 API**：踩坑后定的；网页默认模型出片质量/可控性已验证，API 迁移成本（组织验证/计费/试跑）留到后期（§11）。代价：需一个 agent 会话在跑、受网页 UI 变动影响。
2. **判断留在 agent、脚本只执行**：原生多模态判图/审核比 JSON-schema 化 vision 调用更准更活，是出片好的根因。脚本确定性强、无判断，便于复用与排障。
3. **双图·真实场景参考**：场景长相由图B（plate）保证，而非文字描述——出像实拍而非"贴图"。故 plate 必须**无水印**（会上传）。
4. **plate 外置共享库**：素材不随 skill 走（去重复、省体积、多机/多 agent 共用一份只读库）；catalog 留打标=质量资产。env/config 双层解析，UNC 多机稳。
5. **每张图一个专属新对话**（取代旧"一客户一对话"）：防上下文污染/人物漂移累积。run 自动 `--new` + CDP 固化该图 URL；同图候选复用它。**权衡**：换图开新对话略慢，但跨图隔离值。
6. **出一张合格即止 + 自审自迭代（上限3）**（取代旧"3候选挑一"）：默认 1 张/次→agent QC→合格即收，不过则 `--more` 补出再审。**省 2/3 额度、去人工选片**；上限 3 护共用额度。
7. **内容哈希去重**：出图后比对本单已有候选，字节相同（典型：grab_last 兜底抓到上一张旧图）→ 判"未真出"丢弃。防"3 候选里悄悄是 2 张+1 重复"的静默浪费。
8. **高可用守卫**：①`plate_ok`——plate 不可达/缺失则出图前响亮拒绝，绝不静默出"只有人物"的单图、白烧额度；②`doctor.py`——一条命令自检全链路（库不可达会 FAIL）。外置后库成网络依赖，这两道是必须的。
9. **交付出 skill + 规范命名**：成片落配置输出根（不埋 skill），`<原图名>__<素材库>__<色调>__final.png` 带身份+场景+色调、原生像素不放大（后期超分会降质）。候选/中间图留草稿区。
10. **共用 GPT 账户纪律**：同一账户=同额度/限流，**绝不与原作者同时跑**、错开时间；前期一张张、别盲批。

---

## 9. 铁律与被取代项

**现行铁律**（详见 SKILL.md ⛔节）：①保本人（脸锚永远用真人原片，绝不拿 AI 图当锚）②逐张自检、出一张合格即止 ③出图授权（调用即授权本次+调用内迭代）④网页版不走 API ⑤改提示词/脚本前先共识、先备份(.bak) ⑥模板抽象通用、单图元素只进 catalog。

**已被用户决策取代的旧规**（保留这里以免回退误解）：
- "一景别出 3 候选挑一（closeup 4）" → **出一张合格即止 + 迭代上限3**。
- "QC 反馈 ≠ 授权重做" → **调用内授权自动迭代**（非调用场景仍需当次发话）。
- "每客户一个专属对话" → **每张图一个专属对话**。

---

## 10. 已知脆弱点 & 下次优化方向（重点）

1. **`run_one` 对灯箱/strict-mode 不够稳**：某候选发送时若页面弹出大图灯箱，Playwright strict 模式可能命中多元素抛错 → 走 grab_last 兜底。**优化**：发送前先关闭任何打开的灯箱/预览；选择器统一 `.first`；把 `#prompt-textarea` 等定位收进一张"精确动作表"集中维护（参考 chatgpt-image-beautifyV1 的做法）。
2. **`grab_last` 基线盲**：它只抓"页面最新已生成图"，不与 baseline 比对；超时/故障时会抓到**上一张候选**→重复。当前靠 c_batch 的**内容哈希去重**兜住（丢弃重复），但这是事后补救。**优化**：给 grab_last 传 baseline/已知候选 id，只接受比 baseline 新的图，否则明确返回"无新图"而非抓旧图。
3. **`--more` 不注入修正词**：迭代补图是"同提示词在同对话再来一张"，靠 image2 随机性求变，**未**针对 QC 判出的具体缺陷（脸漂/崩手/景别松）注入定向修正。skill 里有 `make_fix_prompt.py`（七类纠错思路见《完整方案》fix-prompts）。**优化**：QC fail 时按缺陷类型选纠错模板，`--more` 带上修正词，迭代更快命中。
4. **QC 全靠 agent 肉眼**：质量来源，但也是唯一"判定"环节，无脚本兜底。**优化**：可加轻量辅助（compare.py 裁脸并排、手部放大），但判定仍归 agent。
5. **批量额度/限流**：整文件夹逐张串行（每张可能 3-5 分钟 + 至多 3 次），大批量耗时长、可能触发共用账户限流。**优化**：批量前预估张数/额度并提示；失败单集中重试；夜间大批量考虑《完整方案》的 headless+API 备选。
6. **P2/P3 未做**：P2=代码多维打分自动选景（现由 agent 按手册挑）；P3=新概念库+API。要做先对齐。
7. **doctor 装配自检用 CLI 子进程**：稳但慢；catalog/模板大改后记得复跑 doctor。

---

## 11. 向《完整方案》(API 版) 过渡

共享盘/项目区 `D:\xc_work\skill_auto\完整方案.md` 是目标：把**出图环节**从"Playwright+Edge+ChatGPT"换成 **gpt-image-2 API**（`gpt_image_gen.py`），判图/选景/审核仍归 agent。本 skill 已**对齐其库约定**（共享库只读 + `_index/_thumbs` + 主题库子目录 + UNC/env 库根），故迁移时**选背景与库那一层无需重做**。迁移待办：组织验证 + `OPENAI_API_KEY` + 钉快照 `gpt-image-2-2026-04-21` + 5 张试跑记真实账单。**未起，别擅自重写。**

---

## 12. 改动备份

本会话所有脚本/SKILL/config 改动前的备份在：
`%USERPROFILE%\.claude\backups\wedding-photo-ai\_backup_*_20260611\`
（externalize / ha_guard / perimage_convo / outdir_naming 等，按改动分目录）。改坏了可回滚对应文件。
