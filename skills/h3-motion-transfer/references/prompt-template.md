# H3 人物替换提示词（动作迁移）

本文件是唯一真源，skill 外没有其他维护版本。起点模板：单人 `templates/simple-swap-prompt.txt`，双人 `templates/simple-swap-prompt-2p.txt`（三人以上照双人版加 Subject）。

## 核心分工

`<Video 1>` 给动作、表情、口型、节奏和镜头运动；文字只写视频给不了的东西：

1. **目标人物长什么样**（外观卡，写全）
2. **谁换谁**（用源人物服装特征定位）
3. **场景锚点**（真实场景的主要可见元素）
4. **每个镜头的状态**：景别、谁在画面里、站在哪、朝哪、露出哪部分、一个粗动作、背景

状态和过程的界线：**一帧画面就能确认的写；要两帧以上才描述得了的不写。**写错的过程会和视频参考打架，把节奏拉偏；漏写的状态模型会自己补，常见补法是退回原演员、换成灰底、给不在场的人补镜。

| 写（单帧可确认） | 不写（交给 `<Video 1>`） |
| --- | --- |
| 景别：close-up / medium / wide / low-angle view of the legs | 先后顺序（then, after, finally）、次数 |
| 在场的人、只露的部位（only her hair and shoulder show） | 速度、节拍（quickly, slowly, suddenly） |
| 前后左右、遮挡、在画面中的大小（small in frame） | 哪只手哪条腿、手势轨迹、接触过程 |
| 朝向：facing the camera / profile facing left / back to the camera | 表情变化、情绪变化 |
| 一个粗动作 ≤8 词：dances, sings into a handheld mic | 镜头运动路径 |
| 整镜一致时可加一个表情/嘴部状态词：calm, mouth closed | 歌词、台词、口型内容 |
| 背景 3–6 词：the dotted LED wall | 按拼图间隔猜出来的切点 |

## 写作步骤（一遍写完）

1. **外观卡**：识图看人物设定图，给每个目标写 40–80 词英文：hair color/style and ornaments → face details → costume layers from top to bottom with colors, materials, patterns → signature accessories → footwear。一个任务写一次，所有段一字不差复用（只有 Subject/Picture 编号随本段上场的人变）。设定图里没有的配件不写。
1.5 **本段有谁**：看 `shots/<id>.jpg` 每镜首/中/尾帧，确定这一段真实出现的人（被挡在身后、只露袖子也算出现）。只有一个人就用单人模板、只传这个人的图（`--cast`）。
2. **源人物特征、水印**：在 2–3 张源片单帧原图上确认每个源人物的服装特征（`the man in the dark red suit`）；台标、字幕条裁角复看位置。
3. **镜头状态**：`scan` 已在本地实测硬切（24fps），生成了 `shots/<id>.txt`（时间已填好的 `[Shot N]` 行）和 `shots/<id>.jpg`（每镜一行：首/中/尾帧）。每段只看这一张图，照图填 `<...>`。时间和镜头数不改。
4. 复制模板，填满所有 `{...}`，把填好的 `[Shot]` 行放进 `detailed_description`。
5. `python scripts/swap_run.py lint --out "<run>" --chars <人物图张数>`，有 ERROR 就改。

不要逐帧分析、不要每 0.5s 抽帧识图、不要自己重新测切点。一段一张拼图就够。

## 各部分写法

### subject_definitions

每个目标一行，顺序固定：来自哪张 `<Picture N>` → `wearing the reference costume instead of <源服装>` → 冒号后接外观卡 → `<Picture N> provides only this character's identity and costume; pose, framing, and background come from <Video 1>.` → `This character replaces only <源人物特征> in <Video 1>.`

- 只写角色名（Han Li）、只写 `from <Picture 1>`、只写 `retaining the referenced appearance`，都等于没写，成片会保留源片的衣服。
- 装扮整套照搬：长袍、广袖、长裙、肩甲、披风、面纱、头冠全部保留。**不提议、不询问**改短袖、收袖、去肩甲、换现代装；衣服和动作的配合交给模板里的 `letting sleeves, hems, hair, and accessories move naturally`。半透面纱照实写半透。
- **不要写设定图的版式**：`not its layout, background, pose, or multiple views`、`nothing from the plain backdrop of the reference sheet` 这类否定句会把设定图带进成片（实测结尾切进设定图、变灰底、出分身）。只用上面那句正面表述，再靠场景锚点把画面拉回源场景。

