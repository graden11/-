# v0.4：转换与布局优化

本版本在 v0.3 native Attention 之上接入已通过 TP8 精度验收的 BF16/FP32 转换与布局路径，以及最终输出 Norm 的行分块。Attention 的 QK、在线 Softmax、PV 内核保持 v0.3 不变。

所有新增路径默认关闭：`H3_PROB_LINEAR_OUTPUT_CORE=1`（Linear 输出精确 FP32→BF16）、`H3_PROB_MLP_LAYOUT_CORE=1`（MLP gate/up 布局复制）、`H3_PROB_QK_LAYOUT_CORE=1`（Q/K Norm 与 RoPE 布局复制）、`H3_PROB_NORM_INPUT_CORE=1`（Norm 输入精确位展开）、`H3_PROB_FINAL_NORM_CHUNK_ROWS=8192`（最终 Norm 行分块）。`H3_PROB_BF16_FINITE_BITS=1` 和三段外围融合继续沿用此前路径。

不满足 SoC103、dtype、布局或推理条件时回退原实现；必要的 BF16/FP32 舍入、有限值检查、FP32 归约和 TP 通信边界保留。

真实 1344×768、124 帧、TP8、8 步累积验收：去噪 1213.542 s、完整服务端请求 1399.720 s，视频/音频解码通过，八卡请求窗口无 OOM/回收重试。该结果是历史单次对照，不能作为每个开关的独立因果收益。转换/布局 TP8 单层全部开启相对全部关闭 3016.657→2765.670 ms（8.320%）；Norm 输入展开增量 3070.781→2990.859 ms（2.603%）；新增路径中间和最终输出逐位一致。

编译缓存、模型权重、媒体及原始 trace 不随源码提交。详见本目录其他报告。
