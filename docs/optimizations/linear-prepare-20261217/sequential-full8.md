> v0.7 发布附录：以下保留实验发生时的状态和本地日志位置。当前发布状态、默认入口及证据范围以本目录 README 为准；原始日志／视频不随源码包上传。

# 本地新优化：首次、热态、清晨红狐狸连续三条八步验收

2026-12-16，Attention 输入准备接入后，使用同一个新启动的本地八卡服务，依次执行首次灯塔 A、完全相同的热态 A、清晨红狐狸 B。三条完整完成，所有媒体检查及逐卡生命周期审计通过，服务已关闭，8 张 NPU 无运行进程。

## 测试配置

- 8 × Ascend910ProB／SoC103，TP8、文本 TP8、USP1、ring1、VAE tile 并行 8，eager。
- 每条 1344 × 768、请求时长 5 秒、124 帧、24 fps、完整 8 步、seed1101，video/audio flow shift 12/3。
- 当前本地累计优化；显式开启 `H3_PROB_LINEAR_EPILOGUE=1` 和 `H3_PROB_ATTN_PREPARE_CORE=1`。MLP 激活转换候选不启用。
- 默认 `text` 驻留策略：文本编码后卸载文本模型，DiT/VAE 保持驻留，后续请求恢复文本模型。
- 不做目标推理预热，不增加过渡请求，不在请求间重启服务或清缓存。
- 正常重新执行文本编码和噪声生成，不替换有效文本条件，不进行双路精度计算、模型回放或额外逐步同步。
- 仅通过计数钩子验证真实 Linear 融合和 Attention 准备调用。计时使用既有 pipeline/API timers；逐步值从原有 tqdm 累计秒数差分取得。
- 服务启动 **294.100 秒**单列，不包含在请求计时中。

## 提示词与缓存口径

A（灯塔，49 token）：

> A lighthouse keeper climbs a winding stone staircase during a storm. Through narrow windows, waves crash against dark rocks while the rotating beacon sweeps across the sea. The camera follows from behind, capturing echoing footsteps, rattling glass, and strong wind.

B（清晨红狐狸，35 token）：

> A red fox walks through a misty forest at dawn. The camera slowly follows at ground level, with soft birdsong and the rustling of leaves under its paws.

第一、第二条 API 表单完全相同；第三条仅替换提示词。token 数通过 CPU 分词核对，未提前在 NPU 上推理。

使用 `logs/peripheral-stack-full8-20261216-r2/` 的 CANN、Ascend、Query64 Attention、Linear epilogue 磁盘缓存独立副本。两个提示词此前均执行过，因此第三条是**当前服务首次接收该提示词**，不代表历史从未运行的新长度或必须重新编译的请求。

四类磁盘缓存运行前后文件数量与全部 SHA256 均相同：CANN 7,946 文件、Ascend 641 文件、Query64 64 文件、Linear epilogue 10 文件。它们没有新增、删除或内容修改；这不等于没有任何进程内初始化，也不覆盖未纳入快照的其他缓存目录。

## 完整结果

单位：秒。完整 decode 包含视频、音频及其包装开销，不应与两个 VAE 子阶段重复相加。

| 请求 | 文本编码 | 去噪 | 视频 VAE | 音频 VAE | decode 合计 | 服务端总计 | 客户端总计 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 首次灯塔 A | 24.791 | 569.627 | 72.611 | 46.495 | 119.372 | **719.299** | 720.867 |
| 热态灯塔 A | 5.156 | 507.234 | 21.651 | 0.199 | 22.104 | **539.081** | 540.708 |
| 换提示词清晨红狐狸 B | 17.911 | 512.782 | 20.855 | 0.196 | 21.304 | **555.963** | 561.125 |

客户端总计以原始 `requests/result.json` 为准；包含提交、轮询、下载及媒体校验，服务端总计是 API 的 `inference_time_s`，二者口径不同。

三条服务端耗时分别为 **11分59.30秒、8分59.08秒、9分15.96秒**，本次全部低于 15 分钟目标。该结论针对已有磁盘缓存、此次请求和服务状态；服务启动不计入，不能承诺首次安装、清空缓存或陌生形状也有相同延迟。

第三条比热态灯塔多 16.883 秒，主要可见差异为文本编码多 12.755 秒、去噪多 5.548 秒，decode 少 0.799 秒，其余为各类包装/恢复开销。各项 timer 不应强行视作完全可加的硬件归因。

