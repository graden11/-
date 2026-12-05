**当前结果**

Norm 输入展开的单卡、全位模式、异步生命周期和真实 TP8 A/B 已完成。以 finite 位检查和全部三段 modulation fusion 已开启为基线，单层 **3070.781→2990.859 ms，延迟降低 2.603%**，12 对交错样本全部改善。八卡五项中间和最终结果逐位一致。正式开关接入验证也通过。

后续累积优化的完整 768P TP8 8 步也已通过：diffuse 1384.317 s，整单不含启动 1581.795 s，媒体完整解码与音频有限值检查通过。每 rank 400 次 native Attention 和 59200 次 Norm 输入展开，全部 8 卡覆盖。详见 `CUMULATIVE_FULL8_RESULTS_20261204.md`。完整历史对照含缓存差异，不能把整单 31.887% 观测降幅当作输入展开的独立收益。

**优化范围**

本轮只替换已有局部融合 Norm 的 BF16→FP32 输入展开。使用 AI Core `vnchwconv` 将 BF16 半字放到 FP32 高 16 位，低 16 位补零，不经过 FP16 数值路径，不执行浮点近似。保留原来的 FP32 square、mean、epsilon、rsqrt 和已有仿射融合，以及 Attention residual 的 BF16 舍入位置。

新实现位于 `compat/bf16_expand/`。仅支持原始 910 / SoC103、关闭梯度的推理、连续且 32 字节对齐的 BF16 输入、元素数为 256 的倍数；不满足条件时使用原 `.float()`。当前只在 `norm_affine` 的输入位置调用，没有全局替换转换操作。

完整 runner 增加 `--norm-input-core`，要求同时选择 `--modulation-fusion norm1` 或 `all`。环境开关 `H3_PROB_NORM_INPUT_CORE=1`，默认关闭。

**精度与生命周期**

- 全部 65536 种 BF16 位模式与当前 NPU `.float()` 转换首测逐位一致，包含所有 NaN/Inf 位模式；有限值同时与 CPU 上构造的精确高位展开比较一致。
- 8×256、16×5376、384×5376、512×5376 输入验证通过；覆盖实际尾块和带偏移的输出视图，输出两侧保护区保持。
- CPU、非连续、元素数/地址不对齐、空输入、FP32 输入、启用梯度均回退。
- 非默认 stream 上提交后立即释放输入，再在另一 stream 分配和覆盖缓冲，16 轮全位模式比较通过。
- 真实 37760×5376 Norm 与 combined 输入：新旧独立运行输出逐位一致；同一份原 rsqrt 系数的隔离比较也通过。

这里不改变原 mean 自身可能出现的浮点归约波动，也不承诺任意输入在独立运行之间都逐位一致。新增输入展开本身没有浮点运算，要求有限值位模式精确对齐。

C++ 使用 torch-npu 当前 stream 和任务队列；提交闭包捕获 source/output Tensor，allocator `recordStream` 保证跨 stream 生命周期。不新增设备或主机同步。内核按元素数和源码 hash 缓存，以进程锁保护首次构建，注册缓存区分 PID 和设备。

**单卡 A/B**

转换微基准各 12 对，每个样本连续调用 20 次后同步并取平均；完整局部链路各 8 对，包含调用完成同步。均完成预热，旧新顺序交替，未使用 profiler。

| 范围 | 原输入转换 | AI Core 输入展开 |
| --- | ---: | ---: |
| 单次 384×5376 转换 | 0.393 ms | 0.110 ms |
| 单次 512×5376 转换 | 0.471 ms | 0.120 ms |
| 真实完整 Norm | 91.810 ms | 58.600 ms |
| 真实完整 combined | 132.885 ms | 99.626 ms |

完整 combined 数据保存于 `single-card/summary.json`。局部数据不能直接当作 block 或完整生成收益。

**TP8 对照设计**

基线同时启用之前的 native Attention、direct store、FP32 输入复用和 condition gather、BF16 finite 位检查、三段 modulation fusion。候选只额外切换 Norm 输入展开。

真实 768P 请求在 `blocks.1` 上重放，输入各 rank `[37760,5376]`，保留 TP 通信；AdaLN 每次重算。各预热 3 次，单独验证五项中间与最终输出，然后 12 对顺序交替 A/B。主指标是每轮八个 rank 最长延迟的中位数，barrier 不计入延迟，结束显式同步。

旧新另各跑一次 rank0 trace，离线解析。目标是旧 BF16→FP32 Cast 减少 148 次，新增展开 kernel 148 次，square/mean/rsqrt、GEMM、finite 检查、TP 通信次数和同步事件保持。

