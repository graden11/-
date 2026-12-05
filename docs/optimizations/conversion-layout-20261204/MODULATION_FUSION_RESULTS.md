# Norm、门控和残差局部融合

本轮三段局部融合完成。真实 768P TP8 单层重放从 **3465.819 ms 降到 3093.085 ms，延迟降低 10.755%**，6 对交错 A/B 全部改善。8 卡真实中间和最终输出逐位一致。实现默认关闭，保留旧路径。没有推送 GitHub。

三段分别是 MLP 最后的 gate/residual、Norm1 仿射调制、Attention gate/residual 加 Norm2 仿射调制。独立实验位于 `experiments/modulation-fusion-20261204/`，接入适配位于 `compat/`，不修改框架源代码。

## 实现边界

### Gate/residual

原路径对每个 512 行 chunk 做 BF16→FP32、条件 gather、FP32 乘法、FP32 加法及 FP32→BF16。

新内核每个 core 处理若干行，以 256 元素为 tile，在片上把 BF16 原始位扩展为 FP32，依次执行乘法、加法，按最近偶数规则恢复 BF16。没有 FP16 数值中间路径，没有把乘法和加法改成 FMA。支持真实 AdaLN condition 的跨行 stride 32256。

原始 910 没有所需的 BF16 向量转换指令，使用 `vnchwconv` 重排 16 位半字实现扩展和收回。BF16 RNE 使用 FP32 位模式加 `32767 + 保留位最低位`，然后提取高 16 位；非有限结果单独保留其分类。

### Norm1

保持原来的 512 行分块、`source.float()`、`square().mean()`、加 epsilon 和 `torch.rsqrt()`。只把后面的 FP32 `x * inverse * weight * (1 + scale[index]) + shift[index]`、条件读取和 BF16 输出舍入融合进 AI Core。

因此这一版是 Norm 的逐元素阶段融合，输入展开和归约仍存在。没有宣称整个 RMSNorm 已融合。

### Attention residual + Norm2

先调用新的 gate/residual，再调用上述 Norm 仿射融合。原有 residual 的 BF16 舍入位置保留，residual_out 仍然写出，Norm2 读取这份 BF16 结果。它是两个阶段组合，不是一个覆盖整个 Attention 的融合内核。

Attention、投影 GEMM、MLP 激活、TP 通信及解码不在本次融合范围内；之前的 BF16 direct store 和 finite 位检查可以叠加保留。

## 精度诊断与验收口径

最初尝试把归约和 `vrsqrt` 一起放进 TIK：由于计算顺序和倒平方根近似不同，约 13%～17% BF16 元素出现差异。这个完整 Norm 原型被拒绝，没有接入。

之后保留原始归约，仅融合仿射阶段。真实完整尺寸输入验证独立运行逐位一致；随机小样本在少数 BF16 舍入边界仍有差异。逐步排查发现：不调用任何融合内核，原路径的 `mean` 自身重复运行也会变化，而 `square` 的输出稳定。

证据：`logs/modulation-fusion-20261204/reference-repeat.json`。固定同一份输入，连续 12 次运行原有归约，有限行的 mean 最大相邻差异为 2.384185791015625e-7；rsqrt 最大相邻差异为 1.1920928955078125e-7。原路径的最终 BF16 结果自己与自己重复比较，也会在某些随机样本出现差异。

验证脚本保留两种结果：

1. 独立执行旧、新路径，记录所有有限值位差异及 NaN/Inf 分类。
2. 从旧路径捕获实际 rsqrt 系数，让新路径使用同一份系数，严格比较新增仿射阶段；gate/residual 的 BF16 中间结果也必须一致。

这不会修改计时或正式推理时的归约。它用于隔离原路径已有的浮点归约波动，不代表任意输入的两次独立运行都能保证逐位一致。没有把实际有限值差异归为 NaN 比较问题。

单卡验证覆盖真实 `[37760,5376]` 输入、随机、零、极值、NaN/Inf、带 stride 条件和非默认 stream。同系数验证中，有限值逐位相同，有限/NaN/Inf 分类一致。gate 另外验证多种尺寸、抵消、溢出及越界索引。

## 单卡结果

充分预热后，无 profiler、旧新顺序交替测量。包含返回结果和完成同步的调用耗时。

| 局部路径 | 旧路径中位数 | 新路径中位数 | 峰值额外分配旧→新 |
| --- | ---: | ---: | ---: |
| Gate/residual，10 对 | 156.372 ms | 41.260 ms | 461113856→405999616 B |
| Norm 仿射，6 对 | 122.095 ms | 92.110 ms | 462052352→439992832 B |
| Attention residual + Norm2，6 对 | 271.626 ms | 133.828 ms | 885480960→846840320 B |