首次 A 与热态 A 相差 180.219 秒：去噪相差 62.393 秒，decode 相差 97.269 秒，文本相差 19.635 秒。首次运行状态的影响仍存在，不能将首次到热态的差值算成 Attention 准备的优化收益。

## 逐步分布

单位：秒，来自原始进度条累计时间差分，精度为整秒，不是纯 kernel 时间。

| 步 | 首次 A | 热态 A | 红狐狸 B |
|---|---:|---:|---:|
| 1 | 113 | 63 | 71 |
| 2 | 70 | 64 | 63 |
| 3 | 64 | 63 | 63 |
| 4 | 65 | 63 | 63 |
| 5 | 64 | 63 | 63 |
| 6 | 64 | 63 | 63 |
| 7 | 64 | 64 | 63 |
| 8 | 64 | 64 | 63 |
| 第2–8步均值 | 65.000 | 63.429 | 63.000 |

进度条内外准备、计时截断等因素使逐步之和不要求等于 diffuse timer。不能把进度条的滑动平均 `s/it` 当作该步实际耗时。本次没有单独剖析首步差异的编译/初始化组成。

## 生效、正确性与显存

- 同一组八个 worker 完成三条，PID 与 DiT 参数地址逐卡保持不变。
- 每条每卡 200 种投影前缀各调用 8 次，共 1,600 次投影、118,400 个实际融合 epilogue block。
- 每条每卡 Attention 准备 1,200 次；通过 runtime cast 计数确认全部实际使用接入转换路径。三条全卡共 **28,800 次准备**。
- 每条每卡主融合 Attention 调用 400 次；三条全卡共 **9,600 次主核调用**。
- 灯塔的有效 Key 37759，二进制 SHA256：`255b8d88d0100b6753334975ab716fa1c6735aac8dbd733d47155cd9e28a2e07`；红狐狸的有效 Key 37745，SHA256：`aa0d7b2ac7c58b27e35afc8b74413273008a89a3612da11f8e54c509b939f872`。二者沿用原有缓存主核。
- 各数值检查开关保持开启，未加载 MLP 候选、固定条件或 shadow 钩子。计数钩子不替换实际计算结果。
- 三条均可完整解码出 124 帧、1344 × 768 的 H.264 视频和 AAC 音频；每条音频样本数 165,600／声道，有限值检查通过。
- 每条每卡结束时 `dit=npu, text=cpu`，第二、第三条恢复文本模型并完成请求。全卡没有 OOM、allocator retry 或生命周期失败记录。
- 三条 API 返回的峰值内存值均为 24,798 MiB。它不是整卡 HBM 瞬时峰值；本次不依据该字段推断候选降低了峰值。
- 本次是自然连续请求验收，不做固定文本条件的精度 A/B。不能用不同视频文件哈希判断候选误差。逐位精度证据仍见先前同输入对照和正式接入验证。

## 复查与文件

结果目录：`logs/prepare-sequential-full8-20261216/`。

- `analysis.json`：完整审计通过，`complete: true`。
- `result.json`、`requests/result.json`：原始 API 和客户端计时。
- `matrix.json`、`token-counts.json`、`plan.json`、`environment.json`：请求与测量口径。
- `cache-before.json`、`cache-after.json`：磁盘缓存哈希快照。
- `source-snapshot/`：测量时源码；审计核验当前源文件与快照 SHA256 相同。
- `dispatch/`：24 份“请求 × 卡”实际调用证明。
- `service/stage-release/`：逐卡恢复、卸载、参数地址、OOM 计数及生命周期事件。
- `requests/request-0/output.mp4`：首次灯塔。
- `requests/request-1/output.mp4`：热态灯塔。
- `requests/request-2/output.mp4`：清晨红狐狸。
- `cleanup.json`、`npu-after.txt`：服务退出、8 卡释放；审计确认 18089 端口关闭。

实验脚本位于 `experiments/prepare-sequential-full8-20261216/`。未修改当前运行实现、默认配置、冻结发布目录或 GitHub。

```bash
python experiments/prepare-sequential-full8-20261216/audit.py
```

相关记录：[本地接入说明](prepare-integration.md)、[同输入叠加实验](peripheral-comparison.md)。本次没有同状态关闭优化的对照组，历史版本的耗时只能作背景参考，不能把全部差值都归因于本次准备优化。
