连续请求文本编码差异定位

后续实验完成：仅文本残差Norm采用固定树形FP32归约，真实TP8相同输入重放三次，八卡全部采样点和最终embedding均逐位一致。前三层八卡真实Norm样本与FP64 oracle舍入到BF16逐位一致；候选最终embedding对原路径首轮rank0相对RMS约0.0536%、最大绝对差2.0。这仍是单个短提示词、带侵入式采样的诊断，未覆盖不同提示词或去噪/解码输出；候选仅限`--text-replay-check --text-norm-fixed-tree`，默认关闭，不纳入刚完成的完整8步性能结果。

最新累积版本完整 768P、8 步已通过后，按顺序启动了小规格同提示词文本重放。单条请求在同一进程、相同 input ids/媒体输入上连续执行三次文本编码；不运行去噪或解码。八卡均保存 embedding、文本层、前三层外围模块及 TP all-reduce 输入/输出的原始位。

结果：首个采样分叉点出现在文本第 2 层 `post_attention_layernorm` 输出，rank4/rank7 个别出现 1 个 BF16 元素差异，而该Norm输入在全部rank重复之间逐位一致。随后rank4/rank7的MLP与`reduce-004-input`也出现差异，其他rank在`reduce-004-output`第一次观察到传播的差异。不能把首个分叉归因于HCCL；目前没有在全部rank归约输入均一致时证明HCCL产生差异。跨请求此前观察到的文本embedding差异因此首先来自文本Norm计算路径的非确定归约。

该 Norm 的残差相加、FP32 展开及平方结果稳定；FP32 `mean` 的归约结果会在重复之间变化，最大差约 `8.94e-8`，后续 `rsqrt`/归一化放大为 BF16 输出偶发单元素差异，最大 BF16 差为 1 ULP（约 `6.1035e-5`）。文本重放中的第一个差异在 Norm 输出，尚未修改生产路径。

独立单卡隔离比较真实第 2 层 Norm 输入与权重、epsilon=1e-6：

- 原 FP32 mean 路径：32 次中出现重复波动，其他重复与 FP64 oracle 逐位相同。
- 固定树形 FP32 mean 候选：32 次重复稳定，与该样本 FP64 oracle 逐位一致。
- 原生 `torch_npu.npu_rms_norm` 重放：32 次重复稳定，与该样本 FP64 oracle 逐位一致。

固定树形实现仅为诊断候选，尚未接入生产、尚未在 TP8 真实文本全程验收，也没有性能数据。它会改变归约顺序，必须以真实文本输出、下游 DiT 和完整媒体为验收对象，不能仅凭单个输入通过就替换原路径。该现象也说明“打开通用 deterministic algorithms”不是充分条件：此前隔离中确定性模式仍观察到均值微小变化。

本轮未修改 Attention 内核、框架源代码、权重卸载或默认开关；没有推送 GitHub。完整累积验收及文本重放均已停止，八卡已释放。

证据：

- `logs/cumulative-acceptance-20261204/text-replay/text-replay/analysis.json`：八卡首个分叉点及差异指标。
- `logs/cumulative-acceptance-20261204/text-norm-isolation/validation.json`：真实文本 Norm 32 次重复归约阶段比较。
- `logs/cumulative-acceptance-20261204/text-norm-stable/validation.json`：固定树、原路径和原生 RMSNorm 候选比较。
- `experiments/conversion-layout-20261204/TEXT_REPLAY.md`：重放诊断限制。
