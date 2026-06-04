---
name: chatgpt-image-face-hair-swap
description: 用 Playwright 接管本地已登录的 Edge，全自动驱动 ChatGPT 的 gpt-image（创建图片），把【参考图】人物的面貌特征（脸型/脸颊饱满度/五官比例/眉眼/鼻唇/神情）和发型，迁移到【底图】人物身上，同时严格保持底图原有的服装、姿势、构图、场景、光影、配饰与头饰（头纱/帽子/发冠）高度不变；追求摄影级自然融合（光向/色温/肤质/景深物理一致，避免 AI 味与塑料感）。每一轮产出都逐项审核并迭代，直接交付模型原生最高画质（不做后期超分）。支持单人与双人/多人（A↔A、B↔B 分别锁定），支持一张底图配多个参考。仅在用户显式输入 /chatgpt-image-face-hair-swap 并按规范上传两张人像（底图 + 参考图）时调用，不要自动触发。
disable-model-invocation: true
---

# ChatGPT 面貌 + 发型迁移全自动工作流

把两张人像交给 ChatGPT 网页版 gpt-image：把**参考图**人物的**脸 + 发型**迁移到**底图**人物上，**核心约束是底图的服装/姿势/构图/场景/头饰高度不变**。分工：你（Claude）负责角色判定、提示词撰写、流程编排、**每轮一致性审核**；ChatGPT 负责产图。

> 这与"保人物换背景"相反：那类任务锁人物、换环境；本任务锁**底图除脸与发以外的一切**，只把新脸新发自然嵌进去。两件事的提示词不能混用。

## 触发方式 · 仅手动触发
本 skill 已关闭模型自动调用（frontmatter `disable-model-invocation: true`）：**只能由用户显式触发，不会因为"看到两张人像"就自动跑**。（"全自动"指触发后 Playwright 自动驱动 ChatGPT 完成产图→下载→审核→迭代，不是指自动触发。）

### 规范触发格式
用户需显式输入斜杠命令，并按下面格式给出两张图与角色：
```
/chatgpt-image-face-hair-swap
底图：<文件名 / 路径 / "第1张">       # 要保留的成片：服装·姿势·构图·场景·光影·配饰·头饰全部保留
参考图：<文件名 / 路径 / "第2张">     # 只提供"脸 + 发型"，其衣服/背景/姿势一律不取
[参考脸特征：<可选，如"圆润饱满脸、大圆双眼皮、小鼻、唇形丰润；深色低盘发">]
[批量：底图A + 参考1 / 参考2…  （一张底图配多个参考时逐一列出）]
```
也接受一句话简写：`/chatgpt-image-face-hair-swap 把第2张的脸和发型换到第1张人物上`。

**收到触发后先校验，不满足就停下来要求用户补齐，绝不擅自开跑**：
- ☐ 恰好提供 2 张图（批量时：1 张底图 + N 张参考，且逐一明确）；
- ☐ 角色明确（哪张底图、哪张参考）；不明确就用 `AskUserQuestion` 二选一确认，并复述"将保留 X 的穿着/姿势/场景，只把 Y 的脸和发型迁移过去"；
- ☐ 两张都是人像、要迁移的人脸清晰可辨；
- ☐ 图片满足下方「上传图片格式要求」，不满足先让用户重传或先行转换。

### 上传图片格式要求
- **数量**：单组合恰好 **2 张**；批量按"1 底图 + 多参考"组织，每个组合各跑一轮。
- **文件格式**：**PNG 或 JPG/JPEG**（PNG 无损优先）。勿传 HEIC/WebP/GIF/PDF/多页图等；如有，先转成 PNG/JPG 再用。
- **分辨率**：长边建议 **≥ 1024px**，越清晰越好；过小或重压的图会直接拖累成片画质（网页端产物上限 1024×1536，输入太糊也救不回）。
- **人脸要求（尤其参考图）**：人脸清晰、无重度遮挡（口罩/墨镜/大角度侧脸/严重逆光会显著降低相似度），**正面或接近正面、光照均匀**者最佳。
- **构图匹配**：底图与参考图景别尽量接近（都半身或都近景）；差异过大时面貌迁移更易漂移。
- **方向**：图片须为**正立方向**；手机竖拍若带 EXIF 旋转，先按显示方向另存，避免模型按错误朝向理解人脸。
- **人数对应**：底图与参考图的人数与左右位置要能一一对应（双人见「双人/多人迁移」，需 A↔A、B↔B 可对上）。
- **隐私**：仅处理用户本人有权使用的人像；不得用于伪造、冒充或未经同意的换脸。

