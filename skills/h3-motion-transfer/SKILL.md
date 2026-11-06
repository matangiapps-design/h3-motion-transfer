---
name: h3-motion-transfer
description: Use for H3 character-swap batch runs (RH cn/ai or local).
version: 4.1.0
author: jingchen573
license: MIT
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [runninghub, comfyui, minimax-h3, motion-transfer, character-swap, video, batch]
    homepage: https://github.com/wjc573/h3-motion-transfer
---

# H3 人物替换（动作迁移）批量流水线

用户提供切好段的源视频、每段要不要接上下文、人物设定图和替换要求。skill 逐段写提示词，串行生成，最后拼成整片并验收。三个后端运行的是同一张图（「二创神器，保姆级超快动作迁移」），输入节点号相同：

| 后端 | 运行位置 | 需要 |
| --- | --- | --- |
| `cn` | RunningHub 国内站 AI 应用 `2118009753799585793` | runninghub.cn 账号的 API key |
| `ai` | RunningHub 国际站 AI 应用 `2118009882855600130` | runninghub.ai 账号的 API key |
| `local` | 用户自己的 ComfyUI | 先在本机跑通 `assets/h3-motion-transfer-local.json`，再 `setup-local` |

安装和前期准备（key、本地插件与模型）见仓库 README：https://github.com/wjc573/h3-motion-transfer 。要点已写在下面「开跑前」一节。所有命令通过 `terminal` 在 skill 目录下运行（路径都相对 skill 目录）。

## When to Use

- 用户给一个切好段的文件夹和人物设定图，要把视频里的人换成设定图里的角色，同时保留动作、表情、口型和原声
- 续段"慢一拍"、接缝对不上、成片验收

不适用：H3 普通生成、只写提示词不跑片（装了 `h3-prompt-writing` 就走它）、要求重新创作分镜。

## 开跑前：确认后端（每台机器只做一次）

1. 后端取 `--backend` 参数或环境变量 `H3SWAP_BACKEND`（`cn` / `ai` / `local`）。两者都没设置时问用户一次，不要猜。
2. `python scripts/swap_run.py doctor`，结果必须是 `doctor: ready`。
   - `cn` / `ai`：要求 key 有效，并且能看到该站的应用。返回 901 说明这个 key 属于另一个站，换成对应的后端。
   - `local`：要求 ComfyUI 能连上，本地模板存在，模板里的节点在这台 ComfyUI 上都已安装。
3. `local` 后端没有模板时：先请用户在 ComfyUI 里打开 `assets/h3-motion-transfer-local.json`，按自己的显卡换好模型和加速节点，用自己的素材跑通一次。然后运行 `python scripts/swap_run.py setup-local`，从 ComfyUI 历史里取最近一次成功的运行作为模板。用户没跑通之前不要用 local 后端。

## 用户每次要提供

1. **文件夹**：段已切好，文件名决定顺序和上下文（见下表）。切段和要不要接上下文都由用户决定。
2. **人物设定图** 1..N：顺序就是 `<Picture 1..N>`。可以再加一张背景图，排在人物图后面。直接传原始多视图设定图，不用裁。
3. **替换要求**：谁换成谁；要不要换背景、去字幕、去水印。
4. 音频只用源片自带的原声。

## 命名与上下文

| 文件名 | 段 id | 上下文 |
| --- | --- | --- |
| `1.mp4` | 1 | 关（新的主编号一律冷启动） |
| `2-1.mp4` | 2-1 | 关（组内第一段） |
| `2-2.mp4` | 2-2 | 开，接 2-1 的成品 |
| `3.mp4` | 3 | 关（即使和 2-2 画面连续也不接） |

- 按自然序排，组内子编号必须从 1 开始连续，缺段直接报错。文件名只接受 `X` 或 `X-Y`，其他文件跳过并列出来。
- 同一个长镜头要无缝衔接时，用户切成 `X-1`、`X-2`…，从 `X-2` 起接前一段的成品。不同镜头之间的切换不需要上下文。
- `scan` 的提示只是建议，各提一次即可，用户不改就照跑：
  - `LONG`：RunningHub 后端的段超过 6.5s，容易撞到平台 40 分钟上限。
  - `SHORT`：段尾连着两个以上很短的镜头，可以把切口挪到硬切上。
  - `NOTE`：这一段开头和上一段结尾是同一个镜头，却是冷启动。
  - `TIP`：镜头较多时，按切点切细是可选的优化。

