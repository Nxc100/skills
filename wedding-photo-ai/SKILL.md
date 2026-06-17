---
name: wedding-photo-ai
description: >-
  人物入景·婚纱实景合成出图工作流，用 ChatGPT 网页版 image2、脚本驱动浏览器（不走 API）。
  拿一组同一人物不同姿势/景别的原片，双图上传（图A人物 + 图B真实场景plate），把人真实合成进固定场景库
  （如"步步生花"花瓣花径/花田），保全人（脸+姿势+衣饰）、按景别智能选配场景、整册统一一种色调（自然写实/暖金/清冷三选一），
  配 c_batch 状态机做批量记账与逐张 QC。四轴配置卡加新风格只动数据、景别层级同场景能远能近、复用即变构图、selftest 离线自检；
  plate 可外置到共享 UNC 库、成片交付到外部输出根、每张图一个专属对话防串味。
  关键词：人物入景、婚纱、换背景到实景、景别匹配、场景库、步步生花、双图、image2、套图、批量、c_batch、四轴、配置卡、景别层级、复用、共享库。
  仅在用户显式输入 /wedding-photo-ai 时调用，不要自动触发。调用格式：/wedding-photo-ai <图片|文件夹> <素材库名称> [色调]。
argument-hint: '<图片|文件夹> <素材库名称> [自然|暖|冷]'
disable-model-invocation: true
---

# 人物入景 · 婚纱实景合成出图工作流（双图·真实场景参考）

用 ChatGPT 网页版 image2、脚本驱动浏览器（**不走 API**）。核心：**双图上传**——图A 人物原片 + 图B 真实场景 plate（`scenes\<id>.jpg`／共享库），让 image2 把人**真实合成进那张真实场景**，保全人（脸+姿势+衣饰）+ 按景别智能选配场景 + 整册统一一种色调，出一本写实、景别合理、像同一次拍摄的实景套图。

**安装目录只读**（优秀 skill 设计，不臃肿）：脚本 `scripts\`、模板 `templates\`、场景库 `scenes\`（catalog + 四轴配置卡 + 本地 plate）、配置 `config.yaml` 随 skill；**运行产物一律不落 skill**——中间产物（账本/原片副本/候选/QC/草稿/截图）→ **系统临时目录** `%TEMP%\wedding-photo-ai\<客户>\`（用完即弃，`WBG_WORK_DIR` 可覆盖）；**最终成片** → **用户工作目录** `<工作目录>\output\<客户>\`（默认当前目录，见文末「关键路径」）。**plate 像素优先从共享 UNC 库读取、回退本地 `scenes\`**。

---

## 调用格式（进入 skill 第一步先解析调用文本；铁律全程生效）
**`/wedding-photo-ai <图片|文件夹> <素材库名称> [色调]`** —— 一句话驱动全流程产出。三个参数从调用文本按顺序解析：

| 位 | 参数 | 取值 | 缺省 |
|---|---|---|---|
| ① | `<图片>` | 单张人物原片**绝对路径**，或一个文件夹（=整本出图） | 必填；只有这一项缺了才问 |
| ② | `<素材库名称>` | 场景概念库：`步步生花`/`bbsh` 等别名 → series=`bbsh`。以后新库=新 series + 一张配置卡 | **缺省 = `bbsh`**（当前唯一概念库；catalog 里只有一个 series 时**自动采用、不要问**——别为"唯一可选值"弹一次确认） |
| ③ | `[色调]` | `自然`/`暖`/`冷`（= natural/warm/overcast） | **缺省 = 自然(natural)** |

解析后**自动跑完下面全流程、一路产出到底、不让用户敲命令也不中途卡确认**（要变化用户用话说；铁律3 只管"不擅自烧额度重出"，不是"凡事问人"）：
1. **环境准备（每会话一次）**：起通道 `start_edge.ps1` + 验证 `Invoke-WebRequest http://127.0.0.1:9222/json/version` 返回 JSON + `python scripts\selftest.py --if-stale`（**改过 skill 文件才全量自检、否则秒过**——别每次出图都全量跑）+ **确认原作者没在跑 GPT**（共用账户错峰）。共享库可达性在出图前由 `plate_ok` 按单守卫（不可达自动回退本地 `scenes\`）。任一不过 → 停下报用户。
2. **分流建账**（`<图片>` 单图或文件夹**一律一条命令**）：
   - `c_batch init <客户> --from <图或文件夹>`（`init` 现可直接吃**单张图**，也可吃整文件夹；夹内**所有顶层**图收进临时工作区、**逐图各建一单**、保留原文件名 stem=身份；超大原片收图即缩）。单图客户名取图名或用户指定，文件夹取夹名。
   - **`init` 一律全新建账（无续跑）**：每次都清空该客户上次的残留账本+中间产物，按文件夹**当前**照片从头建——杜绝上次运行(含跑飞/已 done)状态串入。回显会有 `🧹 已清空…上次残留`。要在文件夹里加/换照片，直接改文件夹再重跑 `/wedding-photo-ai`（整本重新出）。
   - 给**既有客户追加**单张：`add <客户> --image <绝对路径>`（无 manifest 会自动建账，不必先 init）。
   - 定全册：`set <客户> --series bbsh --key <③>`。
