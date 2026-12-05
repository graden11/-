# 单层 1.63 秒 BF16 转换的来源追踪

已将上一轮真实 768P TP8 第二层 trace 中的 **1538 个 BF16 Cast**，逐个通过 `async_npu` 连接回原始主线程调用，并与现有 Python 实现和本机 CANN Ascend910 算子元数据核对。本次仅离线分析现有 trace，没有重新运行模型、修改推理路径或关闭检查。

结论：模型模块之间保留 BF16 张量，而当前 ProB 实现的计算、检查和部分布局操作使用 FP32。模块边界、512 行分块、算子内部兼容路径反复产生 BF16 ↔ FP32 往返；这些 Cast 在当前环境均由设备侧 AI CPU 执行，累计 **1630.347 ms/层**。其中部分是明确的精度或接口边界，部分来自检查与布局实现。

这不是宿主机 CPU 搬运，也不是编译时间。1.63 秒是上一轮 rank0 profiler 中 Cast 任务执行时间的累计值，不是本次新增测量或已经实现的可节省时间。

## 一、按业务位置追溯

| 位置 | BF16 两向转换时间 | 为什么存在 |
| --- | ---: | --- |
| Norm1、Attention residual + Norm2、MLP residual | 610.958 ms | BF16 输入展开成 FP32 做归一化和门控，结果写回 BF16；512 行分块重复执行 |
| 四个线性投影 | 513.400 ms | BF16 输入/权重先转 FP32 统计范围并缩放，再用 FP16 GEMM；恢复结果转回 BF16；输出检查再次转 FP32 |
| Q/K RMSNorm + RoPE | 247.378 ms | Q/K 分片布局整理，以及 RMSNorm、RoPE、repeat、cat 内部的 BF16 兼容路径 |
| 两次 TP 归约 | 123.442 ms | 当前 original910 路径用 FP32 做 SUM，归约前展开，之后写回 BF16 |
| MLP SiLUAndMul | 100.048 ms | gate/up 切片整理，加上 SiLU、乘法内部转换 |
| native Attention 输入准备 | 28.767 ms | BF16 Q/K/V 展开作范围与缩放处理；非连续视图还触发布局转换 |
| AdaLN 等 | 6.355 ms | 小投影与接口转换 |
| **总计** | **1630.347 ms** | |

## 二、四个投影中存在明确的输出检查往返

现有路径，见 `compat/prob_linear.py:114`、`compat/prob_checks.py:12`：

```text
BF16 输入/权重
  → FP32：范围统计、缩放
  → FP16：GEMM
  → FP32：恢复缩放、检查
  → BF16：保持模型输出精度
  → FP32：只为检查 BF16 输出是否有限
  → 返回已生成的 BF16 输出
```

最后一次 FP32 展开由 `DeferredChecks.require_finite()` 的 `tensor.float()` 引入。四个投影各有 74 个输出 chunk，因此单层共有 **296 次只为 BF16 输出检查而做的展开**。

| 四个投影中的 BF16 Cast 来源 | 时间 |
| --- | ---: |
| 输入和权重展开 | 82.096 ms |
| 恢复后 FP32 → BF16 | 259.342 ms |
| BF16 输出 → FP32，仅用于有限值检查 | 171.962 ms |
| **总计** | **513.400 ms** |

FP16 → FP32 恢复和 FP32 → FP16 输入转换不计入这个 BF16 表。

已经启用的 FP32 输入复用有效：每个投影输入只在 19 个 2048 行窗口展开，之后 `_scaled_half()` 对已是 FP32 的输入调用 `.float()` 不产生新的 BF16 Cast。并非每个 512 行 chunk 重复展开输入两次。

输出有限值检查的目标仍需保留。只检查转换前 FP32 有限，不足以保证 BF16 结果有限，因为有限 FP32 也可能在舍入时溢出为 BF16 Inf。可以研究在转换时生成标志，或直接检查 BF16 位表示，以免展开整个输出；本次没有修改实现。

## 三、Norm 和 residual 为什么来回转换

代码见 `compat/prob_modulation.py:23`、`:51`、`:63`。

Norm1 每个 chunk 执行：

```text
BF16 x → FP32 → RMSNorm / scale / shift → BF16
```

MLP 最后 gate/residual 每个 chunk 执行：

```text
BF16 residual → FP32 ┐
BF16 branch   → FP32 ┴→ residual + gate × branch → BF16
```

Attention 后的组合阶段更长：

```text
residual、attention 输出展开到 FP32
  → 相加与门控
  → 舍入为 BF16 residual
  → 再展开成 FP32
  → RMSNorm / scale / shift
  → BF16 MLP 输入
```

这里每个 chunk 有 3 次 BF16 → FP32、2 次 FP32 → BF16；74 个 chunk 对应 370 次大块转换，另有少量条件和权重转换。该阶段 Cast 共 **306.201 ms**。

中间 residual 的 BF16 舍入是现有数值语义的一部分。直接让未舍入的 FP32 residual 进入下一次 Norm 会改变结果。将这些步骤融合时仍需重现该舍入边界，但可以避免独立 Cast kernel 与中间张量写回。

