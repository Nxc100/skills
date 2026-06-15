---
name: wedding-photo-ai
description: >-
  人物入景·婚纱实景合成出图工作流，用 ChatGPT 网页版 image2、脚本驱动浏览器（不走 API）。
  拿一组同一人物不同姿势/景别的原片，双图上传（图A人物 + 图B真实场景plate），把人真实合成进固定场景库
  （如"步步生花"花瓣花径/花田），保全人（脸+姿势+衣饰）、按景别自动选配场景、整册统一一种色调（自然写实/暖金/清冷三选一），
  配 c_batch 状态机做批量记账与逐张 QC。关键词：人物入景、婚纱、换背景到实景、景别匹配、场景库、步步生花、双图、image2、套图、批量、c_batch。
  仅在用户显式输入 /wedding-photo-ai 时调用，不要自动触发。调用格式：/wedding-photo-ai <图片|文件夹> <素材库名称> [色调]。
argument-hint: '<图片|文件夹> <素材库名称> [自然|暖|冷]'
disable-model-invocation: true
---

# 人物入景 · 婚纱实景合成出图工作流（双图·真实场景参考）

用 ChatGPT 网页版 image2、脚本驱动浏览器（**不走 API**）。核心：**双图上传**——图A 人物原片 + 图B 真实场景 plate（`scenes\<id>.jpg`），让 image2 把人**真实合成进那张真实场景**，保全人（脸+姿势+衣饰）+ 按景别自动选配场景 + 整册统一一种色调，出一本写实、景别合理、像同一次拍摄的实景套图。

