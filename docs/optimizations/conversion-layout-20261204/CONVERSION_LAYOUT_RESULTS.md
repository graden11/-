**范围与边界**

本轮处理 Linear 输出转换、MLP gate/up 布局、Q/K Norm 和 RoPE 外围布局。不修改 native Attention QK/softmax/PV 内核。用户要求：开始修改 Attention 内核前必须停止询问。尚未推送 GitHub。

所有新开关默认关闭：`H3_PROB_LINEAR_OUTPUT_CORE`、`H3_PROB_MLP_LAYOUT_CORE`、`H3_PROB_QK_LAYOUT_CORE`。完整 runner 对应 `--linear-output-core`、`--mlp-layout-core`、`--qk-layout-core`。

**实现**

- Linear：保持 FP16 GEMM、FP32 恢复缩放、偏置、原有范围和有限值检查不变，只替换 restored FP32→BF16 的 Cast。AI Core 用整数最近偶数舍入，保留 ±0、溢出和 ±Inf；NaN 规范化与当前原 Cast 对齐并保留符号。
- MLP：原 gate/up 分片是带 stride 的 BF16 视图。使用 AI Core DMA 按原始 16 位值直接读取目标区域，不先把整个 backing storage 展开 FP32；SiLU、乘法及其中间 BF16 舍入仍走原实现。
- Q/K：使用相同位复制整理 Q/K 视图，RoPE 的 96 维旋转部分与 32 维旁路通过带目标 stride 的复制拼回输出，减少隐式布局转换。RMSNorm、RoPE 数学及 cos/sin 准备沿用原实现。
- 队列与生命周期：C++ 通过 torch-npu 当前 stream 提交，闭包捕获 source/output Tensor 并记录 allocator stream。缓存区分 PID、设备、模式、shape、源/目标 stride 和源码 hash。无新增数值检查同步。
- 其他 dtype、设备、推理以外场景和不满足对齐/布局限制的输入走旧路径。

**单卡底层验证**

`io-final-bits/validation.json` 覆盖 65536 种 FP32 高位与 6 种低位组合（0、1、32767、32768、32769、65535），验证常规值、BF16 tie 两侧、极值、溢出、±Inf 和 NaN，输出与当前 NPU Cast 逐位一致。共 393216 种组合，不是穷举全部 FP32 位模式。

四种实际 Linear chunk 输出尺寸均通过；带 stride 的 MLP 切片、Q/K 切片、96/32 维区域直接位复制与输出保护区通过。16 轮非默认 stream 下 FP32 输入提交后提前释放、另一 stream allocator 扰动的转换测试通过。

验证 BF16 布局复制使用整数视图作原始位参考。本机原非连续 BF16 `.cpu()` / `.contiguous()` 可以规范化 NaN payload，不能将其当作所有 payload 的原始位参考。实际模型路径另用有限输入与原数学路径比较。

转换微基准每个样本连续运行 10 次后同步，8 对交错 A/B。布局复制每次调用结束同步，6 对交错 A/B。均已预热，不启用 profiler。

| 操作 | 原路径中位数 | AI Core 中位数 |
| --- | ---: | ---: |
| FP32→BF16，512×2688 | 0.530 ms | 0.273 ms |
| FP32→BF16，512×3584 | 0.518 ms | 0.354 ms |
| FP32→BF16，512×5376 | 0.923 ms | 0.526 ms |
| FP32→BF16，384×5376 | 0.722 ms | 0.418 ms |
| MLP 半幅复制，37760×1792，stride3584 | 27.036 ms | 0.573 ms |
| Q/K 复制，37760×896，stride2688 | 17.985 ms | 0.373 ms |
| RoPE 96维复制，264320×96，stride128 | 10.142 ms | 0.668 ms |

**实际路径单卡验证**

四类投影使用 1024 行输入、真实权重宽度和偏置，所有检查开启、finite 位检查启用。MLP 与 Q/K 路径使用实际 37760 token、7头×128、96维 RoPE 布局。新旧输出均逐位一致。每项各 6 对交错 A/B：

