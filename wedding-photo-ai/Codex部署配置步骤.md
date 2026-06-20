# 在另一台 Windows + Codex 机器上部署并产出 —— 配置步骤

> 目的：把本 skill（`wedding-photo-ai`）部署到一台**新的 Windows 机器**，让其上的 **OpenAI Codex CLI** 能发现、加载并驱动它完成婚纱实景合成出图。
>
> 原理：这个 skill 的"大脑"是 `SKILL.md` + `scripts\` 里的纯 Python CLI，**与用哪个 agent 无关**（脚本用 `Path(__file__).parent.parent` 自定位，放哪都能跑）。Codex 的 skill 机制与 Claude Code 同构（`SKILL.md` + 同目录脚本/资源），所以**几乎零改动即可复用**。Codex 里用 `$wedding-photo-ai` 调用（Claude 里是 `/wedding-photo-ai`）。

---

## 1. 前提条件（先在新机器上装好）

| 组件 | 说明 |
|---|---|
| Windows 10/11 | 本 skill 为 Windows + PowerShell 设计 |
| Microsoft Edge | 出图通道用 Edge + CDP 9222（Win11 通常自带） |
| Python 3.12+ | 跑 `scripts\` 下的脚本；确保 `python` 在 PATH |
| OpenAI Codex CLI | `npm install -g @openai/codex`，然后 `codex login` 登录 |
| **能看图的 Codex 模型** | **关键**：本 skill 要 agent 看每张原片判景别/人数 + 看 QC 对比图打勾。必须用 vision 能力的 GPT‑5 系模型（如 gpt‑5.x）。非 vision 模型无法判图/QC |
| 一个可用的 ChatGPT 网页账户 | 出图走网页版 image2（不走 API）；多人共用一个账户需**错峰**使用 |

> 路线代价（知情）：单账户 + 浏览器自动化 → 一张图 3–5 分钟、串行；自动化驱动网页版有 ToS/封号风险。批量很大时需评估转 API 版。

---

## 2. 步骤一：把 skill 放进 Codex 的 skill 目录

Codex 全局 skill 目录（官方 Agent Skills 开放标准）：

```
%USERPROFILE%\.agents\skills\<skill名>\
```

把整个 `wedding-photo-ai` 文件夹放到 `…\.agents\skills\wedding-photo-ai`：

```powershell
# 方式 A：git clone（若你把这个仓库推到了远程）
git clone <你的仓库URL> "$env:USERPROFILE\.agents\skills\wedding-photo-ai"

# 方式 B：直接拷贝整个 wedding-photo-ai 文件夹（U 盘/网络）到：
#   %USERPROFILE%\.agents\skills\wedding-photo-ai
```

**若这台机器同时也跑 Claude Code**：把文件夹放在 `…\.claude\skills\wedding-photo-ai`，再建一个目录联接给 Codex，做到"单一真源、改一处两端生效"（Windows 不需要管理员权限）：

```powershell
New-Item -ItemType Junction `
  -Path   "$env:USERPROFILE\.agents\skills\wedding-photo-ai" `
  -Target "$env:USERPROFILE\.claude\skills\wedding-photo-ai"
