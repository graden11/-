# 精确 FP32 行最大值实现对比

日期：2026-12-05。实验均位于 `experiments/attention-baseline-20261205/` 和
`logs/rowmax-sweep-20261205/`。原始 Attention builder、Python runtime、C++ enqueue
未修改；本轮没有接入生产路径或推送 GitHub。

## 测试条件与口径

- Ascend910ProB，SoC 103 / C100，逻辑 NPU 1，单进程、单卡。
- 同一份保存的真实 768P Q/K/V：B=1，H=7，Q=K=37760，D=128，有效 K=37745。
- Q tile=32，K tile=128；没有改变 tile、QK/PV、online softmax 或输入输出布局。
- 原始输入有限性检查、QK/分数/PV/输出范围检查、掩码、FP32 运算和原来的
  FP16 舍入点、BF16 direct store 全部保留。
- `prepared`：复用相同预处理输入，计时 launch 加设备同步；不是纯设备事件时间。
- `full`：完整 Attention 调用，包括 prepare、launch、finish、direct store 和同步。
- 每个候选先校验完整 FP32 输出逐位一致、BF16 输出逐位一致、flags 全通过，
  再做预热和交错计时。每轮轮换起点并反转顺序，使用中位数。
- 表内是完整 Attention 耗时，不是孤立 max 微内核耗时。最优仅指本轮实测候选。
  不推算 TP8、单层、去噪整体或完整视频收益。

## 最终九轮复测

来源：`logs/rowmax-sweep-20261205/final-compare/summary.json`。

| 实现 | prepared 中位数 / ms | full 中位数 / ms | full 范围 / ms |
| --- | ---: | ---: | ---: |
| 原实现 | 1543.375 | 1598.211 | 1575.433–1601.095 |
| 原生位重排 + 行内向量树，`row_native_transpose_tree_offsets` | **524.539** | **580.447** | 578.314–585.300 |
| 上述方案再加 Key-group 树，`row_native_transpose_tree_offsets_groups` | 529.591 | 585.333 | 583.744–588.150 |

最终最快候选相对同进程原实现：prepared 降低 **66.01%**，full 降低 **63.68%**，
full 约 **2.75 倍**加速。跨 Key-group 树没有进一步提升，因此保留原七次跨组 vmax。

独立验收进程再做七轮完整调用：原实现 **1590.385 ms**，最快候选 **576.362 ms**。
与此前七轮 **578.231 ms**、最终九轮 **580.447 ms** 一致，收益可复现。

## 其他候选与独立复测

第四轮同一进程、每项七轮：

| 实现 | prepared / ms | full / ms |
| --- | ---: | ---: |
| 原实现 | 1539.113 | 1592.177 |
| 分成两路的标量比较，`row_tree_scalar_balanced` | 603.205 | 656.531 |
| 原生位重排 + 顺序向量 max，`row_native_transpose_offsets` | 563.403 | 616.977 |
| 原生位重排 + 行内向量树 | **525.202** | **578.231** |

第一轮五轮：顺序标量版 full 663.495 ms，两路标量版 657.531 ms，预加载八个标量后
平衡比较版 662.020 ms。第二轮七轮：两路标量版 655.345 ms，顺序标量加 Key-group
树为 669.997 ms。后者未带来收益。

## 快速实现做了什么

QK 输出的 NZ 布局中，每行的 128 个分数按 8 组、每组 16 列分布。
先沿这 8 组做原来的七次 FP32 向量 max，得到每行 16 个候选。

随后每个 16×16 FP32 块用三段原生 uint16 `vnchwconv` 重排：
`[row, column, halfword] → [halfword, column, row] → [halfword, row, column] → [column, row, halfword]`。
低、高 16 位始终一起保留、重新配对，因此没有 FP32→FP16 数值转换。

重排后每个候选列沿连续行排列，所有地址满足 32 字节对齐，可以做
16→8→4→2→1 的 FP32 向量归约。得到的最大值仍用于原有 online softmax 状态更新。
没有预存 max、读取旧请求的 max 或移除检查。

导出的 CCE 与实际计时 `.o` 逐字节一致。以第一次 row_candidates 拷贝开始、
online 状态更新之前结束，生成代码调用数如下；这些不是周期数或机器指令数：

