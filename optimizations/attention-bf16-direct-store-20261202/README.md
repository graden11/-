# DiT Attention BF16直接写回：2026-12-02实验记录

本目录为新增实验资料，保留仓库原部署代码和说明。正式部署入口未切换到该候选。

将Attention输出的“FP32 PV逐块转换BF16，再cat”替换为“AI_CORE转换并直接写入预分配BF16输出”，保留原QK/PV、softmax、缩放、检查和通信。八卡首次执行暴露的GIL/allocator/队列等待环，通过C++ enqueue绑定释放GIL做最小修复；Tensor捕获和recordStream保留。

| 测量范围 | 原路径/历史 | 修复后 | 证据性质 |
|---|---:|---:|---|
| 295块输出整理 | 125.620 ms | 15.562 ms | 同轮单卡微基准，耗时少87.61% |
| Attention同步均值 | 2.350724 s | 2.197539 s | rank0步骤3～8，各300层，跨日期观测低6.52% |
| 八步diffuse | 2555.883796 s | 2489.444167 s | 跨日期观测低2.60% |

**完整Attention尚缺当前同环境充分预热的交错A/B，历史6.52%不是受控独立收益结论。VAE解码降时原因未定位，整单耗时下降不归为Attention优化收益。**

真实768P TP8首步第二层trace确认295个AI_CORE写回、295次host桥接，无PV块输出Cast，Attention区间内无aten::cat。完整8步八卡各400层、共944000次写回；124帧1344×768视频和AAC音频完整解码通过，9份局部CPU参考通过。单请求验证不等于完整视频数值等价或持续服务验收。

## 阅读与产物

- [完整优化总结](OPTIMIZATION_SUMMARY.md)：机制、边界、等待环修复、验证层级、性能口径和待办。
- [Attention归因复核](ATTENTION_ATTRIBUTION_AUDIT.md)：Attention本体统计与VAE差异分开解释。
- [完整八步结果](FULL02_RESULTS.md)、[第二层trace核对](TRACE02_PROFILE_REVIEW.md)。
- `results/`：从已保存本机结果整理的结构化摘要、逐步计时、295条写回kernel明细及Cast分类；SHA256SUMS校验本次上传内容。
- `source/`：已验证kernel、原始runtime基类、修复桥接、输出适配和模型hook的源码快照；`SOURCE_MANIFEST.json`核验与本地实测源码一致。
- `SOURCE_NOTES.md`：源码目录对应关系、导入约束及状态说明。

源码快照用于审阅机制，不是可直接替换根目录compat的安装补丁。本目录未包含完整实验驱动/手动审查门槛，不能据此宣称已提供全新环境一键复现。现有部署基础见[仓库根README](../../README.md)。

## 保存范围和限制

本次上传技术报告、修复源码快照和精简验证结果。模型权重、编译binary/缓存、195MB完整trace、原始大日志和视频保留于用户实验归档，不随本次资料提交上传。报告中提到的`run-full-02/`等路径是本机归档索引，并非GitHub已有文件；可在本目录`results/`查看已上传的摘要。

JSON摘要中的本机工作目录和源码路径已替换为相对实验标记；数值、测量范围及结论保留。源码快照本身不改写，包含实测环境中已用的`/workspace/codex`及CANN路径，不代表通用安装位置。

离线profile有4条不完整内存记录、无标准ProfilerStep，仅以自定义层scope和对应设备记录支持算子核对，不宣称完整内存时间线。报告汇总脚本另有预期8条而实际24条Attention诊断的断言错误，修正尚未应用，事实和证据保留于results；不影响已存完整请求与媒体成功记录。

测试环境：8×Ascend910ProB/SoC103，CANN9.1.0、torch2.10.0、torch_npu2.10.0.post4、vLLM0.32系/vLLM-Omni及既有vLLM-Ascend适配。未声称跨版本/设备兼容。

本目录为2026-12-02实验技术记录。OpenAI Codex协助整理源码快照、数据核对及报告；任务范围和发布要求由用户提供。
