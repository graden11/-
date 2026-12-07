# Attention 性能基线：先测量，再决定优化

本轮撤回此前按源码直接安排 tile/双缓冲优先级的结论。目标是测量当前已经采用 TIK 分块、在线 Softmax 和片上数据流的第一代独立融合内核，尚不决定如何优化。不修改正式运行时、内核计算、tile、数值检查、舍入或回退，不推送 GitHub。

## 测量条件

- Ascend910ProB / SoC103，逻辑 NPU1，torch 2.10 / torch_npu 2.10.0.post4。
- 已保存的真实首层 Q/K/V，形状 `[1,7,37760,128]`；沿用原非连续输入布局，不替换为合成连续数据。
- 有效 Key 前缀为 37745，逐段检查捕获 mask 的全部 Query 行；保留全部 37760 行输出。
- kernel revision `31e0c14493`；生成器和 C++ 队列桥接与已发布 v0.4 中的文件逐字节相同。使用原实验包装，发布包装的包内导入/缓存目录不同。
- 所有检查开启，保留 FP32 输入范围扫描、二次幂缩放、FP16/NZ 准备、在线统计和 BF16 direct store。
- 单卡独立重放，未启动模型服务；没有完整模型权重驻留、并发 TP8 或 HCCL。此条件用于建立算子基线，不能冒充模型内完整层耗时。
- 先做精度检查与三次完整调用预热，再进行无 profiler 的每项七次热态计时。PMU 使用三个独立进程分别采集 PipeUtilization、Memory、MemoryUB，每组两次相同完整调用。
- 核心源码测试前后 hash 一致；全部测试结束后八卡均无 NPU 运行进程。

精度检查：同一融合输出的标准 BF16 转换与 direct store 逐位一致；head0 的首/中/尾各16行对 CPU FP32 参考的相对 RMS 分别为 0.16440%、0.16782%、0.15972%，与此前记录一致。不是全量 CPU 黄金对照，也不是视频质量新验收。

## 无 profiler 热态基线

| 范围 | 七次中位数 | 最小～最大 |
| --- | ---: | ---: |
| 完整 Attention 调用，包含 prepare/launch/finish | 1581.701 ms | 1574.662～1595.199 ms |
| 输入已准备好的 launch＋完成同步 | 1537.181 ms | 1519.535～1542.907 ms |
| Q/K/V 全部准备 | 51.300 ms | 49.468～56.259 ms |
| 仅 Query 准备 | 16.565 ms | 16.404～19.864 ms |
| 仅 Key 准备 | 16.535 ms | 16.472～18.853 ms |
| 仅 Value 准备 | 16.603 ms | 16.309～17.541 ms |
| 已完成内核输出的 finish | 5.657 ms | 5.614～6.072 ms |

这些是独立同步测量，各项中位数不能直接相加；launch 计时包括 Python/队列提交、分配与等待，不作为纯设备内核时间。首次算子实例准备约1.1～1.7秒，未纳入热态样本；复用已有编译缓存，未测量从零编译成本。

## 同一次调用的时间归属

CPU scope 配合设备时间戳及 `async_npu` flow，将完整调用按互不重叠的墙钟边界切分。下表来自 PipeUtilization 采样，不与无 profiler 样本混算。

| 同一调用 | 完整墙钟 | 内核前 | 设备融合内核 | 内核后 |
| --- | ---: | ---: | ---: | ---: |
| 第一次 | 1584.011 ms | 57.745 ms | 1519.069 ms | 7.197 ms |
| 第二次 | 1581.686 ms | 50.781 ms | 1524.786 ms | 6.119 ms |

第二次调用约96.4%的墙钟位于融合内核。该内核的入口主机 scope 为0.330ms，源码的 `finish` 主机 scope 为1525.692ms；后者包含 `flags` 取值对在途内核的等待，不能解释成输出转换花了1.526秒。实际内核结束到本次调用完成为6.119ms，其中 direct store 设备任务为4.917ms。

同一调用中已记录设备 kernel 的区间并集为1577.826ms，完整窗口之外的剩余间隔为3.860ms。这不是纯 Python 成本，也不能把“等待内核的主机耗时”再加一次。上述结果表明，本次完整调用主要耗时位于核内，而不是主机不断等候下发。

