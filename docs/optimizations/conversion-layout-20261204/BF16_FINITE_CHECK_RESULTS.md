# 第一轮转换优化：BF16 位模式有限值检查

第一轮已完成实现、单卡验证和真实 768P TP8 block A/B。仅替换 BF16 输出有限值检查，保留检查位置、标签、报错和同步。8 卡单层重放中位耗时从 **3649.262 ms 降至 3478.191 ms，延迟降低 4.688%**。12 对交错 A/B 全部为正收益。

本次没有修改 Linear GEMM、BF16 舍入、Attention、MLP 布局、Norm 或 TP 求和精度。没有运行新的完整 8 步生成，因此单层结果不能直接作为完整生成收益。

## 实现和开关

- 接入点：`compat/prob_checks.py` 的 `DeferredChecks.require_finite()`。
- 开关：`H3_PROB_BF16_FINITE_BITS=1`；默认关闭，旧实现仍可随时使用。实验使用 context override 在同一进程内切换，避免改动其他运行配置。
- 完整实验 runner 增加 `--bf16-finite-bits`，将开关写入参数和生效环境，并保存新实现的源码快照；本轮没有执行完整生成。
- 新内核：`compat/bf16_finite/build_check.py`，仅用 BF16 原始 16 位表示判定指数是否全为 1，不生成完整 FP32 临时张量，不修改输入。
- C++ 提交：`compat/bf16_finite/queued_check.cpp`，通过 torch-npu 任务队列使用当前 stream，保留输入/输出 Tensor 引用并记录 allocator stream。
- 每个 core 输出 16 个 INT16 packed flag，随后在设备上合并为原接口所需的 bool 标志，继续由原来的 `finish()` 批量读取和报错。
- 仅适用于 original910 SoC103、推理态、连续 BF16、32 字节对齐且元素数为 16 的倍数；其他布局、尾数、设备和梯度场景沿用旧路径。`fp16_range=True` 的范围检查沿用旧实现。
- 首次使用新元素数量需要编译，编译结果按源码 hash 缓存并加进程锁；本次性能数据均在编译、预热完成后测量。

## 位判断在原始 910 上如何实现

BF16 非有限的判据为 `(bits & 0x7f80) == 0x7f80`。该型号不支持所需的 INT16 向量比较，因此内核把指数拆成两部分：

```text
low  = bits & 0x3f80
high = bits & 0x4000
finite = (low != 0x3f80) OR (high != 0x4000)
```

两段位模式可分别视为非负且有限的 FP16 编码，以 `< 1.875` 和 `< 2.0` 完成等价判断，再合并 packed 比较结果。这里仅重新解释掩码后的指数位，不把模型数值转换成 FP16，也不引入数值缩放或舍入。全部 65536 个 BF16 位模式已覆盖验证。

保留原来的检查语义很重要：FP32 恢复结果有限，不代表其 BF16 舍入结果有限；新实现仍检查转换后的实际 BF16 输出，能发现舍入溢出的 Inf。

## 单卡验证

验证脚本为 `experiments/bf16-finite-20261203/validate.py`。以下均通过：

- 65280 个有限位模式合并检查通过；256 个非有限位模式逐一注入并拒绝，与旧实现报错文本一致。
- NaN、正负 Inf 在首部、中部、末尾及跨 tile 位置注入；覆盖多个 core、4096 行内核 tile 边界和实际投影 chunk 尺寸。
- 正负零、subnormal、正负最大有限 BF16，以及有限 FP32 舍入为 BF16 Inf。
- 空张量、非 16 倍数元素数、非连续和未对齐视图、CPU 张量均正确回退。
- 非默认 stream 上连续提交检查、覆盖输入、释放输入并扰动 allocator，32 轮结果均保持正确顺序与生命周期。

充分预热后，12 对交错测量；每次均包含 `finish()` 和前后必要同步。下表是无 profiler 的检查调用墙钟时间：

| 输入 shape | 旧路径中位数 | 新路径中位数 | 旧路径峰值临时分配 | 新路径峰值临时分配 |
| --- | ---: | ---: | ---: | ---: |
| 512 × 2688 | 0.671 ms | 0.509 ms | 12,388,352 B | 3,072 B |
| 512 × 3584 | 0.787 ms | 0.524 ms | 16,517,120 B | 3,072 B |
| 512 × 5376 | 0.881 ms | 0.521 ms | 24,774,656 B | 3,072 B |
| 384 × 5376 | 0.801 ms | 0.523 ms | 18,777,088 B | 3,072 B |

单卡独立 trace 确认新路径没有 Cast。仍有小规模 flag Equal/ReduceAll 和原 `finish()`；同步事件数量与旧路径相同。

此前普通 PyTorch 位运算版本在 512 行测试中略慢，本轮使用独立 AI Core 内核合并位判断与分段归约，避免把旧候选未经 A/B 直接接入。

## 真实 768P TP8 block A/B

输入来自实际模型 `blocks.1`，各 rank 输入 `[37760,5376]` BF16。沿用之前成功完整测试的本地 native Attention 配置，包括 512 行 Linear chunk、FP32 输入复用、FP32 condition gather 和 Attention direct store。