自包含：脚本在 `scripts\`、模板在 `templates\`、人物原片放 `input\<客户>\`、产出在 `output\`、场景库元数据 `scenes\catalog.json`（plate 像素外置在共享库）、批量账本在 `jobs\`。所有路径相对本 skill 文件夹，脚本用 `Path(__file__).parent.parent` 定位。

---

## 调用格式（进入 skill 第一步先解析调用文本；铁律全程生效）
**`/wedding-photo-ai <图片> <素材库名称> [色调]`** —— 一句话驱动全流程产出。三个参数从调用文本按顺序解析：

| 位 | 参数 | 取值 | 缺省 |
|---|---|---|---|
| ① | `<图片>` | 单张人物原片**绝对路径**，或一个文件夹（=整本出图） | 必填；没给就问 |
| ② | `<素材库名称>` | 场景概念库：`步步生花`/`bbsh`/`步步生花素材-第二季` 等别名 → series=`bbsh`（theme=步步生花素材-第二季，plate 在共享库）。以后新库=新 series/theme | 必填；没给就问 |
| ③ | `[色调]` | `自然`/`暖`/`冷`（= natural/warm/overcast） | **缺省 = 自然(natural)** |

解析后**自动跑完下面全流程、不让用户敲命令**（要变化用户用话说）；当次调用即"发话"授权本批出图及调用内自动迭代（铁律3）：
1. **环境准备（每会话一次）**：起通道（`takeover_login_edge.ps1` 探测，9222 没开经同意 `-Restart`）+ `python scripts\doctor.py` 自检（deps/Edge/CDP/**共享库可达/plate 全命中**）+ **确认原作者没在跑 GPT**（共用账户错峰）。任一不过 → 停下报用户。
2. **分流建账**（看 `<图片>` 是单图还是文件夹）：
   - **单图** → 既有客户加单张 `c_batch add <客户> --image <绝对路径>`；全新客户则先建空账本再 add。
   - **文件夹（批量）** → `c_batch init <客户> --from <文件夹>`（客户名取文件夹名；把夹内**所有**图收进 `input\<客户>\`、**逐图各建一单**、保留原文件名=身份）。
   - 定全册：`set <客户> --series bbsh --key <③>`。
3. **逐图判图（批量＝对每张都判，这是不降质量的关键）**：亲自看**每张**原片判景别(full/medium/close/closeup)+人数(1/2)+person_attrs(朝向/留白/机位/拖尾) → `set <客户> --no NN --shot.. --subjects.. [--attrs ..]`。
4. **选最配景**：`plan <客户>` 一次为全册自动选景（库内 person_attrs↔plate **最配** + 跨册**排重不重样**；景别×场景 full→花径/medium·close→散花/closeup→花毯；配不到报 coverage gap 转人工）。过目排片。
5. **逐图出图＝出一张合格即止（自审自迭代·省额度·无人工选片）**——**对每个单 NN 顺序**跑这个闭环：
   1. `prompt <客户> --no NN` → `run <客户> --no NN --send`（**默认只出 1 张**；自动 `--new` 开**本图专属对话**防串味/漂移；plate 不可达有守卫响亮拦下；与上张字节相同自动去重判"未真出"）。
   2. **亲自 QC 这一张**：2C 九项 + ⑩比例透视可信 + ⑪空侧无冲突。
   3. 全✓ → `select <客户> --no NN --pick <候选号>`，进**下一张图**。
   4. 有硬伤 → `run <客户> --no NN --more --send` 在同一专属对话补 1 张再 QC。
   5. **上限 3 次/单**（含去重/失败计数）；某单仍不过 → 记录该单缺陷、**继续处理其余图**（不卡整批），最后统一报用户哪几单没过。
6. **交付（自动，无选片菜单）**：全部单 selected → `collect <客户>` → 成片落**配置输出根**（`config.yaml` `paths.outputs`，默认 `D:\xc_work\skill_auto\outputs\<客户>\`；`WBG_OUTPUT_ROOT`/`--outdir` 可覆盖），**规范命名 `<原图名>__<素材库>__<色调>__final.png`、原生像素不放大** → `make_grid` 拼样片 → **把成片/样片亮给用户**。候选/中间图留 skill 的 `output\generated\`（草稿区）。

> **单图**：`/wedding-photo-ai D:\xuan\蔡周\DSC04844.jpg 步步生花 自然`
> **批量整folder**：`/wedding-photo-ai D:\ai_work\skill_test 步步生花 自然` → 收入文件夹 → **逐张**(判图→选景→出1→自审→合格/最多补2) → 全部 `collect`+样片，一次性交付。
> 始终守铁律：脸锚永远用真人原片；plate 无水印、来自共享库；改模板/脚本前先与用户共识。
> ⚠️ 本节**取代原"一景别3候选挑一"与"QC反馈≠授权重做"**：现在＝出一张合格即收、调用内授权自动迭代（上限3）。

---

## ⛔ 铁律（最高优先，违反即停）
1. **保本人**：人物身份一律以图A原片为准（脸型/五官结构/气质一眼是同一人，绝不换脸换人）；脸锚永远用真人原始照，绝不拿 AI 出来的图再当锚生成。
2. **逐张自检，出一张合格即止**：每出一张立即看图，按《景别判定与QC手册》2C 九项+新两项逐项打勾；**默认只出 1 张**，合格(全✓)即 `select` 收，不合格则 `run --more` 自动补出再审，**上限 3 次**仍不过才停下报用户。（取代旧"3候选挑一/closeup4"。）
3. **出图授权**：`/wedding-photo-ai` 调用即授权本次产出**及调用内的自动迭代**（上限3）；非调用场景仍需用户当次发话。排障可手动 `run` 不带 `--send` 干跑。（取代旧"QC反馈≠授权重做"。）
4. **网页版通道，不用 API**：坚持 ChatGPT 网页版默认模型、脚本驱动浏览器。
5. **改提示词/脚本前先与用户达成共识**再动手。
6. **模板抽象通用**：单张场景/单图的具体元素只进 `scenes\catalog.json` 的 `comp_prompt`，绝不写死进通用模板。

---

## 出图通道启动（Edge + CDP 9222）
用 skill 内独立 profile 的 Edge（首次需在该窗口登录 ChatGPT，之后复用登录态，别删 `edge_profile`）：
```powershell
.\scripts\start_edge.ps1
```
验证：`Invoke-WebRequest http://127.0.0.1:9222/json/version` 返回 JSON 即 OK。**对话模型＝每张图一个专属新对话**（`c_batch run` 对每图自动 `--new` 开新对话并把该图的 `/c/...` 固化进该单 `conversation_url`，防串味/防漂移累积；同图的 3 候选复用它自己那个对话）。这条**取代了旧"一客户一对话"**；手动出单图找对话 URL：`python scripts\find_convo.py <对话ID短号>`。