输入准备的第二次设备累计：ViewCopy 三次23.727ms、Cast 六次12.031ms、范围 ReduceMax 三次3.857ms、FP16 范围 ReduceAll 三次3.026ms、Transpose 十二次2.153ms。它们按 flow 归属输入准备；设备累计不是独立墙钟，也不与上表重复相加。

## 内核内部的硬件计数器

两次 PipeUtilization 样本：

| 流水线 | busy ratio | 工具折算 busy time |
| --- | ---: | ---: |
| Vector | 65.1～65.2% | 约990.6ms |
| Scalar | 60.9% | 约926.0ms |
| Cube / MAC | 2.5% | 约38.7ms |
| MTE1，片上搬运 | 2.6% | 约38.9ms |
| MTE2，输入搬运 | 7.0～7.1% | 约106.3～107.2ms |
| MTE3，输出搬运 | 0.7% | 约11.3ms |

这些是流水线活动计数器，能重叠，不构成可相加的阶段耗时，也不直接等于关键路径可节省时间。Vector 和 Scalar 活动明显高于 Cube；现有证据不足以把主要原因定为 GM 的 K/V 搬运或 Cube 算术。

Memory 采样记录 UB read/write 约34.5/19.1、L1 read/write 约6.88/7.64、main-memory read 约0.218，单位采用工具输出的GB/s。MemoryUB 记录 Vector 对 UB read/write 约8.27/4.75、Scalar read/write 约0.104/0.003。工具公式涉及 block、核数和调度波次归一化，不能直接当作整卡 HBM 实测带宽，也不能据此断言带宽饱和或不饱和。

尤其不能把 CSV 的 `cube_utilization(%)≈53.2～53.4` 当作 Cube 算术 busy ratio：本机工具的 `cube_usage()` 实现使用 total_cycles、频率、核数和 task_duration 推导该列，未乘 MAC busy ratio。本文以 `mac_ratio` 记录 Cube 活动，保留原始 CSV 供审阅。

## 已经定位与尚未定位的边界

现在确定的是：完整调用约1.58秒，主核约1.52～1.54秒；核内 Vector/Scalar 活动突出。最新已有 TP8 的六次 rank0 trace 内核为1517.492～1543.452ms，与本次单卡量级一致，但那是历史 trace，不能替代本轮并发 TP8 重测。

尚未测清：Vector 时间在 Softmax max/exp/sum、范围检查、FP16往返、输出修正之间的占比；Scalar 时间在行广播、循环/地址计算、同步依赖之间的占比；它们与 Cube/MTE 的实际重叠、各核负载和等待原因。PMU 总计不能给这些源码段分配独占毫秒。因此，本轮不承诺“先增大 Query tile”或“先做 K/V 双缓冲”。

若继续定位，下一项是进一步测这些源码段及依赖等待，采用该不变版本作对照，区分诊断插桩扰动和真实耗时，再依据结果选择实现方案。不能用关闭 finite 检查的结果当作可交付收益。

## 原始证据与复跑

- `experiments/attention-baseline-20261205/run.py`：不改变核心计算的精度、热态分段及PMU采集。
- `experiments/attention-baseline-20261205/analyze.py`：按 CPU→NPU flow 归属设备任务，区间并集与PMU汇总。
- `logs/attention-baseline-20261205/pipe/summary.json`：七次原始样本、形状、stride、源码hash和精度。
- `logs/attention-baseline-20261205/pipe/analysis.json`：两次完整调用时间线、逐任务及流水线数据。
- `logs/attention-baseline-20261205/memory/analysis.json`、`logs/attention-baseline-20261205/ub/analysis.json`：独立内存计数器采集。
- 三个目录各自 `trace/` 下保留原始采集文件、kernel_details.csv、trace_view.json及解析日志。

```bash
source ./env.sh
python -u experiments/attention-baseline-20261205/run.py \
  --output-dir logs/attention-baseline-recheck/pipe --metric PipeUtilization
python -c 'import torch_npu; torch_npu.profiler.profiler.analyse("logs/attention-baseline-recheck/pipe/trace", max_process_number=4)'
python experiments/attention-baseline-20261205/analyze.py logs/attention-baseline-recheck/pipe
```

使用新输出目录。首次 Pipe 采集保留了 profiler 停止状态警告；两次完整scope、两次目标内核、输入/输出任务与PMU均已出现并可关联。后续Memory和MemoryUB使用显式单次active schedule，之前已手动预热三次完整调用；profiler自身仍提示其schedule未设置warmup。保留这些提示，不把采样吞吐作为正式无profiler延迟。
