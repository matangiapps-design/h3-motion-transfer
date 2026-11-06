# 工作流节点与机制

三个后端跑的都是同一张图：「二创神器，保姆级超快动作迁移，支持1080p超长视频创作」。本地版是 `assets/h3-motion-transfer-local.json`（编辑器格式）。作者改图后先跑 `swap_run.py doctor`，它会拿应用的 `apiCallDemo` 核对输入节点。

| 后端 | 应用 / 图 |
| --- | --- |
| cn | `https://www.runninghub.cn/ai-detail/2118009753799585793` |
| ai | `https://www.runninghub.ai/ai-detail/2118009882855600130` |
| local | `assets/h3-motion-transfer-local.json` 在用户本机跑通后由 `setup-local` 存下的 API 图 |

## 输入节点（脚本设置的）

| nodeId | 类 | 字段 | 作用 |
| --- | --- | --- | --- |
| 336 | VHS_LoadVideo | video | 源片（force_rate=24）。音频同时送入 136 和 179 |
| 138 | PrimitiveStringMultiline | value | 提示词 |
| 378 | PrimitiveBoolean | value | 上下文开关。为 true 时必须给 383 |
| 383 | LoadVideo | file | 上一段成品，用于上下文注入 |
| 137/139/142/311/312/314/313/315/316 | LoadImage | image | image1..9 = `<Picture 1..9>`，依次接 136 的 `ref_images.ref_image_0..8` |

## 分辨率节点（脚本不设置）

| nodeId | 作用 | RunningHub 默认 | local |
| --- | --- | --- | --- |
| 375 | 目标视频百万像素 | 2.0（9:16 源片 → 1056×1856） | 跑通那次的值 |
| 366 | 参考视频缩放到百万像素 | 0.9 | 跑通那次的值 |

工作流内部按 375 和源片宽高比算生成尺寸（32 对齐），按 366 缩放参考视频，源片本身小于 366 时不放大。local 后端保留跑通那次的值，是因为那组参数已经验证过用户的显存放得下。换分辨率时，在 ComfyUI 里改好重新跑通，再 `setup-local` 一次。

## 其他节点

| nodeId | 类 | 作用 |
| --- | --- | --- |
| 136 | MiniMaxH3ReferenceToVideo | 参考生视频。参考视频及其音轨对应 `<Video 1>` |
| 348 | ComfyMathExpression | 生成长度 L = `align17(a + b)`，b 在开上下文时为 22，关时为 0 |
| 349 | ImageExpandBatch+ | 参考视频补帧到 L，`size` 直接接 348 |
| 353 | ImageFromBatch | 输出切片：从 0 或 22 开始，取源片帧数 |
| 384/386/396 | VideoFrameSample / AddGuide | 取上一段尾部 22 帧及其音频，用于 AddGuide |
| 399 | ColorTransfer | 开上下文时做色彩对齐 |
| 360/361/362/363 | SelfLift 双采 | 低分辨率首采 → 3D latent 上采样 → 高分辨率精修 |
| 344 | MiniMaxH3TemporalWindow | 时间分窗，帧窗口时长由 132 设定 |
| 414 / 415 | Spark 稀疏注意力 / Spectrum | 加速节点，只支持 NVIDIA。本地按自己的显卡取舍，见 README |
| 298 | SaveVideo | 唯一输出 |

## 动作节奏 ≈ R / L

H3 Ref2VA 会把参考视频的动作铺满整个生成长度。参考帧数 R 不等于生成帧数 L 时，成片动作会被整体拉伸，而输出又只截取前「源帧数」帧，于是续段会慢一拍，段尾的动作会被吃掉。现在的图里 349 和 348 用同一个 L，实测速度为 1.00；不要再另加一条补帧表达式。

上下文模式：L = align17(源帧 + 22)，参考视频用 repeat-last 补到 L。输出丢掉前 22 帧，保留源帧数，所以成片和源片逐帧等长。上一段成品必须和当前段用同一个生成尺寸，帧率都是 24fps。

## RunningHub 成本与耗时（plus、2.0MP、冷启动实测）

约 80s + 105s/秒素材，约 0.95 coins/秒耗时：

| 段长 | 耗时 | coins |
| --- | --- | --- |
| 3.0–3.6s | 286–399s | 268–373 |
| 4.1–4.7s | 395–481s | 378–462 |
| 5.6–5.7s | 571–665s | 550–631 |
| 6.4s | 677s | 647 |

开上下文的段大约贵 30–70%。只传一张人物图并不明显更便宜，因为按耗时计费。同参数重跑的耗时可能波动 35%，这是排队和机器差异。

## RunningHub 40 分钟硬上限

单个任务跑到约 2430s 会被强制终止，返回 `805 工作流运行失败`，不扣币。实测 14 次失败全部落在 2403–2462s，换 `ultra` 实例、换个人队列、重试都绕不过去。

- 素材不超过 6.5s 基本都能跑完；6.85s 以上撞线概率很高。
- 长段先切到 6.5s 以内。切口选在镜头切点上；如果是同一个镜头，后半段命名为 `X-2` 并开上下文。
- local 后端没有这条限制，片长只受显存和时间限制。

## 上传缓存和取消

- `uploads.json` 以「后端:路径」为 key，并校验 sha256。同名成品被覆盖后会重新上传，不会把上一轮的旧片当成上下文。
- 一个站上传的文件，另一个站和本地 ComfyUI 都看不到，所以缓存按后端分开。`state.json` 里未完成的 taskId 也记了后端，换后端续跑时会重新提交。
- 杀掉本地客户端不会取消 RunningHub 上的任务，它会一直跑到 40 分钟上限，期间占着并发槽，新提交会一直返回 421。用 `swap_run.py cancel --out <run> --id <段>` 取消（RunningHub 走 `/task/openapi/cancel`，本地走 `/interrupt` + `/queue delete`）。