| 路径 | 原中位数 | 新中位数 |
| --- | ---: | ---: |
| QKV，1024行 | 8.205 ms | 7.501 ms |
| Attention out，1024行，不含通信 | 6.001 ms | 5.074 ms |
| MLP fc1，1024行 | 9.138 ms | 8.484 ms |
| MLP fc2，1024行，不含通信 | 7.264 ms | 6.276 ms |
| 完整 MLP 激活 | 101.455 ms | 50.369 ms |
| Q/K Norm＋RoPE | 246.389 ms | 176.932 ms |

这是局部样本，不能外推整层或完整生成。Q/K 单卡输入有限且随机，真实 block 的不同层组合还需要 TP8 验证。

**TP8 验收设计**

基线启用此前全部本地优化：native Attention、direct store、FP32 输入复用/condition gather、finite 位检查、三段 modulation fusion 和 Norm 输入展开。候选依次启用 Linear 输出转换、MLP 布局、Q/K 布局。每个变体各预热 2 次，AdaLN 在重放中每次重新计算。

旧路径与三个增量分别比较 Norm1、Attention residual、MLP 输入、最终 gate 和 block 输出；真实八卡 TP 通信保留。Linear、MLP、QK 和总链路分别各测 6 对交错 A/B。主指标每轮取最慢 rank，再取中位数。计时不启用 profiler，末尾另跑旧/新 trace。

**TP8 正式结果**

| 增量对照 | 原中位数 | 新中位数 | 降低 | 改善对数 |
| --- | ---: | ---: | ---: | ---: |
| Linear 输出写回 | 3009.575 ms | 2892.836 ms | 3.879% | 6/6 |
| 再增加 MLP 布局复制 | 2902.627 ms | 2851.825 ms | 1.750% | 6/6 |
| 再增加 Q/K 布局复制 | 2849.022 ms | 2774.764 ms | 2.606% | 6/6 |
| 直接比较全部关闭与全部开启 | 3016.657 ms | 2765.670 ms | 8.320% | 6/6 |

各行分别来自一组交错 A/B，不能相加。总链路每对节省 228.227～262.173 ms。全部 8 个 rank 的三个增量变体、中间与最终结果逐位一致。整层 allocator 峰值仍为 29,847,685,120 B，没有整体显存峰值下降证据。本轮没有新增完整 768P 8 步运行。

| Trace 指标 | 原路径 | 全部新路径 |
| --- | ---: | ---: |
| FP32→BF16 Cast | 339 | 35 |
| BF16→FP32 Cast | 143 | 133 |
| 新 round/copy 内核 | 0 | 306 |
| 设备任务总数 | 7242 | 7226 |
| `aten::item` / `_local_scalar_dense`，各自 | 763 | 763 |
| stream 同步 | 97 | 97 |
| device 同步 | 2 | 2 |

减少 304 次 FP32→BF16、10 次 BF16→FP32，共 314 次默认 Cast。必要转换和字节搬运由新的 306 个 AI Core 任务承担，不是完全消除数据处理。GEMM、finite 位检查、原 square/mean/rsqrt 与两次 TP all-reduce 的任务次数保持。同步事件不变。

当前 BF16 两向默认 Cast 剩余 168 次（35+133）。Trace 中累计执行时间 821.087→456.214 ms，包含仍未优化的显式及隐式路径；设备任务累计时间不能替代上面的实际整层 A/B。

16 轮 BF16 原始位复制的非默认 stream 输入提前释放与 allocator 扰动验证也已通过，记录在 `residency/validation.json`。

**数据与复现**

- 实现：`compat/bf16_io/`、`compat/prob_layout_io.py`、`compat/prob_layout_paths.py`。
- 单卡底层：`logs/conversion-layout-20261204/io-final-bits/`。
- 单卡实际路径：`logs/conversion-layout-20261204/paths/`。
- 真实 TP8：`logs/conversion-layout-20261204/tp8/`。
- 工具：`experiments/conversion-layout-20261204/`。

```bash
source ./env.sh
python experiments/conversion-layout-20261204/validate_io.py --output-dir logs/layout-recheck/io
H3_PROB_LINEAR_REUSE_FP32_INPUT=1 python experiments/conversion-layout-20261204/validate_paths.py \
  --output-dir logs/layout-recheck/paths
python experiments/conversion-layout-20261204/run.py --output-dir logs/layout-recheck/tp8
python -S experiments/conversion-layout-20261204/analyze.py logs/layout-recheck/tp8
```