### summary / retention_analysis

照模板。summary 里要去掉的叠加物只写实测位置（`the logo in the upper-right corner`、`the subtitle bar along the bottom`），不转录文字；没有就删掉对应短语。音轨写 `Source audio: fully_copy`，不虚构 `<Audio N>`。

### detailed_description

顺序固定：场景句 → 人物句 →（可选）隐藏部位句 →（有切点时）`[Shot]` 行 → 模板里的固定收尾句。

**没有映射的人**（伴舞、观众、路人）：在场景句里把他们当作场景的一部分写出来，并注明保留原来的样子（`... and the source's backup dancers in black at the sides`，`the backup dancers keep their own black outfits`），避免他们也被换成参考角色。trouble 第 15 段这样写后，伴舞保持了黑衣。

**场景句**：`The target video keeps the source's <真实场景 + 主要可见元素> in every frame. Lighting only tints the image and never changes costume colors.` 场景写正面的、**这一段**画面里确实有的东西，不跨段统一：只有中近景的段写了「红灯条、台前红灯、反光地面」，模型会为了把它们放进画面把镜头拉成全身全景（trouble 第 5 段实测；只写亮白 LED 屏后开头景别对上，speed 0.865→1.000）。单镜头段没有 `[Shot]` 行，要在人物句里写景别从哪到哪（`a medium shot from her head to mid-thigh ... tightens to a waist-up shot`）和「腿、脚、地面始终不入画」；不写要避免的背景（plain studio、gradient background）。灯光句是彩色舞台灯改衣服颜色时加的，源片没有明显彩灯可以删。

**人物句**：只点名这一段里真实出现的人。每个人写 `<Subject N>, the <5–12 词短外观>,` + 相对位置（前/后、左/右）+ 朝向 + 一个粗动作。不写关系和情绪（「暧昧对唱」「亲密互动」会让模型给不在场的人补镜）。镜头内有先后变化时只写开头那一帧的状态，不用 then 串起两个状态（lint 会拦）。

**隐藏部位句**：任何目标人物在本段里背对镜头、被人挡住或只露局部时必写，否则被挡的人会保留原演员的头发和衣服：
`Wherever any part of <Subject 2> shows, even only the back of her head or a shoulder, it is <Subject 2>'s <具体发型> and <从背后看得见的服装部件>.` 要写从那个角度真正看得见的部件（背后看得见发饰、肩甲、披风，看不见领口和胸前饰品）。两个人都会只露局部时各写一句：从画边伸进来的手臂写那个人自己的袖子（`even only an arm reaching in from the frame edge, it is <Subject 2>'s dusty blue wide sleeve ...`），否则她的手臂容易被画成身边那人的广袖。只拍到腿的镜头也在这句里补一句 `wherever only legs show, they are the long hems of their robe and skirt with their boots and shoes`。

**[Shot] 行**：从 `shots/<id>.txt` 复制，照 `shots/<id>.jpg` 填。每行一个状态，25–45 词。冷启动段保留开头的 `At mm:ss.mmm,`：单变量实测去掉时间更差（切点偏差变大、全景被压短）。