3. **逐图判图（批量＝对每张都判，不降质量的关键）**：亲自看**每张**原片判景别(full/medium/close/closeup)+人数(1/2)+person_attrs(朝向/留白/机位/拖尾) → `set <客户> --no NN --shot.. --subjects.. [--attrs-file <json>]`。
   > ⚠️ **PS5.1 引号陷阱**：`--attrs '{...}'` 在 PowerShell 5.1 下单引号里的 JSON 引号会被吞、解析失败。**一律用 `--attrs-file`**：先 `Write` 一个小 JSON 文件再传路径——**绝不手改 manifest.json**（那是 c_batch 的危险旁路，会留下双键隐患）。
4. **选最配景**：`plan <客户>` 一次为全册自动选景（库内 person_attrs↔plate **最配** + 跨册排重）。过目排片。
5. **逐图出图＝默认每单 1 张 + 逐张 QC**——**对每个单 NN 顺序**跑闭环：
   1. `prompt <客户> --no NN` → `run <客户> --no NN --send`（**默认只出 1 张**；自动 `--new` 开**本图专属对话**防串味/漂移；自动**双图上传**人物+plate；与已见素材/候选字节相同自动去重；exit2 免费重试、exit1 grab_last 补抓、exit3 硬错停批排障）。
   2. **亲自 QC 这一张**：`qc <客户> --no NN` 出对比图（已含**脸部放大排**），**只 Read 这一张**逐项打勾 2C 九项 + ⑩比例透视可信 + ⑪空侧无冲突。
   3. 全✓ → `select <客户> --no NN --pick <候选号>`，**直接进下一张图，不问人**（这是默认成功路径，零确认）。
   4. **不过关 → 按"QC 三分类"机械处理，绝不弹确认/选项工具、绝不结束回合等授权（违者即破纪律）**：
      - **(a) 本人但有瑕疵**（脸轻漂/串色/小崩手）：把这张**作为"已标注瑕疵的成片"照常 `select`+`collect` 交付**，交付信息里写明瑕疵（如"①新郎脸漂"）+ 一句"如需救脸重出请发话(耗额度)"。**这是默认路径，不问人、不卡闸。**
      - **(b) 整体跑飞/换了主体/串味**（出来的根本不是本人、甚至是只猫）：该候选**不是本次有效产出**、几乎必是对话串味——**自动在干净对话重出一次**：`select <客户> --no NN --fail` → `run <客户> --no NN --fresh-convo --send` → 再 `qc`。这不算铁律3 的"为 QC-fail 烧额度"，而是把这一单**补成有效产出**（上限 1 次）。
      - **(c) 自愈后仍跑飞**：才是唯一合理的停点——**明确告诉用户该单两轮都跑飞、请其定夺**（这是报告，不是产前卡闸）。
      废单三条路见 c_batch 章。
