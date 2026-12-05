后续转换与检查标志优化实验

在此前已验收的转换布局基线上，新增两个默认关闭候选：Linear输入BF16→FP32精确AI Core展开，BF16 finite原始标志批量归约。真实TP8单层输入、通信和原数学不变，中间及最终输出逐位一致。每组4对交错A/B，均为4/4正收益；每轮按最慢rank计时，计时与trace分开。

| 对照 | 原中位数 | 候选中位数 | 降低 |
| --- | ---: | ---: | ---: |
| Linear输入展开 | 2793.645 ms | 2724.798 ms | 2.464% |
| 输入展开后再批量归约标志 | 2749.493 ms | 2721.990 ms | 1.000% |
| 直接比较两者合用 | 2785.217 ms | 2706.472 ms | 2.827% |

三行是不同组样本，不能相加。两者合用每对节省60.724～95.761ms，allocator峰值仍29847685120B，不宣称降低整体峰值。本次是TP8单层重放，未纳入刚完成的1213.542秒完整8步结果，不能直接乘层数/步数预测完整收益。

输入候选复用已经位验证过的BF16精确展开内核，替换Linear输入每个2048行准备窗口的`.float()`。保持原512行缩放/FP16 GEMM、FP32恢复、bias、BF16输出及finite/范围检查。尾窗口亦覆盖，其他输入回退原路径。不会缓存更多权重，也不新增常驻大张量。`H3_PROB_LINEAR_INPUT_CORE`默认0，runner `--linear-input-core`。

检查候选保留每个BF16输出的原位检查内核及对应标签，把原先每个标志块单独执行的`== -1`和`.all()`挪到投影返回前，按相同标志尺寸堆叠后逐行归约。维持原`finish()`读取时机和首个失败的原标签，没有取消检查、扩大接受范围或延后到下一投影。`H3_PROB_BATCH_FINITE_FLAGS`默认0，runner `--batch-finite-flags`。FP16饱和边界、NaN和正负Inf故障注入均与原路径检出结果/标签一致。

| Trace指标 | 此前转换布局基线 | 两候选合用 |
| --- | ---: | ---: |
| 默认BF16→FP32 Cast | 133 | 57 |
| 默认FP32→BF16 Cast | 35 | 35 |
| 设备任务总数 | 7226 | 6654 |
| stream同步 | 97 | 97 |
| device同步 | 2 | 2 |
| `aten::item` / `_local_scalar_dense`，各自 | 763 | 763 |

76次输入Cast换为AI Core精确展开，不能称为消除必要转换。任务总数减少572主要来自标志比较/归约合并。主机同步次数保持，当前不声称已解决同步瓶颈。后续若要减少max读取或跨投影合并检查，必须重新验证范围缩放与异常时机，不直接更改。

剩余两向默认Cast为92次，累计设备时间约387.507ms；最大的shape组包括：两次37760×5376 FP32→BF16约84.143ms、RoPE形状1×37760×7×96八次约49.569ms、两次37760×5376 BF16→FP32约39.305ms、MLP形状37760×1792两次FP32→BF16约27.450ms。shape只能说明数据规模，不能单凭shape认定来源；必要通信/数学转换保留，继续优化应先关联主机调用路径。累计设备时间不能视为可回收关键路径收益。

局部四类投影含2048行窗口及384行尾块均逐位一致，真实TP8对Norm1、Attention residual、MLP输入、最终gate和block输出逐位比较通过。八卡已停止并释放，未修改Attention内核、框架源码或权重卸载策略，GitHub未推送。默认开关保持关闭，完整8步累计验收尚需另行进行。

证据：

- `logs/cumulative-acceptance-20261204/linear-input-local/validation.json`：四类Linear局部精度/计时。
- `logs/cumulative-acceptance-20261204/batch-flags-local/validation.json`：检查故障注入。
- `logs/cumulative-acceptance-20261204/remaining-io-tp8/summary.json`：TP8比较与trace统计。
- 同目录`remaining-casts.json`：剩余Cast按shape排序。
- 同目录`results/`、`source-snapshot/`、`source-sha256.json`、`npu-final.txt`：逐卡原始证据与源码。
- `experiments/remaining-io-20261204/run_validated.py`：按局部验证→TP8实验顺序执行。
