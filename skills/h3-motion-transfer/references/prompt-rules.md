# 人物替换提示词规范（速查页）

完整规范是 `references/prompt-template.md`（唯一真源）；起点模板是单人 `templates/simple-swap-prompt.txt`、双人 `templates/simple-swap-prompt-2p.txt`；写完跑 `scripts/swap_run.py lint`。skill 外没有其他维护版本。

## 一页速记

| 项目 | 写法 |
| --- | --- |
| 分工 | 视频给动作/表情/口型/节奏；文字给外观、映射、场景、每镜状态。单帧能确认的写，要两帧才描述得了的不写 |
| 目标外观 | 每个 Subject 一张 40–80 词外观卡 + `instead of <源服装>`；所有段一字不差 |
| 装扮调整 | 不改、不问（长袍、广袖、肩甲、面纱、头冠照搬） |
| 设定图 | 只写 `<Picture N> provides only this character's identity and costume; pose, framing, and background come from <Video 1>.`；不写 layout / multiple views / backdrop，否定句也会把设定图带进画面 |
| 场景 | 一句正面锚点：真实场所 + **本段**可见元素（不跨段统一，写了看不到的地面/灯架会把中景拉成全景）；彩灯改衣服颜色时加 `Lighting only tints the image` |
| 缺席角色 | 整段不在就不传图、不写 Subject，剩下的人从 `<Picture 1>` 重新编号；`run --cast <id>=<序号>` |
| 无映射的人 | 伴舞、观众写进场景句，并写明 `keep their own <原服装>`，否则会被换成参考角色 |
| 快切组 | scan 标 RAPID 的保留骨架里的 `a quick-cut passage of N very short shots ..., keeping every quick cut of the source`，只补一个共同状态和背景；不拆镜头、不为它切段（3.3s 内 12 刀实测逐刀复现） |
| 人物句 | 只点名本段真实出现的人；前后左右 + 朝向 + 一个 ≤8 词的粗动作；不写关系和情绪 |
| 被挡/背对 | 必写 `Wherever any part of <Subject N> shows, ... it is <Subject N>'s <具体发型和从那个角度看得见的服装>`，否则会保留原演员 |
| 镜头 | 不自己测：`scan` 生成 `shots/<id>.txt`（时间已填）+ `shots/<id>.jpg`（每镜首/中/尾帧），只看这一张图填空；一个镜头就不写 `[Shot]` |
| 镜头行 | 景别；谁可见、在哪、朝哪、露哪部分；一个粗动作；背景 3–6 词。25–45 词，不重复外观卡，没有 then/after/quickly/twice |
| 缺席 | 只写在场的人，不写「某人不在」；被挡在身后的人算在场 |
| 续段 `X-2+` | Subject 和场景句不变；写本段开头的状态，不重演前情；`[Shot]` 行不带 `At` 时间 |
| 标签 | 人物图 `<Picture 1..N>`，背景图 `<Picture N+1>`；不引用没传的编号 |
| 音轨 | `Source audio: fully_copy`；不虚构 `<Audio N>` |
| 字幕/水印 | 默认去除，只写裁角实测的位置，不写内容 |
| 口型 | 只复制对应源人物原有口型，不按背景歌声加假唱 |

## lint 会拦的错（ERROR 不提交）

- 外观卡太短、少于两种颜色、缺 `instead of`、未引用 `<Picture N>`
- 提到设定图 layout / multiple views；`costume ... every frame`（会把被挡的人硬推进画面、出分身）
- 有人背对/被挡却没有 `Wherever any part of ...` 句
- `[Shot]` 行数、时间和 scan 实测不符（±1 帧）；单镜头却写了 `[Shot]`；镜头行写了过程词或超 70 词
- 残留 `{...}`、`<...>`、`#` 注释行，`<Audio N>`，越界 `<Picture N>`，六段缺漏或顺序不对
- Subject 数 ≠ 本段传的人物图数（按 `cast.json`）；定义了却没在 detailed_description 里出现的 Subject（该角色整段不在就从 cast 去掉）