| 项目 | 原实现 | 最快候选 |
| --- | ---: | ---: |
| UB→UB 拷贝 | 67 | 3 |
| VA 设置 | 512 | 24 |
| 原生 16 位转置调用 | 128 | 6 |
| Vector barrier | 135 | 16 |
| vmax 调用 | 37 | 15 |
| kernel `.o` 大小 / bytes | 36680 | 6384 |

生成代码：`logs/rowmax-sweep-20261205/compiler-tree/kernel_meta/`。

## 被拒绝及修正的实验

- 直接对行内 FP32 数据做 8→4→2→1：偏移 4 个 FP32 时不满足 32 字节对齐，编译失败。
- 初始原生位重排版本：小尺寸逐位检查失败，未参与真实输入计时。
  独立设备探针逐半字确认三段置换均正确，随后发现 TIK 对切片 Tensor 再取索引时
  会将偏移重置。显式传入源偏移后，小尺寸与完整真实输入校验均通过。
- 第三轮修复中误将源偏移也加到目标地址，编译期越界被拒绝；第四轮修正后才计时。
- 无检查、max replay 等历史诊断版本均未纳入可用性能候选。

独立置换探针和映射数据：`logs/rowmax-sweep-20261205/transpose-probe/`。

## 最快候选精度与行为验收

`logs/rowmax-sweep-20261205/winner-validation/validation.json` 的 **21 条记录全部通过**：

- Q=17、K=143，有效 K=113/0/1，分别测试默认、零、负缩放；与原实现完整 FP32 输出逐位一致。
- 有效 K=0 时输出全零。
- 完整真实 Q/K/V 的 FP32 输出逐位一致，BF16 direct store 输出逐位一致。
- 非默认 NPU stream 上产生输入、执行 Attention 并消费结果，与原实现一致。
- Q/K/V 各自注入 NaN、+Inf、-Inf，九项输入拒绝检查通过。
- 直接构造不安全 prepared Q=65504，内部 QK 范围检查仍拒绝输出。
- 原始三个文件 SHA256 均未变化，全部有限性和范围检查保留。

## 同次采集的硬件计数器

来源：`logs/rowmax-sweep-20261205/winner-validation/trace/` 下的
`ASCEND_PROFILER_OUTPUT/kernel_details.csv`。以下单位为 ms：

| 项目 | 原实现 | 最快候选 |
| --- | ---: | ---: |
| 原生 Attention 设备耗时 | 1537.009 | 523.316 |
| Vector busy | 990.601 | 356.117 |
| Scalar busy | 925.787 | 140.955 |
| Cube busy | 38.669 | 38.669 |
| MTE2 busy | 111.535 | 140.166 |

busy 计数可以重叠，不能相加或当作互斥耗时分解。Cube 工作量保持一致，
大幅减少的是 Vector 与 Scalar 路径。MTE2 busy 增加，因此不能将整体收益解释成
K/V 搬运变快；指令展开、地址设置和归约依赖的减少与本次结果相符。

测试结束后 `npu-smi info` 显示八卡均无运行进程，逻辑 NPU 1 的 HBM 占用归零。

## 复现

```bash
source ./env.sh
export PYTHONDONTWRITEBYTECODE=1
python -u experiments/attention-baseline-20261205/sweep_rowmax.py \
  --directory logs/rowmax-sweep-recheck \
  --variants row_native_transpose_tree_offsets row_native_transpose_tree_offsets_groups \
  --rounds 9
python -u experiments/attention-baseline-20261205/validate_rowmax.py \
  --directory logs/rowmax-validation-recheck \
  --variant row_native_transpose_tree_offsets
```

输出目录必须使用新的路径，避免覆盖既有基准结果。环境中的原有 PYTHONPATH 必须保留。

## 原始源文件 SHA256

- `build_native.py`: `31e0c14493329e9f4a7bb93f23a75e90c2811c7fd14aac3953d63a8b49a95d0c`
- `native_operator.py`: `df27fe3730d0dc2710dd74ab7eecbc7bfb2f7866f3cb8a2de571ecd9e803adff`
- `queued_native.cpp`: `fc05e36de17a5890687498f65d09d0ac97deea89e3eee202ec1fbfa11a9fbe7b`