6. **交付**：全部单处理完 → `collect <客户>` → 成片落**用户工作目录** `<工作目录>\output\<客户>\`（默认当前目录；`config.yaml paths.outputs`/`WBG_OUTPUT_ROOT`/`--outdir` 可指定固定根），**规范命名 `<原图名>__<素材库>__<色调>__final.png`、原生像素不放大** → `make_grid` 拼样片 → **把成片/样片 + 各单 QC 备注一起亮给用户**。候选/中间图在系统临时工作区（用完即弃，不落 skill）。

> **单图**：`/wedding-photo-ai D:\xuan\蔡周\DSC04844.jpg`（素材库省略=bbsh、色调省略=自然，**全程零打断一路出到底**）
> **批量整folder**：`/wedding-photo-ai D:\ai_work\skill_test` → 收入文件夹 → **逐张**(判图→选景→出1→QC→select) → 全部 `collect`+样片，一次性交付。

---

## ⚡ 给 agent 的执行纪律（省时间·省 context·别打断）
> 实测教训：真正出图只占 ~3 分钟，其余时间多耗在"读源码搞清怎么用"+"逐产物 Read 确认"+"中途停下问人"。这些都该消除。
- **别读 skill 自己的源码/`--help` 来"搞清楚怎么用"**——CLI 契约本文已给到照抄即可（建账=`init --from <图或夹>`）；agent 不该现场试错 init/add。
- **别逐产物 Read 确认**：plate 好坏由选景算法按 figure_anchor/composition 定、不需你看；prompt 干不干净有 `selftest ③` 兜底；库可达由 `plate_ok` 守；信**退出码**——别 Read 5MB plate 只为夸一句、别预读 372 行 catalog（选景要的只是结果 id）。
- **QC 只 Read 一张** `qc` 产出的对比图（已含全身+脸部放大），别把原图/候选/裁图多份像素塞进 context、别每张现写裁脸脚本。
- **默认一路产出到底、不在产前问人**（见铁律3）。素材库唯一可选值(bbsh)时自动采用、不弹确认。
- **QC 决策绝不用确认/选项工具**（ask_user 之类）：QC 不过不弹问、不结束回合等授权——重出与否是**交付后的一句话提示**，不是阻塞式提问。串味跑飞按铁律3(b)自动 `--fresh-convo` 重出一次。
- **别用任务/待办工具、别现场加载工具**：本流程是固定线性管线，直接照本文跑命令——不要 TaskCreate/TodoWrite 建跟踪、不要 ToolSearch 现场拉工具（撞"工具未加载"硬错只会白费回合 + 污染 context）。
- **像素变化≠景别变化**：收图缩图/转格式只改像素、不改取景——**缩图后别重新 Read 去重判景别**；景别一次判定即终值。
- **已打印字段别再 peek manifest**：景别/人数/场景以 `prompt`/`plan`/`status` 的打印为准，别为已打印的字段再开 python 读 manifest。
- **无续跑机制（每次 init = 干净一本）**：`init` 一律全新建账——自动清掉该客户上次残留（含跑飞/已 done），按文件夹当前照片从头建。**别去复用/对账/推理旧账本**，也别为"残留 manifest"反复 `status`。同名客户来自不同工作目录也无妨：每次都清空重建、绝不串旧状态。要重出整本就重跑 `/wedding-photo-ai`（旧的不保留）。

---

## ⛔ 铁律（最高优先，违反即停）
1. **保本人**：人物身份一律以图A原片为准（脸型/五官结构/气质一眼是同一人，绝不换脸换人）；脸锚永远用真人原始照，绝不拿 AI 出来的图再当锚生成。
2. **逐张自检，禁止盲跑批量**：每出一张立即 `qc` 看对比图（含脸部放大排），按《景别判定与QC手册》2C 九项+新两项逐项打勾；`run` 默认一次 1 单、出完该单必须 QC 才继续。QC 全✓ → 直接 `select` 进下一张（不问人）。
3. **不自动烧额度重出（≠ 凡事问人）**：`/wedding-photo-ai` 一句话即授权本批**按流程一路产出到底**（判图→选景→出图→QC→select→collect，**全程不停下确认**）。铁律3 只管一件事——**QC 不过时不擅自再 `run` 烧额度/占额度重出**：把瑕疵成片**标注后照常交付**，把"要不要花额度再来一轮"作为**交付后的可选项**抛给用户，**而不是在产出前卡闸、也不是任何 QC 结果都停下问人**。排障可手动 `run` 不带 `--send` 干跑。
4. **网页版通道，不用 API**：坚持 ChatGPT 网页版默认模型、脚本驱动浏览器。
5. **改提示词/脚本前先与用户达成共识**再动手；改完跑 `selftest.py` 验证。
6. **模板抽象通用·四轴解耦**：单张场景的具体话只进 `scenes\catalog.json` 的 `comp_prompt` 与 `series_profiles.json` 配置卡，**绝不写死进通用模板/`match_scene.py`**（那等于退回"只能出一种概念"）。

---

## 出图通道启动（Edge + CDP 9222）
用 Edge（**机器级共享 profile**，不随 skill 文件夹走，每台机器登录一次 ChatGPT 即全目录复用）：
```powershell
.\scripts\start_edge.ps1
```
> profile 固定在 `%LOCALAPPDATA%\wedding-photo-ai\edge_profile`（env `WBG_EDGE_PROFILE` 可覆盖）——**不管从哪个目录/哪份 skill 拷贝调用都复用同一登录态**，不会再每次要求登录；`start_edge.ps1` 检测到 9222 已活会**直接复用、不重开浏览器**。
验证：`Invoke-WebRequest http://127.0.0.1:9222/json/version` 返回 JSON 即 OK。**对话模型＝每张图一个专属新对话**（`c_batch run` 对每图自动 `--new` 开新对话并把该图的 `/c/...` 固化进该单 `conversation_url`，防串味/防漂移累积；同图的多候选复用它自己那个对话）。手动出单图找对话 URL：`python scripts\find_convo.py <对话ID短号>`。