**TP8 正式结果**

| 指标 | 基线 | 新输入展开 |
| --- | ---: | ---: |
| 单层中位数 | 3070.781 ms | 2990.859 ms |
| P25～P75 | 3065.858～3081.421 ms | 2979.102～2994.143 ms |
| 最小～最大 | 3050.768～3090.465 ms | 2960.249～3011.521 ms |
| 样本数 | 12 | 12 |

两中位数差 79.922 ms，逐对节省为 62.344～106.322 ms，12/12 对为正。它是相对于上一轮全部外围融合已开启后的增量，不与之前百分比直接相加。

独立正确性重放中，8 个 rank 的 Norm1、Attention residual、MLP 输入、最终 gate 及 block 输出逐位相同。整层 allocator 峰值均为 29,847,685,120 B，没有整层峰值下降证据。

| Trace 任务或事件 | 基线 | 新输入展开 |
| --- | ---: | ---: |
| BF16→FP32 Cast | 291 | 143 |
| FP32→BF16 Cast | 339 | 339 |
| 新展开 kernel | 0 | 148 |
| Square / ReduceMeanD / Rsqrt，各自 | 148 | 148 |
| MatMul | 297 | 297 |
| BF16 finite 位检查 | 296 | 296 |
| TP all-reduce | 2 | 2 |
| 设备任务总数 | 7242 | 7242 |
| `aten::item` / `_local_scalar_dense`，各自 | 763 | 763 |
| `aclrtSynchronizeStreamWithTimeout` | 97 | 97 |
| `aclrtSynchronizeDeviceWithTimeout` | 2 | 2 |

148 次默认 Cast 被等数量的 AI Core 展开替换，设备任务数与同步数不变。146 次 512 行、2 次 384 行展开设备时间累计约 10.733 ms；BF16→FP32 Cast 累计时间 361.839→286.054 ms。其他 Cast 亦有采样波动，不能把这个累计时间差当作独立收益，实际采用上述无 profiler A/B 延迟。

从最初细分至当前，BF16 双向 Cast 次数为 1538→1242→630→482；最后一步只替换了 Norm 输入，没有改变其数学运算。新 AI Core 展开仍承担必要的精确转换，不能把 Cast 数减少解读成完全不再转换数据。

**剩余 Cast 离线追踪**

通过 `async_npu` 将最新候选 trace 中全部 482 次 BF16 Cast 精确关联回原始主线程，再按 CPU 算子祖先分类。没有额外 NPU 执行。设备累计时间为 803.451 ms，分组如下：

| 来源 | 次数 | 设备累计时间 |
| --- | ---: | ---: |
| 显式 dtype 转换 | 382 | 357.797 ms |
| 算子内部转换 | 64 | 194.960 ms |
| 连续化/布局物化 | 34 | 166.976 ms |
| 跨 dtype copy | 2 | 83.719 ms |

其中调用祖先为 `npu_rotary_mul` 的 Cast 累计 138.055 ms、`npu_rms_norm` 为 56.522 ms、`contiguous` 为 51.604 ms，SiLU 与乘法内部为 19.988 和 26.343 ms。祖先分类与上表是两个维度，不能相加。该 trace 没有逐业务阶段的 Python scope，不能仅凭祖先把所有显式转换精确分配给某个投影。

结果支持后续继续处理 Linear 输出 FP32→BF16，以及 MLP gate/up、Q/K Norm + RoPE 的布局与内部转换。原始逐条记录和分组保存在 `tp8/remaining-cast-audit/`。

**数据与复现**

- 全位模式首测：`logs/norm-input-core-20261204/first-probe.log`。
- 单卡：`logs/norm-input-core-20261204/single-card/`。
- TP8：`logs/norm-input-core-20261204/tp8/`。
- 正式环境开关和真实模块接入：`logs/norm-input-core-20261204/integration-validation.json`。
- 输入展开实现：`compat/bf16_expand/`。
- 单卡与 TP8 工具：`experiments/norm-input-core-20261204/`。

```bash
source ./env.sh
python experiments/norm-input-core-20261204/validate.py \
  --output-dir logs/norm-input-recheck/single-card
python experiments/norm-input-core-20261204/run.py \
  --output-dir logs/norm-input-recheck/tp8
python experiments/norm-input-core-20261204/analyze.py logs/norm-input-recheck/tp8
```

每次使用新的输出目录。没有推送 GitHub。