> ⚠️ `start_edge.ps1` 必须是 **UTF-8 with BOM**（zip 解压即带 BOM）；若被重写后 PowerShell 报 “Missing closing '}'”，就是无 BOM 被当 GBK 错读——另存为 UTF-8 with BOM 即可。

---

## 工作流 C · 双图·真实场景参考（标准打法）
**双图上传**：图A 人物 + 图B 场景plate（`scenes\<id>.jpg`），把人合成进真实场景，并重新打光统一成全册色调。

### 三种色调·按需切换（同一套流程，只换 `--key`）
- **自然写实（★默认 / SHENBAI 调）**（`--key natural`，别名 `自然`/`写实`/`原色`/`real`；**不指定 --key 即此**）：阴天漫射平光、白平衡严格中性(不暖不冷)、低饱和、零逆光光晕、纪实真实质感，**对齐素材 plate 本身**（默认、首选）。
- **暖色调**（`--key warm`，别名 `暖`/`golden`）：黄金时刻侧逆光、暖金—蜜桃调、长投影暖轮廓光（偏橙、戏剧化电影感）。
- **清冷调**（`--key overcast`，别名 `冷`/`cool`）：清新微冷自然日光。

### 景别×场景配法（关键，避免违和）
- **全身/full** → 配**花径 path**（脚/拖尾踩在路上，引导线+接地都成立，最出片）。
- **中景/medium、近景/close** → 配**散花 scatter / 花毯 field**（无引导线，露不露脚都不穿帮）。
- **特写/closeup** → 花毯 field（重虚化铺底）。
- `match_scene` 自动选景已是这逻辑，**别手动给 medium 套 path**（会出现"花径浮在腰后"的违和）。