## 执行流程

| 步 | 做什么 | 命令 / 产物 |
| --- | --- | --- |
| 0 | 读 `references/prompt-rules.md`，再完整读 `references/prompt-template.md` | — |
| 1 | 扫描文件夹、校验命名和时长，本地实测硬切（24fps，不消耗 token），把提示列给用户 | `python scripts/swap_run.py scan --folder <dir> --out <run>` → plan.json、`shots/<id>.txt`（时间已填好的 `[Shot]` 行）、`shots/<id>.jpg`（每镜一行：首/中/尾帧） |
| 2 | 写提示词：① 看设定图写外观卡；② 在 2–3 张源片单帧上确认源人物的服装，裁出角落核对水印和字幕；③ 每段只看 `shots/<id>.jpg`，先确定这一段有谁、叠加物有没有变化，再填场景句、人物句和 `[Shot]` 行；④ 套模板写 `prompts/<id>.txt` | prompts/ |
| 2.5 | 机检提示词。有 ERROR 时 `run` 会拒绝提交 | `python scripts/swap_run.py lint --out <run> --chars <人物图张数>` |
| 3 | 逐段串行生成，可断点续跑，必须后台运行 | `python scripts/swap_run.py run --out <run> --char A.png --char B.png [--background bg.png] [--cast 5=2] --continue-on-failure` |
| 4 | 自动拼接，生成对比视频和验收报告 | combined.mp4 / compare_src_vs_out.mp4 / report.md / checks/ |
| 5 | 复核后交付验收表 | 见「验收」 |

- `run` 用 `terminal(background=True, notify=True)` 跑：单段要 5–20 分钟。
- 任务串行。`state.json` 记下 taskId，进程被杀后用原命令重跑即可续上，不要重复提交。同一个 run 目录只允许一个 `swap_run` 进程。
- **正式运行（默认）**：所有段的提示词写完并通过 lint 后，用一条 `run` 跑完全部，中途不停下来问用户。失败或超时的段记下来，接着跑下一段。全部跑完、拼接之后统一复核，在交付表里列出真有问题的段。要不要重跑由用户决定。
- **逐段测试模式**：只在用户明确要求「每段检查完再继续」时使用。一次 `--only` 一段，有问题就停下来，和用户讨论原因和改法。
- 新素材或新的人物映射：第一段的提示词先整段贴给用户审，确认后再跑。用户说「直接跑」时跳过这一步。
- `run --dry-run` 不提交、不花钱，打印每段要传的输入；local 后端还会把完整的 API 图写到 `<run>/_dry/<id>.api.json`。
- 只跑部分段用 `run --only 2 [--only 3]`，跑完每段打一行 `CHECK`，不拼接。用户在网页上跑好的段可以直接纳入：把成片放到 `segments/<id>.mp4`，在 `state.json` 写 `{"status": "SUCCESS", "out": ...}`。
- 取消任务用 `python scripts/swap_run.py cancel --out <run> --id <段>`。杀掉本地进程不会取消 RunningHub 上的任务，它会一直占着并发槽。
- 中止或取消批量任务后，交付一张盘点表：每段的状态、耗时、coins 和成品路径。
- 提示词被用户打回后重写：先把新提示词整份贴给他确认，再开跑。
- 开跑前先查同一素材的历史 run：`state.json` 里是 `SUCCESS` 且成品文件还在的段，先问用户是复用还是重跑。源片被重切或改过号的段不复用。旧提示词还是 `retaining the referenced appearance` 写法、没有外观卡的段也不复用。
- 重跑前把旧成片和旧提示词挪到 `segments/_backup/`、`prompts/_backup/`，文件名写清变量（如 `5_two_refs_wide_scene`），并把 `state.json` 里的旧记录改名保留。用户常要「留着备用」，不要覆盖。
- 用户在网页上自己跑的单段：用 `lint --file <txt> --video <源段>` 查提示词，用 `check --out <run> --id <id> --output <成片>` 查成片。
- `--no-lint` 只在用户明确要求非标准写法时用。`run` 要求 plan 里每一段都有 `prompts/<id>.txt`，已完成的段也不例外。
- 切口建议（只给用户参考）：<0.6s 的短插入镜头夹在两个同机位镜头之间时，模型会把两个相似镜头合成一个，并把插入镜头挪位。把切口挪到插入镜头后面的硬切上，实测镜头顺序能恢复正确。按原生帧率精确到帧切，音频同步切，新素材放单独目录。