## 关键原则
- **发送给 ChatGPT 的提示词一律用英文**（gpt-image 对英文指令更稳、更不易跑偏）。本文档里**代码块中的英文 = 可直接粘贴进 ChatGPT 输入框的原文**，照搬即可；代码块外的中文是给你（Claude）编排/审核看的说明，**不要发给 ChatGPT**。填充占位符（场景、参考脸特征、具体偏差描述）时也**用英文**填写，不要把中文混进发出去的提示词。
- **先判定角色再开跑**：必须明确"哪张是底图（保留一切）、哪张是参考图（只提供脸+发型）"。不明确就先问用户（见「角色判定」）。
- **每个底图 × 每个参考都新开一个 GPT 对话**（避免上下文串味、面貌漂移累积）。
- **逐底图 × 逐参考处理**：一张底图可配多个参考脸；每个组合一个新对话。
- **每一轮产出都审核**：产出 → 下载原生全分辨率 → Claude 亲自看图，**双向比对**（脸/发是否像参考图 + 服装/姿势/场景是否仍是底图原样）→ 不达标就在同对话迭代 → 达标才进下一组合。
- **画质 = 模型原生最高，不做后期超分**。后期 Lanczos/锐化放大只会降质，**禁止**。靠提示词引导模型输出最锐利竖图，下载其原生产物（网页 gpt-image 竖图原生 **1024×1536**，即网页端最高清晰度；提示词里的"2K/2048px"仅为画质风格引导，实际像素仍是 1024×1536）。
- **诚实告知上限**：网页是全图重绘，换上去的脸**无法像素级 100% 复刻**参考图的身份；越是高度相似越要靠多轮迭代逼近。真正像素级身份锁定需局部重绘(inpainting)，画布涂抹难自动化——开跑前把这点讲清楚。

## 步骤 0 · 让 Playwright 接管已登录的 Edge（每个会话开头一次）
Playwright MCP 经 CDP 连 `localhost:9222`。Edge 须以远程调试 + **默认（已登录）配置文件**启动；若已普通模式运行，先关闭再重启（会丢未保存内容，**先征得用户同意**）。

```powershell
Stop-Process -Name msedge -Force -ErrorAction SilentlyContinue; Start-Sleep 3
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
$udd  = "$env:LOCALAPPDATA\Microsoft\Edge\User Data"
Start-Process $edge -ArgumentList "--remote-debugging-port=9222","--user-data-dir=`"$udd`"","--restore-last-session","https://chatgpt.com/"
Start-Sleep 5
Invoke-WebRequest "http://localhost:9222/json/version" -UseBasicParsing | Select -Expand Content
```
然后 `browser_navigate` 到 `https://chatgpt.com/`，snapshot 确认已登录。

## 角色判定（开跑前必须确定，否则容易白产）
两张图的身份决定一切，**绝不能猜反**：
- **底图（base）= 要保留的成片**：它的服装、姿势、构图、场景、光影、配饰、头饰（头纱/帽子/发冠）全部不动。
- **参考图（reference）= 只提供脸 + 发型**：其余信息（衣服/背景/姿势）一律不要。

判定规则：
1. 用户明说了就照用户的（如"把图2的脸换到图1上"→ 图1底图、图2参考）。
2. 没说清就用 `AskUserQuestion` 让用户二选一确认，并复述一遍"将保留 X 的穿着/姿势/场景，只把 Y 的脸和发型迁移过去"。
3. 上传顺序固定为**先底图、后参考图**，并在文字里写明"第一张是底图(保留一切)，第二张只提供脸和发型"，降低模型搞反的概率。
4. **多人时按身份映射，不按位置**：底图与参考图的人物左右位置常是镜像的；对应关系一律按身份/角色（新娘←新娘、新郎←新郎），先在心里核对清楚谁是谁，再写进提示词，绝不"左←左、右←右"。