### 场景库 + series 概念池（避免"几个场景轮流=单调假"）
> ⚠️ **场景素材已外置到共享库**（plate 不再随 skill 走）：`scenes\` 只留 `catalog.json`（含 P1 打标）；每张 plate 的像素由 catalog 的 **`source` 字段**从 `config.yaml` 配的共享库 `<paths.libraries>\<scenes.theme>\` 读取（默认 UNC `\\DESKTOP-66773HC\ai_work\library\步步生花素材-第二季`，可被环境变量 `WBG_LIBRARY_ROOT` 覆盖）。解析见 `scripts\scene_lib.py`；脚本里 `scenes\<id>.jpg` 旧写法均已走此解析、自动指向共享库。库根另有 `index_library.py` 生成的 `_index.json`/`_thumbs`（免模型选背景，对齐《完整方案》）。
- `scenes\catalog.json` 现有 **23 个步步生花场景**（`series:"bbsh"`），景别覆盖 full12/medium11/close11/closeup4——一组 20-30 张人物，自动选景+排重给每张配**不重样**的场景。
- **`series` = 场景概念池**：一本相册锁一个概念（`set --series bbsh`），只从该池抽，整册统一又丰富。以后新增概念（教堂/海边/樱花/雪地…）就是新的 series 值，各成一池。
- **扩库**：把**无水印**单张场景图放共享库 `<theme>\`，在 `catalog.json` 加条目（`source` 填库内文件名 + `series`/`composition`/`fits_shot`/`comp_prompt`/P1 标签，光照句删掉只留构图），跑 `index_library.py` 刷新索引。可发缩略图给 Claude Code 批量自动打标再人工校。带第三方水印的图**只能用来建目录、绝不当参考图上传**。

### 手动单张出图
```
# 装配双图提示词 + 打印要一起上传的 plate 路径
python scripts\match_scene.py --ref --shot <full|medium|close|closeup> --key <自然|暖|冷> --subjects <1|2> --series bbsh --out output\prompts\01.md
# 双图上传出图（逗号分隔=人物,场景plate）
python scripts\run_one.py <人物原片>,scenes\<id>.jpg output\prompts\01.md <out.png> --send --url <对话URL>
```

---

## 工作流 C · 生产化批量层（c_batch 状态机）
一个客户一份 `jobs\<客户>\manifest.json`，状态流 `pending → prompted → awaiting_qc → selected → done`，断点续跑。**批量≠盲跑**：`run` 默认一次 1 单、必须显式 `--send`、出完该单立即 `qc`。

**标准流程**：
1. 人物原片放 `input\<客户>\` → `python scripts\c_batch.py init <客户>`。**批量整文件夹**：`init <客户> --from <文件夹>`（收入夹内所有图、逐图建单、保留原名）。给既有客户加单张：`add <客户> --image <绝对路径> [--shot/--subjects/--attrs]`。
2. 定全册：`set <客户> --key 自然 --series bbsh`（对话不用在此固定——每图出图时自动新开）。
3. 逐张判景别/人数（场景**可不填**，prompt 时自动选景排重）：`set <客户> --no NN --shot <景别> --subjects <1|2>`。
4. `prompt <客户>`（自动选景+排重、双图暖金/自然装配、记 plate 与 tpl_md5）。
5. `run <客户> --no NN --send`（**默认只出 1 张**、**每图自动新开专属对话(`--new`)防串味**、**自动双图上传**人物+plate、**字节去重**防回退抓旧图；exit2 自动免费重试、exit1 自动 grab_last 补抓）→ **你亲自 QC 这一张**（2C 九项+新两项）→ 全✓ `select --pick N`；不过则 `run <客户> --no NN --more --send` 在同一对话**补出 1 张**再 QC，**上限 3 次**（含去重/失败的尝试），仍不过停下报用户。
6. 全部 selected → `collect <客户>`（成片落**配置输出根** `paths.outputs\<客户>\`，命名 `<原图名>__<素材库>__<色调>__final.png`、原生像素；`--outdir` 可覆盖；列待 Topaz 放大）→ `make_grid` 拼样片。`status <客户>` 随时看进度。

---

## 工作流 C · v2.1 自动匹配框架（P1 已落地）
在上面流程上加的"按素材最匹配场景 + 比例像实拍"的框架。**目的**：一组人物（如 30 张）锁一个概念（`series`），组内为每张挑最契合的场景并控好人景比例/透视，使合成像实拍。

- **看图判 person_attrs**（人物侧维度，存 manifest）：`c_batch set <客户> --no NN --attrs '{"facing":"left","open_space":"right","has_train":true,"view_angle":"eye","confidence":{"open_space":"low"}}'`。判定线索见《景别判定与QC手册》§七。
- **场景库已打标**（场景侧）：catalog 每张 plate 有 `lead_dir/supports_train/view_angle/ground_amount/backdrop/figure_anchor/has_fg_elements/mood/depth`（见手册 §七/§八）。
- **匹配＝最配优先**：在选定 `series` 内，按 person_attrs ↔ 场景标签挑最契合的（朝向↔lead_dir、机位↔view_angle、has_train↔supports_train…）。**别为不重样牺牲最配**；排重只是并列时的次级 tiebreak。配不到就报 coverage gap、转人工，别硬挑烂的。（P1 由人/Claude 看图按手册挑；P2 才上代码多维打分。）
- **排片速览**：`c_batch plan <客户>` → 自动选景后把"选中plate+机位+走向+占比+低置信"写进每单 `plan` 字段（**单一真源**）并渲染成表；要改就 `set` 改字段再 `plan` 刷新，`prompt` 永远读字段。**取代逐张人工审。**
- **【人景比例·透视】块**（第一目的）：`match_scene --ref` 装配时，自动从选中 plate 的 `figure_anchor/view_angle/has_fg_elements`+景别 写出"人物站位/接地/机位/占比/前景遮挡"5 句，使比例像实拍。
- **QC 加两项**（手册 §九）：⑩比例·透视可信、⑪人物在空侧无冲突。
- **选片落盘**：`select` 自动把候选+最终选择写 `output\picks\<客户>_picks.jsonl`（供以后校匹配权重）。

> 标准流程升级为：`init → set --series/--key → 逐张 set --shot/--subjects/--attrs → plan(排片速览,过目微调) → prompt → run --send(一次1单) → qc → select → collect`。
> 设计全貌与路线见共享盘 `框架设计草案_自动匹配_v2.md`、`P1_schema定稿_人物入景框架.md`。

---

## 脚本速查（在 `scripts\` 下跑）
| 脚本 | 用途 |
|---|---|
| `start_edge.ps1` | 起浏览器通道（9222 + 独立 profile） |
| `find_convo.py <短号>` | 按对话ID短号找完整 URL |
| `match_scene.py --ref --shot --key --subjects [--series] [--scene] --out` | 自动选景 + 装配双图提示词 + 打印 PLATE；`--rank-only --shot` 列候选 |
| `run_one.py <人物[,plate]> <词.md> <out.png> [--send --url\|--new]` | 出一张图；逗号分隔多图=双图上传；不带 --send=只填词截图不耗额度 |
| `c_batch.py init/set/plan/prompt/run/qc/select/collect/status` | 批量状态机（看图判定 set --attrs、plan 排片速览、自动选景、双图上传、记账、QC） |
| `qc_sheet.py <out> <原图> <候选...>` | 拼「原图+候选」对比图 |
| `grab_last.py / grab_url.py <out>` | 超时补抓最新真生成图 |
| `make_grid.py <文件夹> [--nogap] [4图]` | 拼四宫格/套图 |

---

## ⚠️ 已知坑
1. **正脸单人女主脸漂高发** → 模板已加解剖锁脸（眼睛不放大/脸不削尖）；QC 若判脸漂，`run --more` 自动补出再审（上限3）。
2. **plate 必须无烙印水印**（双图会上传它）。
3. **medium 别套 path**（花径浮腰后违和）——用散花/花毯。
4. **全册色调/概念一次定死**（`--key` 与 `--series`），别中途换。
5. **下载误抓上传图**：脚本只认 alt 以「已生成图片」开头、src 含 `backend-api/estuary/content` 的真生成图。
6. **image2 思考可达 3-5 分钟**，轮询上限 600s；exit2=发送未确认（免费重试）、exit1=超时（grab_last 补抓）。

## 关键路径
- skill 根：`%USERPROFILE%\.claude\skills\wedding-photo-ai`
- 脚本 `scripts\`；模板 `templates\`；人物原片 `input\<客户>\`；**候选/中间图（草稿区）** `output\generated\`（qc/prompts/_debug 同在 `output\`）；场景库元数据 `scenes\catalog.json`（plate 像素外置在共享库，见上）；库根+输出根配置 `config.yaml`；批量账本 `jobs\`；浏览器 profile `edge_profile\`（首次登录后复用，别删）。
- **成片交付根（出 skill）**：`config.yaml` `paths.outputs`（默认 `D:\xc_work\skill_auto\outputs\<客户>\`，env `WBG_OUTPUT_ROOT` / `collect --outdir` 可覆盖）；命名 `<原图名>__<素材库>__<色调>__final.png`、原生像素不放大。
- 共享素材库（只读）：`config.yaml` `paths.libraries`\\`scenes.theme`（默认 `\\DESKTOP-66773HC\ai_work\library\步步生花素材-第二季`，env `WBG_LIBRARY_ROOT` 优先）；库内 `_index.json`/`_thumbs\` 由 `index_library.py` 一次性建好、全员复用。