## 提示词

规范全文在 `references/prompt-template.md`，这是唯一真源；速查在 `references/prompt-rules.md`；起点模板是 `templates/simple-swap-prompt.txt`（单人）和 `templates/simple-swap-prompt-2p.txt`（双人）。分工是：`<Video 1>` 负责动作、表情、口型和节奏；文字负责视频给不了的东西，即目标外观、谁换谁、场景锚点和每个镜头的状态。一帧画面就能确认的写；要两帧以上才描述得了的（顺序、速度、次数、轨迹）不写。

硬规则（每条都对应出过的错）：

1. **目标装扮写全**：每个 `<Subject N>` 写一张 40–80 词的外观卡，并写明 `instead of <源服装>`。只写角色名或 `retaining the referenced appearance`，成片会保留源片的衣服。
2. **装扮照搬，不改也不问**：长袍、广袖、肩甲、面纱、头冠全部保留，不问用户要不要改短袖。只有人物映射对不上时才提问。
3. **不提设定图的版式**：只用正面句 `<Picture N> provides only this character's identity and costume; pose, framing, and background come from <Video 1>.`。写 layout、multiple views、backdrop 这类词，即使是否定句，也会把设定图带进成片。
4. **只写在场的人，被挡的人也要换**：
   - 某个角色整段不在画面里，就不传他的图、不写他的 Subject，剩下的人从 `<Picture 1>` 重新编号（`--cast`）。
   - 不写人物关系和情绪。
   - 用 `whenever visible`，不用 `every frame`。
   - 背对、被挡、只露局部的人，必须写 `Wherever any part of <Subject N> shows, ...`。
   - 没有对应参考角色的伴舞、观众，写明保留原样。
5. **场景只写本段看得见的**：场景句只写这一段画面里实际出现的背景。单镜头段要在人物句里写清景别从哪到哪。
6. **镜头由脚本测，模型只填状态**：把 `shots/<id>.txt` 里的 `[Shot]` 行照拼图填完，写景别、谁在哪、朝哪、露出哪部分、一个粗动作、3–6 词的背景，镜头数和时间都不改。快切组（RAPID）按骨架只写一个共同状态。冷启动段保留 `At` 时间，续段不写时间。

- 每段一份提示词文件。外观卡和固定收尾句各段一字不差，其余部分按这一段的真实画面写，不要一份提示词套所有段。
- 默认去字幕、去水印。只写裁角实测到的位置，不转录文字内容。字幕的位置和形式中途变了，提示词跟着改。
- 和 `h3-prompt-writing` 同时加载时，人物替换提示词以本 skill 为准，不用它逐镜头写动作、接触和镜头运动的规则。

## 后端参数与差异

- 输入节点：源片 `336.video`，提示词 `138.value`，上下文开关 `378.value`，上一段成品 `383.file`，图片槽 `137/139/142/311/312/314/313/315/316` 依次对应 image1..9。详见 `references/workflow-nodes.md`。
- 分辨率不由脚本设置：
  - RunningHub 用应用默认值：目标 2.0MP（1080p），原视频压缩 0.9。
  - local 用跑通那次的模板值（375/366）。如果某段比跑通时的片段长，脚本会给出 WARN。
- RunningHub：实例用 `RH_INSTANCE`，默认 `plus`。单段不超过 13s 是硬上限，实际按不超过 6.5s 控制，因为平台单任务约 40 分钟会被强制终止。同一账号的任务串行，排队时返回 421，脚本会自动等待重试。
- local：没有时长上限，长度只受显存限制。超时时间用 `H3SWAP_LOCAL_TIMEOUT`，默认 6 小时。ComfyUI 地址用 `COMFYUI_URL`。

## 验收（report.md + 人工复核）