## 总控循环（多底图 × 多参考）
```
for 每张底图 in 目录:
    for 每个参考脸 in 该底图的参考列表:        # 参考列表由用户指定；未指定先问
        新开对话 → 先传底图再传参考 → 发迁移提示词   # 步骤 1（多人=一条合并提示词一次换完）
        等待产出                                    # 步骤 2
        下载原生产物                                # 步骤 3
        审核（本轮，双向比对）                       # 步骤 4
        while 不达标: 同对话迭代 → 重下载 → 再审核   # 步骤 5（每次迭代都重新审核）
        若多人合并后仍有某脸不像/交叉混脸: 退两遍法    # 见「双人/多人迁移 · 兜底」
        达标 → 存为 <底图名>_face-<参考名>_final.png  # 步骤 6
```
> 多人默认**一次性合并换**（一条提示词换完所有人），不要一上来就拆两遍；两遍法是合并失败时的兜底。

## 步骤 1 · 上传两张图并发指令
1. `browser_navigate` 到 `https://chatgpt.com/`（首页即新对话）。
2. 点"添加文件等"(`composer-plus-btn`) → "添加照片和文件" → `browser_file_upload` **先传底图，再传参考图**（两张都传进同一条消息）。
3. 截图确认两张缩略图都出现，且顺序为底图在前。
4. **英文**提示词（见下方模板）`browser_type` 一次性 fill 进输入框（含换行），再 `browser_press_key Enter` 发送（type 时不要 submit，多行会中途触发）。

### 自然融合设计原则（撰写提示词前先想清这几点）
换脸/换发"假、像贴上去"的根因是新脸与底图物理不一致。要真实，提示词必须帮模型对齐：
1. **身份要素 vs 渲染要素分离**：从参考图只取**几何身份**——脸型轮廓、脸颊宽度/饱满度、下巴弧度、五官比例与间距、眉形、眼形与双眼皮、鼻形、唇形厚度、整体神情，以及发型形状与发色；**但光照、色温、白平衡、肤色受光要服从底图场景**，让新脸像在底图那束光里被拍到的，而不是另一张照片抠来的。
2. **受光一致**：先读底图人物脸上的受光方向/色温/软硬/强度，要求新脸按同样的光被渲染，保留底图原有的高光与阴影走向，避免新脸自带另一套打光。
3. **头部姿态与视线锁底图**：脸要替换，但**头的朝向、俯仰、视线方向、与肩颈的衔接**保持底图原样，否则会脖子接歪、视线跳。
4. **发际线与边缘自然**：发型按参考迁移，但发际线、碎发、与额头/耳朵/头饰的衔接要自然柔和，不要硬边或假发片感。
5. **遮挡优先级**：底图若有**头纱/帽子/发冠/刘海以外的头饰**遮住头发，则**只迁移露出来的那部分头发**，被遮挡处与所有头饰保持底图原样，绝不"穿透"头纱去补全发型。
6. **写实质感与风格对齐**：若参考图偏"AI/插画/磨皮"感而底图是真实照片，务必强制**贴合底图的写实摄影质感**——自然皮肤纹理与毛孔、真实材质反光、统一白平衡、轻微胶片颗粒、与底图一致的色调，**禁止**把换上去的脸做成塑料感/过度磨皮/过曝发光边。
7. **避免 AI 破绽**：明确禁止——脸接缝/色差、双下巴或畸形、五官不对称错位、牙齿/眼睛诡异、发丝乱码、与底图不一致的肤色块、违反物理的高光。