FP32 condition gather 已经把很小的条件表先展开，再按行索引；现在的大头是隐藏状态，而不是重复转换大条件表。

## 四、隐藏在连续化和算子内部的转换

把 Cast 再按主线程祖先算子分类，可得到以下互斥分组。这里的分类与上面的业务位置分类是两个观察维度，不能交叉相加。

| 主线程调用路径 | Cast 次数 | 时间 |
| --- | ---: | ---: |
| 显式 `.float()` / `.to()`，不含嵌套布局转换 | 1426 | 1170.640 ms |
| `.contiguous()` / clone 中的布局物化 | 46 | 174.791 ms |
| 算子内部转换，排除上述两类 | 64 | 200.569 ms |
| 归约后跨 dtype `copy_` | 2 | 84.348 ms |
| **总计** | **1538** | **1630.347 ms** |

### MLP 激活：`.contiguous()` 并非只有字节复制

`compat/sitecustomize.py:21` 的 original910 SwiGLU 兼容实现为：

```python
gate, up = x.chunk(2, dim=-1)
return functional.silu(gate.contiguous()) * up.contiguous()
```

从 `[37760,3584]` 的合并投影结果沿最后一维切出 gate/up 后，两个视图的行步长仍来自完整输入。trace 显示：

- 两次连续化各经过 `aten::contiguous → clone → npu_slice`，共 4 个 BF16 Cast，**52.502 ms**。其中展开的 shape 是整个 `[37760,3584]` 源张量，回写的是 `[37760,1792]` 半幅结果。
- `aten::silu` 内部又有 2 个 Cast，**20.407 ms**。
- `aten::mul` 内部还有 3 个 Cast，**27.139 ms**。

因此，100.048 ms 并不是数学上的 SiLU 和乘法需要这么久，而是这条兼容实现与布局处理反复转换数据。当前的独立 Swish/乘法结果仍按 BF16 边界舍入，后续融合需要核对这些边界。

### Q/K Norm + RoPE：名字带 fused，当前并非一个完整融合 kernel

`fused_qk_norm_rope.py:612` 的 NPU 路径依次调用两次 `npu_rms_norm`、两次 RoPE，以及布局整理、cos/sin 扩展和输出拼接。真实 trace 的 Cast 来源如下：

| 最外层调用 | Cast 时间 |
| --- | ---: |
| `npu_rms_norm`，含 Q/K 连续化 | 57.302 ms |
| `npu_rotary_mul`，含其内部 mul/add/cat 与连续化 | 141.616 ms |
| cos/sin 的 `repeat` | 13.620 ms |
| 旋转结果和旁路维度的 `cat` | 34.840 ms |
| **总计** | **247.378 ms** |

其中 100.325 ms 的 Cast 出现在布局物化路径，147.053 ms 出现在其他内部兼容路径。Q/K 是从合并 QKV 中分出的视图；首次整理时可以看到整个 `[37760,2688]` 源张量的展开，超过单独 Q 或 K 的逻辑范围。

## 五、为什么由 AI CPU 执行

本机 CANN 的 `.../tbe/config/ascend910/` 算子注册信息显示：

- AI Core `Cast` 的支持组合包含 FP16 ↔ FP32，没有 BF16。
- `Swish`、`RmsNorm`、`RotaryMul` 的该型号注册输入为 FP16/FP32，没有 BF16。
- `AsStrided` 的该型号注册类型同样没有 BF16。

完整元数据已保存到审计目录。它与 trace 的执行单元、输入输出类型和隐藏转换调用相互印证：BF16 张量虽然可存储、可传入接口，但这些执行路径需借助 FP32 和 AI CPU Cast 完成兼容。

这是当前默认算子实现的限制。之前的 Attention BF16 direct store 使用 AI Core 的整数位操作实现舍入与存储，所以能够避开默认 Cast；本次 trace 中仍正常执行，耗时约 4.909 ms。它只覆盖 Attention 输出，其他模块没有自动使用它。

## 六、追踪后的判断

1. **不能把 1.63 秒整体当成可直接删除的开销。** 其中包含保持 FP32 计算、BF16 接口、BF16 舍入及 FP32 SUM 所需的数值边界。
2. **最明确的额外工作是检查展开：171.962 ms。** 目标应是保留 BF16 输出检查、改变检查方式，避免重新展开完整输出。
3. **布局操作也要一起追。** 174.791 ms 的 Cast 藏在连续化中；只替换 Python 的 `.to(BF16)` 无法覆盖它们。
4. **融合应从具体往返链出发。** 转换、计算、舍入和检查可以在同一 kernel 内完成；需要消除的是独立任务和中间读写，同时保留现有语义。

原始逐条来源：`logs/block-profile-20261203/cast-origin-audit/casts.json`；统计和元数据在同目录。可执行 `python3 -S experiments/block-profile-20261203/audit_cast_origins.py` 复算。本次没有宣称新增提速或推送 GitHub。
