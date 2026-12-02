# BF16直接写回及GIL修复：完整768P八步验证

用户质疑后的收益归因复核：本优化针对Attention，主要对照应为rank0步骤3～8的300层Attention同步均值2.350724→2.197539秒（历史对照低6.52%）。八步diffuse低2.60%，VAE解码大幅变化的根因尚未定位，不能归为Attention收益，整单低16.25%也不构成该优化独立收益证明。详见ATTENTION_ATTRIBUTION_AUDIT.md及原始逐层复算结果。以下整单和VAE数值仅作运行记录。

本轮任务已完成模型执行及媒体全解码，非应用原生完整会话历史。第一条首步trace见TRACE02_FIRST_STEP_RESULTS.md、TRACE02_PROFILE_REVIEW.md；本报告对应第二条独立重启服务的完整八步请求。

## 请求和结果

- job：video_gen_89d72461663d4706a88466bf040584b3；API状态completed、error=null。
- 原FL2VA BF16/FP32模型，局部FP16 Attention与投影、原数值检查；TP8/textTP8/USP1/ring1，eager、TORCH_SDPA，原闲置encoder CPU及VAE前阶段释放。
- 1344×768、124帧、24fps、5秒请求、8步、seed1101、flow_shift12/audio_flow_shift3。完整phase不启用单层profile或首步停止，保持原超时。
- 八rank各400层、8步全部完成，共3200个Attention调用、944000次自定义输出写回，每次295块；全部写回记录finite_checks=true。
- 32000条同步分层计时、64份完成步记录齐全。四类投影诊断各400条、检查全部开启；9份局部CPU FP32参考均通过。这些是局部采样和有限值检查，不证明完整视频数值等价。
- 服务初始化391.068秒；服务推理2776.220秒（46分16秒），客户端含轮询/下载/验证2791.445秒。
- 输出MP4为5671482字节，H264视频完整解码124帧、尺寸1344×768；AAC音频165600样本/通道，全部有限。视频流时长5.166667秒、音频流5.175秒。
- 输出SHA256：46145b80c7d540020ddad97a2e646b9ab9b23a054c9fc1f3bd6c5d88133d3b5b。

## 耗时

rank0的on_step完成点增量（含原检查和同步计时）：

| 步 | 秒 |
|---|---:|
| 1 | 411.467 |
| 2 | 302.886 |
| 3 | 295.757 |
| 4 | 295.231 |
| 5 | 295.752 |
| 6 | 295.619 |
| 7 | 295.515 |
| 8 | 295.549 |

rank0去噪循环累计2487.774秒，pipeline diffuse范围2489.444秒，作用域不同。步骤3～8的rank0层总同步耗时均值5.793595秒，Attention同步耗时均值2.197539秒；嵌套范围重叠，不累加rank或嵌套计时作为请求延迟。

| pipeline阶段 | 本次秒 | 历史完整请求秒 |
|---|---:|---:|
| 文本编码 | 21.358 | 23.196 |
| diffuse | 2489.444 | 2555.884 |
| 视频VAE | 178.710 | 383.976 |
| 音频VAE | 42.927 | 334.331 |
| decode含阶段释放 | 259.934 | 723.316 |
| 服务总推理 | 2776.220 | 3315.021 |

历史参照来自experiments/h3-full-eightstep-evidence-20261130/result.json。总耗时少538.802秒（16.25%），diffuse少66.440秒（2.60%）；decode少463.383秒。原优化仅作用于DiT Attention输出整理，大部分整单差额发生在VAE相关阶段，不能全部归因于直接写回。不同运行的首次编译、缓存和阶段准备情况未作同条件控制，没有证明独立优化的整模型加速比。

## 内存和清理

107次npu-smi采样中的HBM观测最大值：rank0为32142 MB，其余rank为31950～31952 MB（沿用工具单位）。这是30秒间隔的观测上界样本，不保证捕获瞬时峰值。API rank0框架峰值27890 MiB，不能与全卡设备用量混为一谈。

八rank的DiT和文本权重均在VAE前移至CPU；释放前框架allocated约22.996 GiB，释放后9.285 GiB。释放操作包含同步、传输、empty_cache及记录，rank0为38.167秒、rank3为17.182秒、其余4.550～7.038秒。本次rank0明显高于历史4.890秒，现场已保留并告知用户；原因未进一步定位，没有修改卸载、同步、并行或超时。该差异不改变已完成请求的事实，也不作为新优化收益。

服务端、客户端及监督进程均退出0，无残留服务进程组成员，结束后八卡AICore/HBM均0且无NPU任务。主动服务清理后有CANN TBE队列EOF/ConnectionRefused等退出日志，原文保留；不把它们描述为计算期间HCCL/数值故障。完成前未发现OOM、FloatingPointError或socket timeout。

## 归档

- run-full-02/：请求、输出视频、配置和源快照、server/client日志、每步和分层计时、写回记录、检查和参考、阶段释放、placement、107次外部内存采样、最终服务清理证据。
- full02-copy-verification.json：170个请求文件逐SHA256与容器核验通过。
- full02-runtime-logs.tar.gz及full02-runtime-logs-manifest.json：本请求相关11个进程的44份CANN/device/vLLM-Ascend日志；压缩包及每个成员SHA256均通过。
- full02-result.json：首轮已通过的结构化汇总；full02-per-step.csv、full02-layer-timings.csv为64份步记录和32000条分层计时。
- full02-observations.jsonl：本轮只读进度观察。

## 报告脚本待确认修正

首轮结构化汇总验证通过后，代理新增的Attention诊断数量断言错误地要求8条，实际为24条：每个rank的两种文本形状（8头/7头、35行）各一条，加真实DiT形状（7头、37760行）一条，全部finite_checks_enabled=true。错误来自本代理汇总校验，不是torch_npu/CANN或模型错误；full02-summary-assertion-evidence.json保存完整证据。

拟只修正汇总脚本为保留并验证24条全部记录、每rank严格检查3种形状、另核对8条DiT形状。full02-summary-fix.proposed.patch已准备，等待用户确认；未自动应用。无需重跑模型，原始数据和媒体不受影响。首轮full02-result.json未被失败的新增校验覆盖。

原始两条模型请求现均执行完毕；剩余只涉及该汇总脚本修正及报告更新。未发布GitHub、未覆盖正式主线或模型。单请求通过不等于已验证权重释放后的下一请求重载、持续服务或完整视频数值等价。