### 提示词模板 · 单人（英文 · 可直接粘贴；只替换 <…> 占位符，且用英文填）
```
I've uploaded two portrait photos. Use your image generation ability (gpt-image) to produce ONE brand-new image.
- IMAGE 1 = BASE photo: the finished shot to keep.
- IMAGE 2 = REFERENCE photo: use it ONLY for the person's facial likeness + hairstyle. Ignore its clothing, background and pose entirely.

TASK: Transfer the FACE (facial likeness) and HAIRSTYLE of the person in IMAGE 2 onto the person in IMAGE 1, so the result still looks like the exact same photo as IMAGE 1 — only this person's face and hair are now those of the person in IMAGE 2.

KEEP 100% IDENTICAL TO IMAGE 1 — do not alter any of these:
1. Scene and background (composition, camera angle, framing, perspective).
2. Lighting, overall color grade and white balance.
3. Body pose, standing/sitting posture, head orientation and gaze direction, position and scale within the frame.
4. Clothing — style, color, and every embroidery / sequin / pattern detail.
5. All accessories (earrings, necklace, gloves, etc.).
6. Headwear (veil, hat, tiara, floral piece) — fully unchanged; if any headwear covers the hair, replace ONLY the visible hair and leave covered areas and all headwear exactly as in IMAGE 1.
7. Hand poses and any held props — shape and position unchanged.

TRANSFER FROM IMAGE 2 — only these:
- Facial likeness: face-shape outline and cheek width/fullness, jaw/chin curve, proportions and placement of the features, eyebrow shape, eye shape and eyelids, nose shape, lip shape and thickness, and overall expression — matched to the person in IMAGE 2.
- Hairstyle: the reference's hair shape and hair color (applied only to the hair areas visible in IMAGE 1).
<optional, in English: key traits of the reference face, e.g. "round, full face; large round double-lidded eyes; small nose; full lips; dark hair in a soft low bun">

NATURAL BLEND · PHOTOGRAPHIC — this is a real camera photograph, not an illustration or 3D render:
- Render the new face under IMAGE 1's existing light — same light direction / color temperature / hardness — preserving the original highlights and shadow falloff on the face.
- Skin tone and white balance follow IMAGE 1's scene; natural skin texture and pores; no plastic look, no over-smoothing, no blown-out glowing edges.
- Lock head orientation, tilt, gaze and the neck/shoulder junction to IMAGE 1; keep the hairline and flyaways soft and natural, with no wig-cap hard edge.
- Match IMAGE 1's overall texture, grain and color so the face looks like part of the same single exposure.
- No AI artifacts: face seams or color mismatch, misaligned/asymmetric features, deformed or extra structures, weird teeth or eyes, garbled hair strands, skin-tone patches that don't match IMAGE 1, physically impossible highlights.
<if the reference looks AI/over-smoothed: make the swapped-in face match IMAGE 1's real-photo texture; do NOT carry over the reference's plastic/smoothed look.>

OUTPUT: highest quality, ultra-sharp, fine detail, 2K-level (long edge near 2048px) VERTICAL portrait, crisp and clean, realistic and natural; keep IMAGE 1's original aspect ratio. Output ONE image only.
```
> 横构图底图：把 `VERTICAL` 改为 `HORIZONTAL`，并把结尾改为 `keep IMAGE 1's original (horizontal) aspect ratio`。

### 双人 / 多人迁移（默认：一条合并提示词、一次性全换）
**经验证的最佳做法 = 一次性把所有人在同一条提示词里换完**（不是分两遍）。在「KEEP 全保留」之后，按**人物身份**逐人写一个 TRANSFER 小块（Bride / Groom 或 Person A / Person B），ChatGPT 一次出图即可同时换好两张脸+发型。

**铁律 · 按身份映射，不按左右位置**：底图与参考图里两人的左右位置**常是镜像的**（例如底图"左新郎右新娘"、参考"左新娘右新郎"）。映射必须**新娘←新娘、新郎←新郎**这样按身份/角色对应，**绝不能按"左←左、右←右"的屏幕位置对应**，否则会张冠李戴。提示词里要把这一点对模型讲明。

把单人模板整体替换为下面这段英文（双人 · 可直接粘贴；按实际身份与特征用英文填 <…>）：
```
I've uploaded two portrait photos.
- IMAGE 1 = BASE photo: keep EVERYTHING in it unchanged.
- IMAGE 2 = REFERENCE photo: use it ONLY for the people's facial likeness + hairstyles.

Keep EVERYTHING from IMAGE 1 unchanged — the exact same scene/background, camera angle, framing and composition, lighting and color grade, each person's pose and position, all clothing with its colors and patterns, all accessories, all headwear (veil/hat/tiara/floral piece), and any held props — all identical.

ONLY change the people's faces and hairstyles to match the corresponding people in IMAGE 2. MATCH PEOPLE BY IDENTITY/ROLE, NOT by left-right position — they may be on opposite sides in the two photos:
- The BRIDE (the woman) in IMAGE 1 ← the face of the BRIDE in IMAGE 2: <key traits in English, e.g. rounder soft face, full cheeks, large round double-lidded eyes, small soft nose, full lips, fair skin>. Replace her visible hair with that reference's hairstyle (<e.g. dark hair in a soft, slightly volumized low updo>), but keep IMAGE 1's veil/headpiece exactly as they are; if headwear covers the hair, change ONLY the visible hair.
- The GROOM (the man) in IMAGE 1 ← the face of the GROOM in IMAGE 2: <key traits, e.g. rounder youthful face, full cheeks, soft jawline, calmer narrower eyes> — and his hairstyle (<e.g. short black textured slightly spiky hair with a side-swept fringe>), replacing the original hair.

Do NOT cross the faces (put each reference face on the matching base person), and do NOT blend two faces into one person.

Render each new face under IMAGE 1's own lighting (same direction / color temperature / hardness) for a seamless, photorealistic blend; natural skin texture and pores, no plastic look, no over-smoothing, no seams or color mismatch at the hairline/neck; match IMAGE 1's real-photo texture and color grade.
<if IMAGE 2 looks AI/over-smoothed: make the swapped-in faces match IMAGE 1's photorealistic texture; do NOT carry over the reference's plastic/smoothed look.>

Do NOT alter the clothing, accessories, poses, props, background, framing or composition in any way. This is a face-and-hair swap only. Output ONE image, highest quality, ultra-sharp, realistic and natural, keep IMAGE 1's original aspect ratio.
```
> 三人及以上：照此再加 `The <role> in IMAGE 1 ← the face of the <role> in IMAGE 2: …` 小块，每人一块，并始终强调按身份对应、不要交叉/混脸。