1. 每段帧数 = `round(源时长 × 24)`，允许 ±1 帧。
2. `speed` 在 0.95–1.05 之间，`max|lag|` 不超过 7 帧（8–15 帧算警告）。`unmatched` 超过一半时，时序数据不可信，按对照图判断。
3. 每段音频与源片的包络相关系数大于 0.99。合并成片的音轨时长等于视频时长，`assemble` 会自己核对。
4. 切点：镜头数相同时逐刀报偏移，≤6 帧 OK，7–12 帧 WARN。模型常把切点吸到附近的音乐重拍上，早切 0.4s 左右；只要镜头顺序对，判 WARN 接受。镜头数不同时先比原始硬切，逐刀都能对上就是分段折叠的差异，判 WARN。
5. **DRIFT 先排除误报**：景别收紧的硬切可能漏检，快速动作可能多检出一刀。对每个缺少或多出的切点，抽前后各 2–3 帧拼起来，确认是真切还是推拉，再下结论。
6. **机检通过不等于合格**：逐段看 `checks/<id>.jpg`，核对人数、有没有分身、被挡的人换没换装、背景是不是源场景、有没有切进设定图。镜头内有推拉的段或单镜头段，要另抽 5–6 个同一时刻的原片/成片单帧并排比对。快切组要按原始硬切逐刀比对。

## 坑

- RunningHub 关闭上下文时省略 `383`，不要传空值（会报 433）。local 后端会给 383 填当前源片，满足 COMBO 校验。
- 文件类输入不传时，会沿用应用作者保存的示例文件。所以每次都显式设置源片，不用的图片槽传空值。
- 上传缓存按「后端 + 路径 + sha256」记录。同名成品被覆盖后会重新上传，不会把旧片当成上下文。
- 人物设定图里的标志性配件（面纱、面具、肩甲）照实描述，不要以"会糊"为由删掉。
- 水印和字幕位置以抽帧裁角实测为准。整帧识图会漏报。
- 0.5s 抽帧拼图不能用来数人或认服装，同一个人在不同机位会被读成多个人。人数和服装要在单帧原图上确认，镜头状态只看 `shots/<id>.jpg`。
- 一段里塞 3 个以上动作节拍时，时长会被压缩。源片中"人物从画外走进来"的连续镜头，生成版常变成硬切。
- RunningHub 每次提交都会重置 seed。同一个错误在两次运行里落在同一位置，就不是随机问题，应该改单个变量做对比，不要靠重跑碰运气。
- 用户重切或改号后，要同步改名已完成的成片，并把 `state.json` 里的记录迁到新 id，否则已完成的段会被重跑。切分已带子编号的段时不要写成 `3-1-1`，把整组重新编号，原文件移到子目录（如 `_orig/`），否则会被重新扫描到。
- 杀进程要按命令行找到 `python … swap_run.py` 逐个杀掉，并确认计数归零。杀掉 bash 包装进程不会带走 python 子进程，残留进程会继续提交新任务，表现为莫名的 421 或重复提交。
- 重跑带上下文的段时，要清掉 `state.json` 里上游段的 `ctx_file`，让它用这次刚生成的成片重新上传。

## 文件

| 内容 | 位置 |
| --- | --- |
| 安装、key、本地准备 | 仓库 README：https://github.com/wjc573/h3-motion-transfer |
| 提示词规范 / 速查 / 模板 | `references/prompt-template.md`、`references/prompt-rules.md`、`templates/` |
| 节点表、上下文机制、成本 | `references/workflow-nodes.md` |
| 本地工作流（编辑器格式） | `assets/h3-motion-transfer-local.json` |
| 流水线 | `scripts/swap_run.py`（doctor / setup-local / scan / lint / run / check / assemble / cancel） |
| 后端客户端 | `scripts/rh_client.py`（RunningHub cn/ai）、`scripts/comfy_local.py`（本地 ComfyUI） |
| 检测 | `scripts/shotdetect.py`（硬切 + 拼图）、`scripts/lagcmp.py`（对齐）、`scripts/cut_drift.py`（切点对照） |
| 产物 | `<run>/`：combined.mp4、segments/、prompts/、shots/、checks/、report.md、plan.json、state.json、cast.json |