- 完整外貌只在 Subject 行写一次；镜头行只写当拍看得见的部位（`only his robe hem and boots`）。
- 前后站位用外貌绑定：`<Subject 2>, the high-topknot woman, stands behind him on the right`，不要只写 `S2 is behind`。
- 宽景、全身镜头写人在画面中的大小和位置（`small in frame at center stage, full body`）和 1–2 个场景主体，否则容易被前一个近景拉长替掉。
- 本镜只有一个人时，只写这个人；不写「另一个人不在」。只有看过首/中/尾三帧都确实没有的人才算不在；被挡在身后的人仍然在，要写他在哪、露出什么。
- `RAPID` 行（一串很短的快切）保留骨架里的 `a quick-cut passage of N very short shots ..., keeping every quick cut of the source`，冒号后只补一个共同状态（景别、谁在左右、朝向）和背景，不拆成多个镜头，也不用 then 串前后背景（组内背景从暗到亮时，暗的那部分写进场景句：`... in the first moments, and ... for the rest`）。实测 3.3s 内 12 刀、最短 3 帧的段落这样写，源片每刀都在成片 ±3 帧内复现，不必为快切切段。
- RAPID 组里的切口只是同一组人的景别推拉（中景→脸部近景）时，按一个普通镜头写景别起止（`a medium two-shot tightening to a close-up of both faces`）；镜头数仍照 scan。
- 只露腿脚的镜头写**目标**的下半身装扮（长裙下摆、靴/鞋），不写源片的光腿、高跟；否则会退回原服装。
- scan 只认硬切，叠化会被并进一个镜头：拼图里看到镜头末尾叠化成另一个画面时，在该行加一句 `the shot ends on a dissolve into <新画面的景别和人物>`，不要为它新增 `[Shot]` 行。
- 写背景时用场景里的正面名词（`the brightly lit pale LED screen`），不用 `white backdrop` 这类词，lint 会提醒。
- 不加 `the shot cuts to` 之外的镜头运动描写。
- 某个映射角色整段都不在画面里（拼图每镜首/中/尾都没有）：这一段**不传他的图、不写他的 Subject**，按本段真实人数重写整份提示词（单人段用单人模板），留下的人从 `<Picture 1>` / `<Subject 1>` 重新编号，外观卡一字不改。用 `run --cast <段id>=<--char 序号>` 记到 `cast.json`，脚本只传这些图。不要一份双人提示词套所有段，也不写「他不在」「alone」。

**只有一个镜头**（scan 显示 1 shot）：不写 `[Shot]` 行，状态写在人物句里。

### 长单镜头与续段（上下文）

长单镜头由用户切成 `X-1`、`X-2`…，`X-2` 起开上下文接前一段成品。续段提示词：

- Subject 行、场景句和前一段一字不差。
- 人物句写**这一段开头的状态**（谁在哪、朝哪），不重演前情、不重新安排入场。
- 上下文前缀会改变生成时间轴，续段的 `[Shot]` 行不带 `At` 时间，只保留顺序（scan 生成的骨架已经这样处理）。这是保守做法，续段带时间是否更好尚未实测。

### 可选优化：切细

一段只含一个镜头、切口落在硬切上时，没有切点要复刻，通常最稳。`scan` 对镜头多（≥4）或含快切的段会打 `TIP`，这是建议：给用户提一次，由用户决定；不自动切，也不因为没切就拒跑。

## 默认范围

- 背景、画风未提：沿用源片。用户给了背景图（`<Picture N+1>`）并明确要换时，场景句改写目标环境。
- 字幕、视频水印：默认去除，只写位置；场景内真实的招牌、屏幕内容、衣服图案不算水印。
- 口型：只复制对应源人物本来的嘴部动作；声轨里有歌声不代表每个人都在唱。
- 音频：完整保留源音轨和配乐；不转录歌词台词。只有用户要求改台词时才写 `<d>[Language] 原文</d>`。
- 特殊要求：只加用户明确提出的；不加泛化负面词列表。
- 除人物映射对不上外，不就装扮、背景、字幕水印向用户提问，按本文件默认处理。

## 输出契约

只输出六段，顺序不变：`subject_definitions`、`summary`、`retention_analysis`、`detailed_description`、`overall_soundscape`、`non_diegetic_music`。正文英文，不带解释、代码围栏、`#` 注释行、未填的 `{...}` 或 `<...>`。

## 示例（虚构，只示范格式和详略）

源片：穿灰色卫衣的男子和穿黄色运动背心的女子在练功房跳舞，scan 测得 3 个镜头（切点 1.500、2.750），左下角有水印。`<Picture 1>` 银发白袍剑客，`<Picture 2>` 黑马尾红外套女子。真实任务必须按当前素材重写，不要照抄服装。