> ⚠️ `start_edge.ps1` 必须是 **UTF-8 with BOM**（PS5.1 无 BOM 会把中文当 GBK 误读报 “Missing closing '}'”）。`selftest.py` ② 会校验此项。

---

## 工作流 C · 双图·真实场景参考（★标准打法）
**双图上传**：图A 人物 + 图B 场景plate，把人合成进真实场景，并重新打光统一成全册色调。实测比"只传人物、场景走文字"更协调、有光影、有摄影美感。

### 三种色调·按需切换（同一套流程，只换 `--key`）
- **自然写实（★默认 / 忠实贴合 plate）**（`--key natural`，别名 `自然`/`写实`/`原色`/`real`；**不指定 --key 即此**）：**完全沿用所选 plate 本身的真实光线与色调**——plate 暖就暖、晴就亮、阴天才柔光，白平衡/色温/亮度/饱和度一律以 plate 为准、原样保留，只把人物融进同一束光、**消除人景色差**（纪实写实，不另套电影滤镜、不强行压成阴天平光/不降饱和）。**用户首选**（注意：用户口中的"冷调/自然"指的就是这个 natural，不是 overcast 蓝冷调）。
- **暖色调**（`--key warm`，别名 `暖`/`golden`）：黄金时刻侧逆光、暖金—蜜桃调、长投影暖轮廓光（浪漫电影感）。
- **清冷调**（`--key overcast`，别名 `冷`/`cool`）：清新微冷自然日光。
- 切换：全册级 `c_batch set <客户> --key 自然|暖|冷`（一次定死全册）；单张级 `match_scene --key 自然|暖|冷`。

### 景别×场景配法（原生优先；宽可借窄）
- **全身/full** → **花径 path**（脚/拖尾踩路上，引导线+接地成立，最出片）。
- **中景/medium、近景/close** → **散花 scatter / 花毯 field**（无引导线，露不露脚都不穿帮）。
- **特写/closeup** → 花毯 field（重虚化铺底）。
- `match_scene` 自动选景已是这逻辑，**别手动给 medium 套 path**（会出现"花径浮在腰后"的违和）。