Gate 数据来自 `single-card/`，Norm/combined 数据来自 `chain-single-final/`。局部临时内存下降不能当作整个模型显存峰值同等下降。

## TP8 测量方法

从真实 768P 请求的 `blocks.1` 捕获实际执行上下文，在同一进程重放。每 rank 输入 `[37760,5376]` BF16，保留真实 TP 通信。四种变体：

| 变体 | 配置 |
| --- | --- |
| 0 | 已有优化 + BF16 finite 位检查 |
| 1 | 变体 0 + 最终 MLP gate/residual |
| 2 | 变体 1 + Norm1 仿射融合 |
| 3 | 变体 2 + Attention residual 与 Norm2 仿射融合 |

每个变体各预热 2 次，AdaLN 每次重算，避免同 timestep exact cache 改变测量工作量。随后 gate、Norm1、combined、总链路各做 6 对交错 A/B。开始前通过 TP CPU group barrier 对齐，barrier 不计入延迟，结束时显式同步。

主指标为每轮八个 rank 的最长 block 延迟，再对六轮取中位数。性能样本不启用 profiler；最后另跑旧、新各一次 rank0 trace，其他 rank 同步参与相同计算。

此前 gate-only 探索结果曾得到约 3.92% block 改善，但早期测量期间另一个单卡验证短暂占用 NPU1，因此不作为最终干净测量依据。本轮四阶段测试期间不运行其他 NPU 实验。

## TP8 正式结果

| 对照阶段 | 旧配置中位数 | 新配置中位数 | 中位数差 | 延迟降低 | 改善对数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 最终 Gate，0→1 | 3461.654 ms | 3320.999 ms | 140.656 ms | 4.063% | 6/6 |
| 增量 Norm1，1→2 | 3311.015 ms | 3270.334 ms | 40.681 ms | 1.229% | 6/6 |
| 增量 Attention residual + Norm2，2→3 | 3281.395 ms | 3083.229 ms | 198.165 ms | 6.039% | 6/6 |
| 总链路，0→3 | 3465.819 ms | 3093.085 ms | 372.734 ms | 10.755% | 6/6 |

每一行来自独立的一组交错对照，百分比不能相加。总链路逐对节省为 367.779～384.030 ms；旧路径 P25～P75 为 3460.908～3469.042 ms，新路径为 3088.338～3094.859 ms。这里是延迟降低，吞吐倍率约为 1.1205 倍。

所有 rank 的 Norm1 输出、Attention residual、MLP 输入、最终 gate 输出和 block 输出均以 INT16 视图逐位比较一致。此处是旧、新独立运行的真实完整 block 比较，没有复用归一化系数；合成测试中的同系数隔离验证只用于解释原归约的已知波动。

整层 allocator 峰值四种变体均为 **29,847,685,120 B**。本轮没有证明模型整体显存峰值下降，不能据此删除解码前权重卸载。

## Trace 验收

| 设备任务或事件 | 变体 0 | 变体 3 |
| --- | ---: | ---: |
| BF16→FP32 Cast | 601 | 291 |
| FP32→BF16 Cast | 641 | 339 |
| FP32→FP16 Cast | 303 | 303 |
| FP16→FP32 Cast | 296 | 296 |
| Square / ReduceMeanD / Rsqrt，各自 | 148 | 148 |
| GatherV2 | 444 | 0 |
| MatMul | 297 | 297 |
| BF16 finite 位检查 | 296 | 296 |
| TP all-reduce | 2 | 2 |
| 新 Gate kernel | 0 | 2 |
| 新仿射 kernel | 0 | 148 |
| 设备任务总数 | 9172 | 7242 |
| `aclrtSynchronizeDeviceWithTimeout` | 2 | 2 |
| `aclrtSynchronizeStreamWithTimeout` | 93 | 97 |
| `aten::item` / `_local_scalar_dense`，各自 | 907 | 763 |

减少 310 次 BF16→FP32、302 次 FP32→BF16，共 612 次，以及 1930 个设备任务。已有 BF16 finite 检查、GEMM 和 TP all-reduce 次数保持，Norm 原归约明确保留。新内核的索引校验新增 4 次 stream 同步。`aten::item` 总数减少与旧转换路径内部的小标量处理消失有关，不能将其说成删除原投影数值检查。