```text
subject_definitions:
<Video 1> is the source video being edited and the authority for its performance, visual structure, and timing.
<Subject 1> is the man from <Picture 1>, keeping the referenced face and wearing the reference costume instead of the source grey hoodie: shoulder-length silver hair tied back with a black cord, a white cross-collared inner robe, a long pale grey outer robe with wide sleeves and silver cloud embroidery along the hems, a black leather belt with a hanging green jade pendant, and black cloth boots. <Picture 1> provides only this character's identity and costume; pose, framing, and background come from <Video 1>. This character replaces only the man in the grey hoodie in <Video 1>.
<Subject 2> is the woman from <Picture 2>, keeping the referenced face and wearing the reference costume instead of the source sports outfit: long black hair in a high ponytail tied with a red ribbon, a crimson fitted jacket with gold buttons over a black high-collared top, a knee-length black pleated skirt, a gold armband on her left upper arm, and red ankle boots. <Picture 2> provides only this character's identity and costume; pose, framing, and background come from <Video 1>. This character replaces only the woman in the yellow sports top in <Video 1>.

summary:
[video editing + reference generation + audio reuse] The target video is an edited version of <Video 1>. Replace the man in the grey hoodie with <Subject 1> and the woman in the yellow sports top with <Subject 2> in their full reference costumes, keep the source environment, visual style, shot structure, and soundtrack, and remove the watermark in the lower-left corner.

retention_analysis:
<Video 1>: partially_preserved - only the mapped appearances and designated overlays are edited; preserve the source performance, environment, visual structure, and timing.
<Subject 1>: fully_preserved - retain the identity, hairstyle, costume, and accessories defined by <Picture 1> while following the mapped source performer.
<Subject 2>: fully_preserved - retain the identity, hairstyle, costume, and accessories defined by <Picture 2> while following the mapped source performer.
Source audio: fully_copy - reuse the complete synchronized source soundtrack as the complete final audio track without trimming, replacement, or added layers.

detailed_description:
The target video keeps the source's rehearsal studio: a wall-length mirror, pale wooden floor, and ceiling strip lights in every frame.
<Subject 1>, the silver-haired man in the pale grey wide-sleeved robe, and <Subject 2>, the black-ponytailed woman in the crimson jacket, dance side by side facing the mirror.
Wherever any part of <Subject 1> shows, even only his back or a shoulder, it is <Subject 1>'s tied silver hair and pale grey wide-sleeved robe.
[Shot 1] Medium shot of both from the front: <Subject 1> on the left, <Subject 2> on the right, both facing the camera and dancing; background: the mirror wall.
[Shot 2] At 00:01.500, a close-up of <Subject 2> at center facing the camera; <Subject 1> stands behind her on the right with his back to the camera, only his shoulder and hair showing; background: ceiling strip lights.
[Shot 3] At 00:02.750, a wide frontal view of the studio: both dance at the center, full body and small in frame, <Subject 1> on the left; background: the mirror wall and wooden floor.
These notes only identify who is visible, where they are, which way they face, and the background; every movement, gesture, expression, lip movement, and its exact timing follows <Video 1>. Keep each reference costume complete whenever that character is visible, letting sleeves, hems, hair, and accessories move naturally with the copied motion. Each character appears only where the mapped source performer appears and moves the mouth only as that performer does, adding no lip-sync to backing vocals. Keep the source editing exactly: every existing cut at its original time, no added or merged cuts, and the original speed. Remove the watermark in the lower-left corner, naturally restoring the covered image with temporal consistency and without cropping, zooming, blurring, or covering it. Keep the complete source soundtrack synchronized throughout.

overall_soundscape:
Retain the source ambience and physical sound effects at their original timing and levels as part of the reused soundtrack.

non_diegetic_music:
Retain the original source music with its existing synchronization, rhythm, and dynamics.
```

## 自检

- 每个 Subject：`<Picture N>`、`instead of` 源服装、完整外观卡（≥两种颜色）、`provides only ... identity and costume` 正面句；没有 layout / multiple views / backdrop 这类词。
- 场景句写的是源片真实可见的东西。
- 人物句只点名本段真实出现的人；被挡/背对的人有 `Wherever any part of ...` 句。
- `[Shot]` 行数和时间等于 scan 实测；每行只有状态，没有 then / after / quickly / twice。
- 没有向用户提任何改装扮的问题。
- `swap_run.py lint` 无 ERROR。
