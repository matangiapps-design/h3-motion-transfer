# H3 人物替换（动作迁移）skill

把一组切好段的视频里的人，换成设定图里的角色，同时保留动作、表情、口型和原声。生成方式三选一：

| 后端 | 在哪跑 | 应用 |
| --- | --- | --- |
| `cn` | RunningHub 国内站 | https://www.runninghub.cn/ai-detail/2118009753799585793?inviteCode=rh-v1495 |
| `ai` | RunningHub 国际站 | https://www.runninghub.ai/zh-cn/ai-detail/2118009882855600130?inviteCode=rh-v1495 |
| `local` | 自己的 ComfyUI | [`skills/h3-motion-transfer/assets/h3-motion-transfer-local.json`](skills/h3-motion-transfer/assets/h3-motion-transfer-local.json) |

三者跑的是同一张工作流。提示词写法、切点检测和验收都一样，只是生成的地方不同。

作者：jingchen573（B站：惊尘丶573，YouTube：jingchen573）

## 安装

1. 安装 skill，两种方式任选其一：

   ```
   hermes skills install wjc573/h3-motion-transfer/skills/h3-motion-transfer
   ```

   或者先把本仓库添加为 skill 源，再用 `hermes skills browse` / `search` 查找安装：

   ```
   hermes skills tap add wjc573/h3-motion-transfer
   ```

   也可以手动安装：把 `skills/h3-motion-transfer/` 整个文件夹复制到 Hermes 的 skills 目录，Windows 是 `%LOCALAPPDATA%\hermes\skills\creative\`，Linux / macOS 是 `~/.hermes/skills/creative/`。

   装完后新开一个会话才会生效。下文的 `scripts/...` 都是相对 skill 目录的路径。
2. 准备运行环境：
   - Python 3.9 及以上，安装 `pip install numpy pillow`。
   - FFmpeg：`ffmpeg` 和 `ffprobe` 都要在 PATH 里。
3. 按下面一节配置后端，然后在 skill 目录里运行自检，直到显示 `doctor: ready`：

   ```
   python scripts/swap_run.py doctor
   ```

## 选择后端

用环境变量 `H3SWAP_BACKEND` 指定，可选值是 `cn`、`ai`、`local`。每条命令也可以加 `--backend` 临时覆盖。

### RunningHub（cn / ai）

1. 在对应的站点注册，并在「API 控制台」里创建 API key。
2. 设置环境变量：
   - `RUNNINGHUB_API_KEY` = 你的 key。也可以把 key 写进 `~/.runninghub/api_key` 的第一行。
   - `H3SWAP_BACKEND` = `cn` 或 `ai`。

   要和 key 所属的站一致：CN 站的应用只能用 runninghub.cn 账号的 key，AI 站只能用 runninghub.ai 账号的 key。用错时 `doctor` 会报 `901 WEBAPP_NOT_EXISTS`，并提示你换到另一个后端。
3. key 的类型：普通会员 key 会显示 `apiType=NORMAL`，扣的是 RH 币。企业共享 key 会显示 `SHARED`，扣的是钱包余额，钱包为空时会报 605。
4. 可选设置：
   - `RH_INSTANCE`：实例类型，默认 `plus`（48G）。
   - `RUNNINGHUB_PROXY`：代理地址，如 `http://127.0.0.1:7890`；留空表示直连。不设置时使用系统的 `HTTPS_PROXY`。
5. 限制：
   - 单段建议不超过 6.5 秒。平台会在单个任务跑到约 40 分钟时强制终止它。
   - 同一账号的任务是串行的。
   - 1080p 下大约 1 coin/秒耗时；一段 4 秒的素材大约需要 7 分钟、400 coins。

### 本地 ComfyUI（local）

本地后端不自己搭图，而是复用你在本机跑通的那一次。所以必须先跑通一次：

