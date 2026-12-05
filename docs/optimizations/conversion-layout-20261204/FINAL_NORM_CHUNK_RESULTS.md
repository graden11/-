最终输出头 Norm 分块结果

8192 行分块在真实 768P 首步最终 Norm 上通过八卡逐位一致验收。关闭参考比较后的独立性能运行，目标边界约 19.15 秒；对照此前原路径 25.33 秒，单次观测少约 6.18 秒（24.39%）。该边界八卡底层日志未发现显存申请失败或回收重试，torch allocator 重试计数均为 0。没有调用 empty_cache，没有搬运权重。候选仍默认关闭，尚未进行完整 8 步验收。

实现只作用于最终输出头 `transformer.final_layer.norm`，将 `[37760, 5376]` BF16 输入按行切成四个 8192 行块和一个 4992 行尾块。每块仍调用原组件，保留完整 5376 维归约、真实权重、epsilon=1e-5、输出 BF16 舍入和后续 FP32 转换/投影。预分配最终输出并按行写回；不引入全量 FP32 暂存，不改 Attention 内核。其他形状/设备/dtype/梯度场景按条件回退原路径。

开关 `H3_PROB_FINAL_NORM_CHUNK_ROWS=8192`，默认 0；runner `--final-norm-chunk-rows 8192`。实现位于 `compat/prob_final_norm.py`，通过原 pipeline compat 入口安装，不修改框架源代码。`--final-norm-verify` 仅用于真实输入精度比较，不默认开启。

局部验证使用真实最终 Norm 权重和模型 epsilon，覆盖 1、511、512、513、2048、8193、37760 行，分别比较 512/2048/8192 行块，共21组原始位一致；包含零行与随机 BF16 数据。单卡真实宽度微基准中位数为：原整张64.345 ms，512行132.532 ms，2048行90.079 ms，8192行72.576 ms。此时没有模型驻留的高显存压力，所以原路径更快；分块目标是减少高压环境下工作区需求和重试，不是声称每次 Norm kernel 本身加速。

| 测试 | 边界最慢 rank | 1.64 GB 大额申请失败 | 目标窗口其他申请失败 | allocator 重试 |
| --- | ---: | --- | --- | --- |
| 此前 host-original 原路径 | 25.333 s | 八卡均出现 | 同次大额重试 | 八卡均0 |
| 此前 Norm 前 empty_cache | 18.896 s | 八卡均消失 | rank0两次20 MiB页申请失败 | rank0为2 |
| 本次8192行分块，无empty_cache | 19.155 s | 八卡均消失 | 八卡未发现 | 八卡均0 |

八卡精度组 `verify/` 在每个 rank 同一份真实首步激活上先运行原整张 Norm，再运行分块并比较完整 BF16 原始位，8/8一致。只有通过后才启动 `performance/`，关闭原路径参考计算，独立测量分块。两组使用1344×768、124帧、原8步时间表、seed1101、相同提示词和此前已验收优化；跑到第二步首层结束后自动停止，未执行解码或卸载。

本次精度验收覆盖首步最终 Norm 输出，不等同于完整8步逐位等价。性能数据为顺序启动、共享磁盘缓存的新进程单次观测，尚没有同进程多对交错A/B，不能建立稳定24.39%收益或外推完整请求。原97秒等待没有复现，不能称为97→19秒。host-only事件的主机提交时间不代表独占设备耗时，边界仍以最后block到下一首block的主机完成记录界定；两组都有相同诊断包装。峰值仍由其他计算决定，不宣称整体显存峰值降低。没有直接测量内部工作区大小，只确认原1.64GB申请失败未再出现。

本次精度/性能两组服务均退出码0，八卡目标完成标记齐全，源码快照hash全部核对通过，最终八卡均无NPU运行进程。没有推送GitHub；原计算路径、权重卸载和恢复默认设置不变。

产物：

- `logs/final-norm-chunk-20261204-local-model-eps/validation.json`：正式局部21组精度与微基准。
- `logs/final-norm-chunk-20261204/verify/final-norm-verification/`：八卡真实输入逐位比较。
- `logs/final-norm-chunk-20261204/performance/boundary-summary.json`：八卡边界、日志SHA256和重试记录。
- 两组 `source-snapshot/`、`parameters.json`、`outcome.json`、`service-stop.json`：复现与停止证据。
- `experiments/conversion-layout-20261204/FINAL_NORM_CHUNKS.md`：复现说明。