### 场景库规模 + 共享 UNC 库（外置·机器无关）
- **场景库精选 11 张协调场景**（2026-06-17 用户亲自筛定；0616 那版"重选/统一色调/纯草坪重建"已整条回滚作废）。理由：**一本相册 = 一个协调概念**。现有 `bbsh` 11 张：`open01-05`/`forest01`/`red01`(全身花径) + `scatter05`(中近散花) + `field01/field02/field03`(近/特写花毯)，覆盖 full7/medium4/close4/closeup3（配合景别层级，全身花径也能借去出近景/特写）。
- **全是步步生花原源图·零调色**（深绿/低饱和/阴天软光/纯草坪花径）。选图口径——**要**：深绿·低饱和·阴天软光·纯草坪花径/散花/花毯；**忌**：蓝天/远山/树篱地平线/杂色乱花/暖金日落/发亮发艳。**一律用原源图，绝不做 Reinhard 归一或任何调色**（调色显假）。⚠️ 别拿"草坪绿度"当好坏标准（绿度≈饱和度，会专挑最艳的、正相反）；**选哪些图交业务方定，别自作主张 curate**。
- **plate 像素外置共享 UNC 库**：`scenes\catalog.json` 留**元数据+打标**（每条含 `source`=库内原始文件名）；plate 像素**优先**从 `<库根>\<theme>\<source>` 读取（`scene_lib.py`+`config.yaml`，env `WBG_LIBRARY_ROOT` 优先；默认 UNC `\\DESKTOP-66773HC\ai_work\library\步步生花素材-第二季`），**回退本地 `scenes\<file>`**（已 bundle 10 张做离线兜底，UNC 不可达也能跑）。`c_batch` 的 `plate_ok` 在出图前按单守卫：解析不到（库不可达且无本地回退）就**响亮拒绝**、绝不静默出"只有人物"的单图白烧额度。
- **挑图两步法（金标准=深绿草坪+柔粉花径+好景深）**：① **优先选好场景**（按草坪绿度+干净花径+景深排，剔死暗图/雪峰/水景/杂色）② **选完再统一色调**（对齐中位基调）。⚠️ 顺序别反；**绝不硬提死暗 plate**（发灰发闷），死暗的在选片阶段就剔掉。
- **`series` = 场景概念池**：一本相册锁一个概念（`set --series bbsh`），只从该池抽，整册统一又丰富。以后新概念（教堂/海边/樱花/雪地…）= 新 series 值 + 一张配置卡，各成一池。
- **扩库**：把**无水印**单张场景图放共享库 `<theme>\`（或本地 `scenes\`），在 `catalog.json` 加条目（`source` 填库内文件名 + `series`/`composition`/`has_foreground_path`/`fits_shot`/`comp_prompt`/打标字段，光照天气句删掉只留构图），跑 `selftest.py` 校验。可发缩略图给 Claude Code 批量自动打标再人工校。带第三方水印的图**绝不当 plate 上传**。

### ★ 四轴拆开·场景配置卡（`scenes\series_profiles.json`）——加新风格只动数据
> 出图提示词 = 人物(图A,锁) + plate(图B,选) + **四个正交轴**：景别(SHOTS) × 色调(KEY,纯打光) × **场景概念(配置卡)** × 具体plate(comp_prompt)。
- **⛔ 最重要的纪律**：做海边/教堂/公园等**新风格 = 加一张配置卡 + 一池 plate，模板和 `match_scene.py` 一行都不要改**。**绝不要再把场景专属话写回模板**。
- **加新风格三步**：① `scenes\`/共享库放干净 plate + `catalog.json` 加条目（`series` 填新概念名，如 `beach`，带 `source`）；② `series_profiles.json` 复制 bbsh 那条、把 14 个字段换成该概念说法；③ `c_batch set <客户> --series beach --key 暖` 直接出。
- **KEY 块从此=纯打光**（暖金/阴天/微冷），场景固有色靠配置卡注入。`occlusion_fg` 可留空字符串→不输出前景遮挡句（纯净背景概念用）。
- **改完必跑** `python scripts\selftest.py`：④b 沙滩探针做正反双断言（反向不漏草坪词 + 正向含注入的沙滩词），守住解耦不被改回。

### ★ 景别层级·同场景能远能近
场景匹配**不死守"fits_shot 标签精确等于"**——改成**景别有方向**（全身>中景>近景>特写）：**宽景别的图能借给窄景别**（全身大草坪裁进近景/特写没问题），**窄图（花毯特写无纵深）不撑全身**。规则＝plate 支持的最宽景别 ≤ 请求景别才入池（`match_scene.can_serve` / `c_batch.can_serve`）。好处：① 同一片好场景被远近多景别复用＝**像同一次拍摄的系列**；② 近景/特写池从几张扩到几乎全库。排序仍**原生景别优先**（fits_shot 含该景别的排前，借来的宽图排后）。改 shot 时：**宽→窄保留**旧场景、**窄→宽**才清空重选。selftest ④c 守护此行为。

### 选景复用策略 + 复用即变构图（#1+#2）
> 10 张场景配一本 30 张靠复用：默认 `relaxed`，背景重复也能丰富场景，只要换取景角度。
- **#1 排重策略**：`c_batch set <客户> --reuse relaxed|distinct`（`c_batch init` **默认 relaxed**）。`relaxed`=跨景别复用同一场景视同没用过、只避免"同景别重复"；`distinct`=尽量每张不重样。
- **#2 复用即变构图**：`prompt` 时检测共用同一场景的单，给该场景**第 2+ 次使用**的单**尾部自动追加"换构图"句**（同地点不同取景：换机位/取景/站位/比例）。不复用的单逐字不变（零回归）；追加句**概念无关**（不写死地貌，守四轴）。
- relaxed 配 #2 最佳；distinct 下 #2 只在候选耗尽被迫复用时触发。改完跑 `selftest.py`（含 #1+#2 用例）。

---

## 工作流 C · 生产化批量层（c_batch 状态机）
一个客户一份 manifest（落临时工作区、不在 skill），状态流 `pending → prompted → awaiting_qc → selected → done`，**一本内命令间状态持久**（set/prompt/run/qc/select 接力跑）；但 **`init` 一律全新建账、不跨次续跑**（重跑 `/wedding-photo-ai` = 重新出整本、自动清旧）。**批量≠盲跑**：`run` 默认一次 1 单、必须显式 `--send`、出完该单立即 `qc`。

**标准流程**：
1. 建账：`init <客户> --from <图或文件夹>`（`--from` 可为**单张图**或整文件夹；逐图建单、保留原名）。给既有客户加单张：`add <客户> --image <绝对路径> [--shot/--subjects/--scene/--attrs-file]`（无 manifest 自动建账）。
2. 定全册：`set <客户> --series bbsh --key 自然`（对话不用在此固定——每图出图时自动新开）。
3. 逐张判景别/人数/attrs（场景**可不填**，自动选景）：`set <客户> --no NN --shot <景别> --subjects <1|2> [--attrs-file <json>]`。⚠️ PS5.1 下用 `--attrs-file`（先 Write 小 JSON 文件），别用 `--attrs '{...}'`（吞引号）、更别手改 manifest。
4. `plan <客户>`（自动选景·原生景别优先+最配+排重，写每单 plan 字段渲染排片表，含**背景一致性**提示）→ 过目微调。
5. `prompt <客户>`（自动用 `--ref` 双图装配、记 plate 与 tpl_md5、复用单自动加换构图句）。
6. `run <客户> --no NN --send`（**默认只出 1 张**、**每图自动 `--new` 专属对话防串味**、**自动双图上传** 人物+plate、**字节去重**含上传素材；exit2 免费重试、exit1 grab_last 补抓、exit3 硬错停批；`--dry` 强制干跑）→ `qc <客户> --no NN` 出对比图（含脸部放大排）→ **只 Read 这一张** QC（2C 九项+新两项）→ 全✓ `select --pick N` 进下一张；**不过则标注后照常 select+交付，不停下问人**（铁律3：不擅自重出，但"要不要花额度重出"作交付后可选项）。
7. 全部处理完 → `collect <客户>`（成片落**用户工作目录** `<工作目录>\output\<客户>\`，命名 `<原图名>__<素材库>__<色调>__final.png`、原生像素；`--outdir`/`config paths.outputs` 可指定固定根；列待 Topaz 放大）→ `make_grid` 拼样片。`status <客户>` 随时看进度（含每图专属对话已开几个）。

**废单三条路**（`select --fail --notes` 后）：① `set --no NN --scene/--shot/--subjects` 改打法（自动作废回 pending）再 `prompt`；② 直接 `prompt` 重装配（模板更新后用）；③ 直接 `run --send` 重出一轮候选（**这三条都消耗额度，须用户发话授权**）。

每单关键字段：`no/input/orig_name/subjects/shot/scene/scene_file/candidates/prompt/tpl_md5/status/outputs/selected/needs_upscale/attrs/plan/conversation_url/final`。

---

## 脚本速查（在 `scripts\` 下跑）
| 脚本 | 用途 |
|---|---|
| `start_edge.ps1` | 起浏览器通道（9222 + 独立 profile） |
| `selftest.py [--if-stale]` | **离线工程自检**（编译/编码BOM/场景库/装配矩阵/状态机/景别感知；不碰浏览器·不耗额度）。改脚本/模板/扩库后必跑；`--if-stale`=文件未变则秒过（每次启动用它，别每次全量） |
| `find_convo.py <短号>` | 按对话ID短号找完整 URL |
| `match_scene.py --ref --shot --key --subjects [--series] [--scene] --out` | 自动选景 + 装配双图提示词 + 打印 PLATE；`--rank-only --shot` 列候选 |
| `run_one.py <人物[,plate]> <词.md> <out.png> [--send --url\|--new]` | 出一张图；逗号分隔多图=双图上传；不带 --send=只填词截图不耗额度；`--probe`=在线体检关键 DOM 选择器（不发消息/不耗额度，ChatGPT 改版排障用） |
| `c_batch.py init/add/set/plan/prompt/run/qc/select/collect/status` | 批量状态机（看图判定、自动选景、双图上传、每图专属对话、外置交付、记账、QC） |
| `qc_sheet.py <out> [--shot S] [--subjects N] <原图> <候选...>` | 拼「原图+候选」对比图，**下排按景别加脸部放大**（脸漂是最高频判项，一张图看全；c_batch qc 自动带 --shot/--subjects） |
| `grab_last.py / grab_url.py <out>` | 超时补抓最新真生成图 |
| `make_grid.py <文件夹> [--nogap] [--ratio 3:4\|4:5] [--name 名.png] [4图]` | 拼四宫格/套图（默认名 `<文件夹名>_四宫格.png`；4:5 适配中近景册少裁） |
| `mock_compose.py <out> <四图>` | 临时拼图对比（不覆盖正式四宫格） |
| `scene_lib.py` | 共享库/输出根**路径解析**（plate 外置·UNC优先回退本地；被 match_scene/c_batch 引用，非独立命令） |

---

## ⚠️ 已知坑
1. **正脸单人女主脸漂高发** → 模板已加解剖锁脸（眼睛不放大/脸不削尖）；QC 用 `qc` 对比图的**脸部放大排**判脸（最高频判项，只 Read 这一张、别现写裁脸脚本）。判脸漂**不自动重出**——标注后照常交付，用户发话救脸时再 `run`（可临时 `set --candidates N` 加量），closeup 连漂两轮降档 close。
2. **plate 必须无烙印水印 + 来源已授权**：双图会把 plate 上传给 ChatGPT 并合成进**交付成片**，所以不仅要无可见水印，**底层版权/授权也要清楚**——现有 `source` 均来自某第三方修图培训样图，量产交付前务必确认授权状态（这是 code 守卫覆盖不到、却最可能反噬的暴露）；共享库/本地都只放干净且可用的 plate。
3. **medium 别套 path**（花径浮腰后违和）——用散花/花毯。选景已由代码硬性保证（`auto_pick_scene` 原生景别优先 + 拖尾仅 full 计分，不再靠人盯；`selftest.py ⑥` 守护），手动 `--scene` 指定时仍需自己守这条。
4. **全册色调/概念一次定死**（`--key` 与 `--series`），别中途换。
5. **下载误抓上传图**：脚本只认 src 含 `backend-api/estuary/content` 且 alt 为**非空、非文件名**的真生成图（兼容中文「已生成图片」/英文「Generated image」等界面，**不再硬依赖中文 UI**——早期只认中文会让英文账号每单超时 exit1）；上传附件 alt=文件名/空串被排除；候选还做字节去重（含上传素材）防补抓陈图。
6. **image2 思考可达 3-5 分钟**，轮询上限默认 600s；exit2=发送未确认（免费重试）、exit1=超时（grab_last 补抓）、exit3=硬错误（通道/文件/页面结构/**附件没传全**，停批排障）。计时按当前模型行为调、全可 env 覆盖：`WBG_UPLOAD_WAIT`(上传等待ms)/`WBG_MIN_WAIT`(取图前静默s)/`WBG_POLL_DEADLINE`(轮询上限s)。
7. **上传静默失败＝出单图/文字图白烧额度**：发送前 `run_one` 校验 N 张附件预览都已渲染（blob 缩略图计数），缺张默认 exit3 中止（慢 UNC 把 `WBG_UPLOAD_WAIT` 调大；`WBG_STRICT_UPLOAD=0` 可强行继续）。
8. **超大原片撑爆上传（已根治）**：`init`/`add` **收图即缩**到长边≤3072(JPEG q90)、原尺寸记进 manifest `src_size`——数十MB/数千万像素的原片(如 4672×7008)不会再把 `set_input_files` 撑超时；副本可丢、原图不动、景别不变(只改像素，**缩图后别重判景别**)。阈值见 `c_batch.py MAX_INGEST_EDGE`。
8. **comp_prompt 残留光照/天气句没删净** → 色温串（QC 第6项✗头号原因）；`selftest.py` ③ 会拦下，删净重新 prompt。
9. **共享库不可达** → 自动回退本地 `scenes\`；若本地也无该 plate，`plate_ok` 出图前响亮拒绝，先确认 `WBG_LIBRARY_ROOT`/UNC 或恢复本地文件。
10. **ChatGPT 改版＝DOM 选择器失效**（运维上最易突然挂的点，离线 selftest 不碰浏览器、覆盖不到）：症状＝每单 exit1/exit2、抓不到图。选择器集中在 `run_one.py` 顶部「DOM 选择器（单一真源）」块；起通道后跑 `python scripts\run_one.py --probe` 对在线页做**活体体检**（不发消息/不耗额度），定位是输入框/上传/发送哪个失效，再按该块更新。
11. **路线代价·明确知情**：本 skill 走「单个共用 ChatGPT 账户 + 浏览器自动化」——① 吞吐瓶颈：一张 3-5 分钟、串行、还要与原作者错峰（出图前确认没人在跑）；② 有 ToS/封号风险（自动化驱动网页版）。这是不走 API 的路线选择代价；批量很大或要并发时需评估转 API 版。
12. **每图专属对话会在账户里堆积** `/c/...`：现无自动清理（删对话破坏性+ToS 敏感，不自动做）——`find_convo.py` 要滚 6 次侧栏即此累积的副作用。需要时在网页端手动按客户清理历史对话。
13. **PS5.1 引号陷阱 + 别手改 manifest**：PowerShell 5.1 会吞 `--attrs '{...}'` 单引号里的 JSON 引号→解析失败。**一律 `--attrs-file <json路径>`**（先 Write 小文件再传）；**绝不**因 CLI 报错就去 Update manifest.json（c_batch 设计明令"看图判定后用 set 写，别手改 JSON"，手改还会留双 attrs 键隐患）。
14. **单图入口**：建账统一 `init <客户> --from <图或文件夹>`（`init` 可直接吃单张图）；给既有客户加图 `add`（无账自动建）。别再读源码试 init/add 先后——照此抄即可。

## 关键路径
- skill 根：`%USERPROFILE%\.claude\skills\wedding-photo-ai`
- **只读资产（随 skill）**：脚本 `scripts\`；模板 `templates\`；场景库元数据 `scenes\catalog.json` + 配置卡 `scenes\series_profiles.json` + 本地 plate `scenes\*.jpg`；库根/交付根配置 `config.yaml`。
- **中间产物（不落 skill·用完即弃）**：账本/原片副本/候选/QC/草稿/截图 → 系统临时目录 `%TEMP%\wedding-photo-ai\<客户>\{manifest.json, input\, generated\, qc\, prompts\, _debug\, picks.jsonl}`（env `WBG_WORK_DIR` 可覆盖）。
- **成片交付根（出 skill）**：默认 **用户当前工作目录** `<工作目录>\output\<客户>\`；要固定一个根就填 `config.yaml paths.outputs`（env `WBG_OUTPUT_ROOT` / `collect --outdir` 优先）。命名 `<原图名>__<素材库>__<色调>__final.png`、原生像素不放大。
- 浏览器 profile **机器级共享** `%LOCALAPPDATA%\wedding-photo-ai\edge_profile`（env `WBG_EDGE_PROFILE` 可覆盖；每台机器登录一次、全目录/全拷贝复用，别删）。
- **共享素材库（只读·plate 像素）**：`config.yaml` `paths.libraries`\\`scenes.theme`（默认 `\\DESKTOP-66773HC\ai_work\library\步步生花素材-第二季`，env `WBG_LIBRARY_ROOT` 优先）；catalog 每条 `source`=库内原始文件名；不可达自动回退本地 `scenes\<file>`。