该次 profiler 样本的 BF16 双向 Cast 设备累计时间为 1379.274→888.560 ms，新 Gate 两次累计约 81.740 ms，新仿射内核 148 次累计约 93.615 ms。设备时间累计不能直接替代完整 block 墙钟时间：存在提交开销、等待和通信波动，实际收益以无 profiler 的 6 对总链路 A/B 为准。

性能数据及 trace 已完成离线分析，`summary.json` 保存每阶段全部样本、配对节省、trace 分类和转换减少量。8 卡服务已主动停止；额外非默认 stream 测试在服务停止后单独执行，没有干扰正式计时。

## 接入与开关

`compat/prob_modulation_fusion.py` 在 FP32 condition gather 适配之后安装局部包装，内核仍保留在独立实验包中。只对原始 910、关闭梯度的推理调用、连续 BF16 激活、对齐且形状/stride 受支持的参数启用，其余沿用原路径。不会全局拦截 `.to()`。

`H3_PROB_MODULATION_FUSION` 默认为 `off`；`gate`、`norm1`、`all` 分别对应上述变体 1、2、3。启用融合时会自动安装已有 FP32 condition gather，作为回退路径。缓存区分进程、设备、shape 和 stride；算子仍检查所属设备。内核逐行保护索引范围，随后合并标志，越界会抛错，不读取越界 condition。

FP32 仿射阶段的 chunk 校验标志在每次 Norm 结束时统一读取，避免为 74 个 chunk 各添加一次主机同步。Gate 仍每次校验一次。原有投影数值检查不删除。

真实模型 Norm 权重的 `requires_grad` 属性可为 true，即使实际在关闭梯度的推理上下文中。首次 TP8 预热被过严的参数保护拒绝，未产生性能样本；修正为检查调用上下文是否允许梯度，并保留设备检查。另以 `nn.Parameter(requires_grad=True)` 补充接入验证通过。失败记录保留在 `chain-tp8/`，最终重跑目录为 `chain-tp8-final/`。

提交通过 torch-npu 任务队列使用当前 stream，C++ 捕获输入、输出和标志 Tensor 并调用 allocator `recordStream`。额外 16 轮非默认 stream 实验在提交后立即释放所有输入，再在另一 stream 分配、覆盖同尺寸缓冲，最后等待输出；输出逐位相同，索引标志全通过。首次使用新 shape/stride 会编译，缓存按内核源码 hash 命名并加进程锁。这里的性能数据均排除首次编译。

完整实验 runner 新增 `--modulation-fusion {off,gate,norm1,all}`，在参数、生效环境与源码快照中记录选择。可与 `--bf16-finite-bits`、`--attention-direct-store` 叠加。本次不运行新的完整生成。

## 产物与复现

- Gate 单卡：`logs/modulation-fusion-20261204/single-card/`。
- 完整局部链路单卡：`logs/modulation-fusion-20261204/chain-single-final/`。
- 原归约重复实验：`reference-repeat.json`、`debug-inverse.log`，位于同一日志根目录。
- TP8 四阶段 A/B：`logs/modulation-fusion-20261204/chain-tp8-final/`，包括每 rank 结果、实际配置、源码快照、hash 和 trace。
- 开关、真实参数梯度属性、布局回退、越界索引及 `sitecustomize` 真实模块接入验证：`logs/modulation-fusion-20261204/integration-final.json`。
- 异步生命周期压力验证：`logs/modulation-fusion-20261204/async-validation.json`。
- 最终所有测试结束后的八卡释放确认：`logs/modulation-fusion-20261204/npu-final-verified.txt`。
- 被拒绝完整 Norm 原型及诊断脚本保留在实验目录，不是正式候选。

```bash
source ./env.sh
python experiments/modulation-fusion-20261204/validate_chain.py \
  --capture-dir logs/modulation-fusion-20261204/tp8 \
  --output-dir logs/modulation-fusion-recheck/single-card
python experiments/modulation-fusion-20261204/run.py --chain \
  --output-dir logs/modulation-fusion-recheck/tp8
python experiments/modulation-fusion-20261204/analyze.py logs/modulation-fusion-recheck/tp8
H3_PROB_MODULATION_FUSION=all python experiments/modulation-fusion-20261204/validate_integration.py \
  --output logs/modulation-fusion-recheck/integration.json
python experiments/modulation-fusion-20261204/validate_async.py \
  --output logs/modulation-fusion-recheck/async.json
```

每次使用新的输出目录。TP8 runner 会主动在 block2/VAE 前停止，离线分析 trace。这里测试的是真实单层重放，不是新的完整 8 步生成，也不能把单层改善百分比直接作为端到端改善。