1. 把 ComfyUI 更新到自带 MiniMax H3 节点的版本。用 ComfyUI-Manager 的「安装缺失节点」功能装齐插件，工作流用到的自定义节点如下：

   | 节点 | 插件 |
   | --- | --- |
   | VHS_LoadVideo | [ComfyUI-VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite) |
   | ImageExpandBatch+ | [ComfyUI_essentials](https://github.com/cubiq/ComfyUI_essentials) |
   | GetImageRangeFromBatch、ImageBatchMulti | [ComfyUI_Swwan](https://github.com/aining2022/ComfyUI_Swwan) |
   | PathchSageAttentionKJ、MiniMaxChunkFeedForward、MiniMaxLowVRAMAttention、MiniMaxH3MemoryEfficientSageAttentionPatch | [ComfyUI-KJNodes](https://github.com/kijai/ComfyUI-KJNodes) |
   | MiniMaxH3TemporalWindow | [ComfyUI-MiniMaxH3-TemporalWindow-SpatialTiles](https://github.com/mo-akkakk/ComfyUI-MiniMaxH3-TemporalWindow-SpatialTiles) |
   | SelfLiftSplitLowH3、SelfLiftSplitTransitionH3 | [ComfyUI-SelfLift-Split](https://github.com/wjc573/ComfyUI-SelfLift-Split) |
   | MinimaxH3LatentUpscaler3D | [Comfyui_Minimax_h3_latent_Upscaler](https://github.com/LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler) |
   | MiniMaxH3SparkAttentionAuto | [Spark-H3](https://github.com/zechengtang/Spark-H3)（只支持 NVIDIA RTX 30/40/50） |
   | SpectrumApplyMiniMaxH3 | [ComfyUI-Spectrum-MiniMax-H3](https://github.com/xmarre/ComfyUI-Spectrum-MiniMax-H3) |

2. 在 ComfyUI 里打开 `skills/h3-motion-transfer/assets/h3-motion-transfer-local.json`（安装后在 skill 目录的 `assets/` 里），按你的显卡调整：
   - 模型文件名换成你本地有的。画布上的 Model Links 注释里有官方模型的下载地址。
   - Spark、Sage、Spectrum 等加速节点如果你的显卡不支持，就换掉或旁路。非 N 卡一定要处理。
   - 「目标视频的百万像素」（375）和「缩放到百万像素」（366）按显存设置：0.9 约为 720p，2.0 约为 1080p。
   - **不要改这些节点的编号**：336、138、378、383、137、139、142、311、312、314、313、315、316、298。脚本靠它们填入每段的素材。
3. 用你自己的一段素材和设定图跑通，确认出片正常。尽量用你打算跑的最长的一段来测。
4. 保存模板，下面两种方式任选其一：

   ```
   python scripts/swap_run.py setup-local
   python scripts/swap_run.py setup-local --from my_workflow_api.json
   ```

   第一种从 ComfyUI 历史里取最近一次成功的运行；第二种用「导出（API）」得到的文件。

   模板默认存在 `~/.h3swap/local_workflow_api.json`。脚本会记下跑通那次的分辨率、片长和尺寸。
5. 设 `H3SWAP_BACKEND=local`，跑 `doctor`。如果 ComfyUI 不在 `http://127.0.0.1:8188`，用 `COMFYUI_URL` 指定地址。

**分辨率会自动适配**：每段都沿用你跑通时的 375/366，工作流会按源片的宽高比算出生成尺寸。某一段比跑通时的素材长时，脚本会提醒你可能爆显存。想换分辨率，就在 ComfyUI 里改好、重新跑通，再 `setup-local` 一次。

## 每次使用

对 Hermes 说清这几项即可：

1. **切好段的文件夹**。文件名决定顺序和上下文：
   - `1.mp4`、`2.mp4`… 各自冷启动，适合按镜头切换切开的段。
   - `3-1.mp4`、`3-2.mp4`… 是同一镜头拆开的段：`3-2` 接 `3-1` 的成品，开启上下文，实现无缝衔接。
   - 其他文件名会被跳过。

   要不要接上下文由你通过命名决定。视频时长就是成片时长，要提前裁好。
2. **人物设定图**，以及谁替换画面里的哪个人。多视图设定图直接给原图，不用裁。
3. 要不要去字幕、去台标，是否有其他要求。

Hermes 会按顺序完成：

1. 扫描镜头。
2. 逐段写提示词，第一段先给你审。
3. 后台串行生成。
4. 拼成整片，并做原片对比和验收。

产物在 run 目录里：

- `combined.mp4`：整片。
- `compare_src_vs_out.mp4`：原片和成片左右对比。
- `report.md`：逐段验收表。
- `segments/`：每段成品。

## 常见问题

| 现象 | 原因 / 办法 |
| --- | --- |
| `doctor` 报 901 WEBAPP_NOT_EXISTS | key 和站点不对应：换 `H3SWAP_BACKEND`，或换成该站账号的 key |
| 提交返回 605 NOT_ENOUGH_BALANCE | 企业共享 key 的钱包是空的，RH 币付不了这种 key 的费用。换普通会员 key |
| 任务跑到约 40 分钟失败（805） | 片段太长。切到 6.5 秒以内，同一镜头用 `X-1`/`X-2` |
| 一直 421 | 有任务占着并发。用 `swap_run.py cancel --out <run> --id <段>` 取消残留任务 |
| `setup-local` 找不到成功记录 | 还没在这台 ComfyUI 上跑通，或者改动了输入节点的编号 |
| 本地提交被拒，提示节点类型未安装 | 插件没装，或者和跑通时不是同一个 ComfyUI |
| 成片开头或结尾切进了设定图 | 提示词里写了设定图的版式。按 skill 的写法重写，`lint` 会拦下这种写法 |

## 隐私

- API key 只从环境变量或 `~/.runninghub/api_key` 读取，日志里会打码。
- RunningHub 后端会把素材和设定图上传到对应的站点；本地后端只和你自己的 ComfyUI 通信。

## 许可

MIT，见 [LICENSE](LICENSE)。工作流里用到的模型和插件各有自己的许可，使用前请自行确认。


## Still photo to motion (5-second clips)

For animating still images rather than replacing a person in an existing video, see [Photo-to-Motion: 5-second devotional clips](docs/photo-to-motion-5s.md). This is a separate image-to-video workflow and requires a configured image-to-video provider; the H3 video character-swap backend does not animate still photos on its own.