每个 rank 使用同一组真实输入、权重、mask 和执行上下文；AdaLN 每次重算，避免同一 timestep 重放命中 exact cache。旧/新路径各预热 2 次，随后运行 **12 对、顺序交替的 A/B**，计时不启用 profiler。每次开始前用 TP CPU group 对齐，barrier 不计入计时；显式完成 NPU 同步后结束计时。

主指标采用每轮 8 个 rank 中最长的 block 延迟，再对 12 个样本取中位数：

| 指标 | 旧路径 | 新路径 |
| --- | ---: | ---: |
| 中位数 | 3649.262 ms | 3478.191 ms |
| P25–P75 | 3636.619–3664.715 ms | 3463.555–3483.034 ms |
| 最小–最大 | 3628.291–3673.350 ms | 3446.407–3490.609 ms |
| 样本数 | 12 | 12 |

两个中位数相差 **171.070 ms**。逐对相减的节省中位数为 **178.645 ms**，范围 144.927–209.493 ms；12 对全部改善。两个统计量定义不同，不应混用。

各 rank 自身中位数如下：

| Rank | 旧路径 | 新路径 | 延迟降低 |
| --- | ---: | ---: | ---: |
| 0 | 3621.582 ms | 3451.718 ms | 4.690% |
| 1 | 3639.562 ms | 3467.438 ms | 4.729% |
| 2 | 3649.262 ms | 3478.191 ms | 4.688% |
| 3 | 3620.149 ms | 3448.161 ms | 4.751% |
| 4 | 3623.473 ms | 3451.714 ms | 4.740% |
| 5 | 3637.486 ms | 3463.682 ms | 4.778% |
| 6 | 3623.462 ms | 3452.295 ms | 4.724% |
| 7 | 3621.120 ms | 3447.512 ms | 4.794% |

单次检查的临时分配显著降低，但本次整个 block 的 allocator 峰值仍为 **29,847,685,120 B**，两条路径相同。峰值由其他阶段决定，不能把检查临时缓冲减少说成整个模型显存同等下降。

## 正确性与检查语义

在单独的正确性重放中，8 个 rank 的 QKV、Attention 输出投影、MLP up/gate、MLP down 以及最终 block 输出均逐位一致：`max_abs=0`、`relative_rms=0`。

每个 rank 的 **1188 次 require_finite 和 4 次 finish** 均保留；仅 296 次 BF16 输出检查切换实现。四个投影的检查标签、顺序和布尔结果完全一致。rank0 主动注入 Inf 时仍在 `finish()` 抛出对应标签的 `FloatingPointError`。8 卡真实 row-parallel 归约以及额外检查标志集体验证均通过。

## Trace 验收

另跑旧、新各一次 rank0 trace，其他 rank 执行相同次数，计时样本与 profiler 分开。结果如下：

| 任务或事件 | 旧路径 | 新路径 |
| --- | ---: | ---: |
| BF16 → FP32 Cast | 897 | 601 |
| FP32 → BF16 Cast | 641 | 641 |
| 新 BF16 位模式检查 kernel | 0 | 296 |
| ReduceAllD | 1193 | 1193 |
| MatMul | 297 | 297 |
| 设备任务总数 | 9468 | 9172 |
| `aclrtSynchronizeDeviceWithTimeout` | 2 | 2 |
| `aclrtSynchronizeStreamWithTimeout` | 93 | 93 |
| `aten::item` / `_local_scalar_dense`，各自 | 907 | 907 |

这确认预期的 **296 次检查展开全部消失**，检查归约和同步数量保留。新检查 kernel 的设备执行时间累计约 6.304 ms，另有 flag 合并开销；不能只用 6.304 ms 代表完整检查路径。

该轮 trace 的所有 BF16 两向 Cast 累计时间为 1507.594 → 1343.094 ms。它与上次 1630.347 ms 来自不同 profiler 样本，其他 Cast 时间也有波动；判断本轮效果主要依据同进程交错 A/B 的无 profiler 延迟和转换次数。

## 产物和复现

- 实现：`compat/prob_bf16_checks.py`、`compat/bf16_finite/`、`compat/prob_checks.py`。
- 单卡数据：`logs/bf16-finite-20261203/single-card/`。
- 8 卡原始数据、汇总、配置、源码快照和 trace：`logs/bf16-finite-20261203/tp8/`。
- 汇总：`logs/bf16-finite-20261203/tp8/summary.json`。
- 源码快照及 SHA256：同目录 `source-snapshot/`、`source-sha256.json`。
- 8 卡结束后已释放，记录为 `npu-final-verified.txt`。服务在测量完成后主动终止，取消请求时的连接关闭日志不代表计算失败。

复现命令，在项目目录执行，并为每次实验选择新的输出目录：

```bash
source ./env.sh
python experiments/bf16-finite-20261203/validate.py --output-dir logs/bf16-finite-recheck/single-card
python experiments/bf16-finite-20261203/run.py --output-dir logs/bf16-finite-recheck/tp8
```

`validate.py` 保存 raw trace 后需通过 `torch_npu.profiler.profiler.analyse()` 离线导出；`run.py` 在停服后自动导出。导出完成后，用 `analyze.py --single-card-dir ... --block-dir ...` 汇总并执行验收断言。

判定：**保留为独立可切换候选，第一轮单层收益成立。** 下一轮按指导处理 MLP gate/up 的 BF16 布局复制，继续与这一轮分开归因。未推送 GitHub。