**兜底（仅当一次性合并没换好时才用）= 两遍法**：若一次合并后**某一张脸不够像**、或**两张脸被交叉/混到一个人身上**，再退回分两遍：第一遍只换 A、其余人锁死；下载达标后**用第一遍的成片作为新底图、开新对话**只换 B。两遍法更稳但更慢，所以只在合并法失败时启用。单遍只换一个人时，在英文提示词的 TRANSFER 段只写要换的那个人，并加一句锁死其他人：
```
In this pass, change ONLY the <role, e.g. groom>'s face and hair (matched by identity to the <role> in IMAGE 2). Leave every other person completely untouched — same face, hair, clothing and pose as IMAGE 1.
```

## 步骤 2 · 等待生成
约 1–2 分钟。轮询 `browser_wait_for {time:30~60}` + 截图，直到出现"已生成图片：…"。生成中显示占位点阵 + "正在生成更细致的图片"。

## 步骤 3 · 下载原生全分辨率（审核用，也是最终交付）
浏览器内 fetch（同源带 cookie）抓最新生成图 → base64 → PowerShell 解码 PNG。

取最新生成图 URL：
```js
() => {
  const u=[...document.querySelectorAll('img')].map(i=>({s:i.src,w:i.naturalWidth,h:i.naturalHeight}))
    .filter(o=>o.s&&o.s.includes('estuary')&&o.w>=1000&&o.h>=1400&&!o.s.includes('original'));
  const seen=new Set(),r=[]; for(const o of u){const id=(o.s.match(/id=([^&]+)/)||[])[1]; if(id&&!seen.has(id)){seen.add(id);r.push(o.s);}}
  return r[r.length-1];
}
```
fetch 转 base64（`browser_evaluate` 带 `filename:"x.b64"` 存盘）：
```js
async () => { const r=await fetch("<上面拿到的URL>"); const b=new Uint8Array(await r.arrayBuffer());
  let s=''; for(let i=0;i<b.length;i++)s+=String.fromCharCode(b[i]); return btoa(s); }
```
解码（不做任何放大/重采样，保持原生像素）：
```powershell
$s=(Get-Content x.b64 -Raw).Trim().Trim('"') -replace '\s',''
[IO.File]::WriteAllBytes("out.png",[Convert]::FromBase64String($s))
```
`Read out.png` 审核。

## 步骤 4 · 本轮一致性审核（Claude 亲自看图，双向比对）
**A. 脸/发是否成功迁移自参考图**（与参考图比）：☐脸型轮廓/脸颊饱满度像参考 ☐下巴弧度像参考(没被原图带跑) ☐五官比例/眉眼/鼻唇像参考 ☐神情接近 ☐发型形状与发色像参考 ☐看起来确实是参考图那个人。
**B. 底图是否原样保留**（与底图比）：☐场景/背景/构图/机位 ☐光影与整体色调 ☐身体姿态/头朝向/视线/画面占比 ☐服装款式颜色纹样 ☐配饰(耳饰/项饰/手套等) ☐头饰(头纱/帽子/发冠，遮挡处未被穿透补发) ☐手势与道具。
**C. 融合质量**：☐新脸受光与底图一致、无另一套打光 ☐肤色白平衡贴合底图 ☐无脸部接缝/色差/硬边 ☐发际线碎发自然无假发片感 ☐写实质感、不塑料、未过度磨皮 ☐无畸形/不对称/诡异牙眼/发丝乱码 ☐整体像同一次曝光、画面锐利通透。
**双人**另查：☐A↔A、B↔B 未错位/未混脸。
**每一轮（含每次迭代后）都重新执行本审核**，把结论简述给用户；A/B/C 任一有明显问题即判不达标，走步骤 5 迭代。