```

> 只跑 Codex 的机器：直接放进 `.agents\skills\` 即可，**不用**建联接。

---

## 3. 步骤二：安装 Python 依赖

```powershell
pip install -r "$env:USERPROFILE\.agents\skills\wedding-photo-ai\requirements.txt"
```

依赖只有三个：`Pillow`、`playwright`、`PyYAML`。

> **不需要** `playwright install`：本 skill 是用 CDP **挂接已运行的 Edge**（`connect_over_cdp`），不启动 playwright 自带的浏览器，所以无需下载浏览器二进制。

---

## 4. 步骤三：（可选）配置共享素材库

场景 plate 像素的读取优先级：环境变量 `WBG_LIBRARY_ROOT` > `config.yaml` 的 `paths.libraries` > 本地 `scenes\`（兜底）。

- **不配也能跑**：`scenes\` 里已 bundle 11 张本地 plate 做离线兜底，开箱即用。
- 有共享库就指过去（任一即可）：
  ```powershell
  # 临时（仅当前会话）
  $env:WBG_LIBRARY_ROOT = "\\某主机\ai_work\library"
  ```
  或编辑 `…\wedding-photo-ai\config.yaml` 的 `paths.libraries`。`scenes.theme` 是库根下的子目录名（默认 `步步生花素材-第二季`）。

> 成片交付根默认落 `<当前工作目录>\output\<客户>\`；要固定一个根就设 `WBG_OUTPUT_ROOT` 或 `config.yaml paths.outputs`，或出图时 `collect --outdir`。

---

## 5. 步骤四：起浏览器通道 + 登录 ChatGPT（每台机器一次）

```powershell
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\.agents\skills\wedding-photo-ai\scripts\start_edge.ps1"
```

- 会用机器级共享 profile（`%LOCALAPPDATA%\wedding-photo-ai\edge_profile`）起 Edge + 调试端口 9222 + 打开 ChatGPT。
- **在弹出的 Edge 窗口里登录一次 ChatGPT**（之后本机所有目录/拷贝复用同一登录态，不再重复登录）。
- 9222 已活时脚本会直接复用、不重开浏览器。

验证通道（返回 JSON 即 OK）：

```powershell
Invoke-WebRequest http://127.0.0.1:9222/json/version
```

---

## 6. 步骤五：离线自检（确认装好、不耗额度）

```powershell
python "$env:USERPROFILE\.agents\skills\wedding-photo-ai\scripts\selftest.py"
```

应输出 `✅ 全部通过`（编译/编码/场景库/装配矩阵/状态机/景别感知等全绿）。这一步**不碰浏览器、不烧额度**，是确认部署成功的硬标准。

---

## 7. 步骤六：在 Codex 里产出

1. **用能看图的模型**（gpt‑5.x vision）。
2. **放开审批/沙箱**：出图要写 `%TEMP%` 工作区、连本机 9222 驱动浏览器，**不能用 read‑only**。用允许命令执行+文件系统+本地网络的模式，例如：
   ```powershell
   codex -s danger-full-access
   ```
   （或你惯用的 full‑auto / 放开沙箱的方式。）
3. 进会话后，可先 `/skills` 确认列出 `wedding-photo-ai`，再调用：
   ```
   $wedding-photo-ai D:\照片或文件夹 步步生花 自然
   ```

**调用格式**：`$wedding-photo-ai <图片|文件夹> <素材库名称> [色调]`
- `<图片|文件夹>`：单张人物原片**绝对路径**，或一个文件夹（=整本出图）。**必填**。
- `<素材库名称>`：缺省 = `bbsh`（步步生花，当前唯一概念库，自动采用）。
- `[色调]`：`自然`/`暖`/`冷`，缺省 = 自然。

> 单图例：`$wedding-photo-ai D:\xuan\蔡周\DSC04844.jpg`
> 整本例：`$wedding-photo-ai D:\ai_work\skill_test`

随后 Codex 会按 SKILL.md 全流程自动跑：判图 → 选景 → 出图（每图专属对话、双图上传）→ 逐张 QC → select → collect → 拼样片。

---

## 8. 产物落在哪

| 类型 | 位置 |
|---|---|
| 最终成片 | `<工作目录>\output\<客户>\<原图名>__<素材库>__<色调>__final.png`（原生像素） |
| 中间产物（账本/候选/QC/截图） | `%TEMP%\wedding-photo-ai\<客户>\`（用完即弃；`WBG_WORK_DIR` 可覆盖） |
| 样片四宫格 | 由 `make_grid.py` 在成片目录生成 |

> 成片长边常 <2K，`collect` 会标记 `needs_upscale`；按需用 **Topaz 保真档**放大（外部软件，禁激进人脸重建/超锐化）。

---

## 9. 常见问题排查

| 症状 | 处理 |
|---|---|
| Codex `/skills` 看不到 skill | 确认文件夹在 `%USERPROFILE%\.agents\skills\wedding-photo-ai\` 且里面有 `SKILL.md`；重启 Codex 让它重扫 |
| 中文乱码 / `start_edge.ps1` 报 `Missing closing '}'` | 该文件必须是 **UTF‑8 with BOM**（仓库内已是）；别用会去 BOM 的编辑器另存它 |
| `9222` 连不上 | 先跑 `start_edge.ps1`；`Invoke-WebRequest http://127.0.0.1:9222/json/version` 不返回 JSON 就重起通道 |
| 出单图/文字图、白烧额度 | 多半是双图附件没传全（慢库）→ 调大 `WBG_UPLOAD_WAIT`；或 plate 解析不到（`plate_ok` 会响亮拒绝）→ 确认库可达或本地 `scenes\` 有图 |
| 每单 exit1/exit2、抓不到图 | ChatGPT 改版导致 DOM 选择器失效 → 起通道后 `python scripts\run_one.py --probe` 做在线体检，按 `run_one.py` 顶部选择器块更新 |
| 共享库不可达 | 自动回退本地 `scenes\`；本地也无该 plate 才会拒绝。确认 `WBG_LIBRARY_ROOT`/UNC 或恢复本地文件 |
| Codex 命令被沙箱拦 | 用放开的沙箱模式（见步骤六第 2 点）；read‑only 只能发现、不能产出 |
| `--attrs '{...}'` 解析失败 | PS5.1 会吞单引号里的 JSON 引号 —— 一律用 `--attrs-file <json路径>`，别手改 manifest |

可调计时（env，慢机/慢库时用）：`WBG_UPLOAD_WAIT`（上传等待 ms）/`WBG_MIN_WAIT`（取图前静默 s）/`WBG_POLL_DEADLINE`（轮询上限 s，默认 600）。

---

## 10. 关键路径 / 环境变量速查

| 项 | 默认值 / 位置 |
|---|---|
| Codex skill 目录 | `%USERPROFILE%\.agents\skills\wedding-photo-ai\` |
| 浏览器 profile（机器级共享） | `%LOCALAPPDATA%\wedding-photo-ai\edge_profile`（`WBG_EDGE_PROFILE` 可覆盖） |
| 素材库根 | `WBG_LIBRARY_ROOT` > `config.yaml paths.libraries` > 本地 `scenes\` |
| 成片交付根 | `WBG_OUTPUT_ROOT` > `config.yaml paths.outputs` > `<当前目录>\output` |
| 中间工作区 | `WBG_WORK_DIR` > `%TEMP%\wedding-photo-ai\<客户>\` |
| 调试端口 | `http://127.0.0.1:9222`（CDP） |

---

## 附：最小验证清单（部署后逐条打勾）

- [ ] 文件夹在 `%USERPROFILE%\.agents\skills\wedding-photo-ai\`，含 `SKILL.md`
- [ ] `pip install -r requirements.txt` 成功
- [ ] `start_edge.ps1` 起通道 + 已登录 ChatGPT，`/json/version` 返回 JSON
- [ ] `python scripts\selftest.py` → `✅ 全部通过`
- [ ] Codex `/skills` 列出 `wedding-photo-ai`
- [ ] Codex 用 vision 模型 + 放开沙箱
- [ ] `$wedding-photo-ai <一张测试图>` 能跑通并落地一张成片