## 步骤 5 · 不达标则迭代（同对话；每次迭代后回步骤 3–4 重新审核）
针对具体偏差追加纠正指令。**这些追加指令同样用英文发送**，按实际偏差用英文填 <…>。常见三类：

**① 脸不够像参考图**（最常见）：
```
The direction is right, but the swapped-in face doesn't look enough like the person in IMAGE 2 (the reference) — <state the gap in English: face too wide/narrow, eye shape off, nose/lip proportions wrong...>.
Redo it: make "match the facial likeness of the person in IMAGE 2" the top priority — face-shape outline, cheek fullness, jaw/chin curve, feature proportions, eyebrows, eyes, nose and lips, and expression all 1:1 to IMAGE 2; hairstyle per IMAGE 2 too. Keep everything else (IMAGE 1's clothing, pose, composition, scene, lighting, headwear) exactly as the previous version, and keep rendering the new face under IMAGE 1's light for a natural blend. Output highest quality, long edge near 2048px, vertical.
```

**② 底图被改动了**（脸像了，但衣服/姿势/场景/头饰变了）：
```
Keep the face and hairstyle — don't change them. But you altered parts of the base that must stay fixed — <state what changed in English: clothing pattern / pose / veil / background...>.
Redo it: IMAGE 1's clothing, pose, head orientation and gaze, composition and camera angle, scene/background, lighting and color, and all accessories and headwear must be 1:1 with IMAGE 1 — as if you only replaced this person's face and visible hair and left every other pixel untouched. Keep outputting highest quality, vertical.
```

**③ 脸像但"贴上去/假"**（接缝、塑料感、打光不对、发际线硬）：
```
Keep the facial likeness and the base unchanged; only fix the blend realism so the new face looks like it was actually shot in this photo:
- Match the lighting — re-render the new face under IMAGE 1's own light direction / color temperature / hardness; drop any second lighting it brought in, and add highlights and shadows consistent with IMAGE 1.
- Remove seams/color mismatch — no hard edge or color boundary between the face and the neck/hairline; unify skin tone and white balance to IMAGE 1.
- Make the hairline and flyaways transition naturally, with no wig-cap look.
- Match IMAGE 1's real-photo texture: natural skin texture and grain, no plastic look, no over-smoothing, no blown-out glowing edges.
Keep everything else the same. Output highest quality, long edge near 2048px, sharp, realistic and natural.
```
对比新旧版择优。

## 步骤 6 · 本组合收尾 → 下一参考/下一底图
- 达标产物存 `<底图名>_face-<参考名>_final.png`（原生像素，不放大）。
- 清理该轮 `.b64` 与中间截图。
- 回总控循环：同一底图换下一个参考脸（新开对话），或处理下一张底图；双人若用两遍法，第二遍以第一遍结果为底图。
- 全部完成后给用户一张交付清单（每个"底图×参考"组合的最终文件 + 审核结论 + 仍存在的不足）。

## 失败排查
- `connect ECONNREFUSED ::1:9222`：Edge 没以调试模式起 → 回步骤 0。
- 上传后缩略图缺失或顺序反了：等几秒重截图；务必确认**底图在前、参考图在后**，否则重传。
- 模型把图搞反（保留了参考图、改了底图）：在英文提示词最前面重申一句 `IMAGE 1 is the BASE — keep it; IMAGE 2 only provides the face and hairstyle.`，并把 A↔A、B↔B 对应再写一遍。
- 一直不出图：检查是否误触"深度研究/网页搜索"模式；新对话重发；确认账户额度。
- 怎么改脸都不够像：坦诚这是网页全图重绘的固有上限，建议改用支持局部重绘(inpainting)的工具做像素级身份锁定。
