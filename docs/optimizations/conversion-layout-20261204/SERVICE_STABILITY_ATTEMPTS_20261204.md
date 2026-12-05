**当前结论**

转换与布局 TP8 验收完成后，按用户要求尝试处理权重恢复、预热和步骤边界等待。不修改 Attention 内核，不推送 GitHub。

权重恢复已实现为默认关闭候选，真实八卡同一服务内三条 256P 请求均成功并通过媒体完整性校验。首次实际规格预热之后，同提示词与不同提示词的请求明显更快。但同提示词同 seed 的两次解码媒体不逐位一致，尚未分离原路径波动、缓存状态与恢复状态的影响，因此没有完成连续请求数值等价验收，不能宣布生产连续服务已完全解决。

步骤边界的约 97 秒间隔已发现底层显存申请重试，但尚未完全定位或修复。

**卸载后的权重恢复**

`compat/prob_stage_release.py` 增加 `H3_PROB_RESTORE_RELEASED_WEIGHTS=1`，默认关闭；runner 参数 `--restore-released-weights`。原 decode 前卸载保留。开启时记录原设备与 pending 状态，在下一次 pipeline.forward 前将 DiT 和文本模型恢复到原设备，检查参数及缓冲区所属设备，再开始新请求。

不改变 dtype，不关闭数值检查，不并发执行恢复。每 rank 的 release/restore 记录保存在 `stage-release/events-rank-*.jsonl`。仅验证单 worker 管理的顺序请求，没有并发请求/混合规格压力测试。

单卡小模型三次卸载与恢复后参数和缓冲区逐位相同，包含 BF16/FP32 混合 dtype。真实八卡的事件顺序均为：

```text
请求1 release → 请求2 restore → 请求2 release → 请求3 restore → 请求3 release
```

全部恢复记录 `all_dit_text_npu=true`，全部卸载记录 `all_dit_text_cpu=true`。第二次请求各卡恢复耗时约 1.159～4.842 s，第三次约 1.204～4.726 s。这是单卡调用时间，不可跨 rank 求和当作请求开销。

**真实请求预热与缓存复用**

同一服务、同一批八卡 worker、全部此前优化和本轮转换布局开启。固定 256×256、107 帧、24fps、2 步、seed1101，顺序执行三条请求：

| 范围 | 第1条：首次规格预热 | 第2条：同提示词 | 第3条：不同提示词 |
| --- | ---: | ---: | ---: |
| 提示词编码 | 117.692 s | 5.484 s | 4.220 s |
| diffuse | 410.910 s | 16.027 s | 16.256 s |
| 视频 VAE | 34.932 s | 7.946 s | 8.305 s |
| 音频 VAE | 42.865 s | 0.196 s | 0.202 s |
| decode，含卸载 | 81.407 s | 11.732 s | 12.033 s |
| 完整服务端请求，不含启动 | 615.142 s | 57.729 s | 38.657 s |

首次预热成本完整计入，没有把它隐藏为免费准备。启动另记 348.125 s。阶段不覆盖所有 pipeline 调度与恢复工作，嵌套 decode/VAE 不能重复相加；第二条与第三条总耗时的额外差异未逐项归因，不能只取最小值宣称稳定 SLA。

第1/2条为 `A red fox walks through a forest.`，第3条为 `A blue bird flies above a forest.`。第一条验证成功后写出 `request/warmup-ready.json`，供独立实验或运维在接正式流量前确认这一规格已完成预热；它不是 HTTP 服务全局准入闸门，也不代表所有提示词长度/规格已预热。

本次确实复用已存在的 CANN 与自研内核磁盘缓存，但新的短序列、packed shape、stride 仍触发了首次准备，因此小规格预热反而花了数分钟。仅指定同一分辨率不足以保证所有请求热态：提示词 token 长度、有效 Key、帧数、批量、dtype、stride 和尾块都可能影响实际规格。

部署时应持久化 CANN 缓存（本机 `/root/atc_data/`）与本项目 `runtime/`，按 SoC/CANN/torch-npu 和源码版本隔离，并在真实 worker 中预热目标规格后再接流量。新进程复用磁盘缓存仍有进程内准备，不能等同于同进程重复请求。这里没有改变全局 JIT 配置，也没有让 CANN 走原始 910 不支持的路径。

**正确性限制**

三条均完整解码 107 帧 256×256 视频；每条音频每通道 142400 个样本，全部有限。客户端和服务端退出码为0。

第1/2条同提示词同 seed 的 MP4 hash 不同，进一步比较解码媒体确认不仅是容器元数据：RGB 像素最大差45、RMS约3.467（0～255），音频最大差约0.01437、RMS约0.001632。没有保存编码前 latent/图像，也没有在不卸载的相同服务中重复同请求作对照，不能把差异断言为权重恢复错误或原路径已有波动。

权重恢复本身只执行设备搬运；单卡权重往返位相同、真实八卡设备检查通过，是已掌握的证据，不替代完整模型的数值对照。恢复开关继续默认关闭。后续应在同规格同服务中增加不卸载重复请求对照，并采样恢复前后权重和编码前 latent，明确差异来源后再决定是否默认用于连续服务。

**首步边界等待的核查**

对先前完整 768P 运行，使用每层 Norm2 主机提交完成记录界定第1→2步边界，并对照八卡 CANN run/debug plog。各卡间隔约96.84 s。

全部八卡在该窗口都出现约1.64GB外部显存申请失败及缓存回收重试；rank0 有7行相关记录。相同窗口 rank0 的61条 CompileOp 处理累计9.224 s，其他卡约9.1～10.5 s。因此不能把整个约97 s称为编译，也不能把所有时间都归因于分配重试。

这修正此前“没有 OOM”的表述：没有未恢复的 OOM 推理失败，但存在底层已恢复的分配失败。旧完整结果仍成功，性能测量没有改写。证据与源日志 hash 保存在 `logs/conversion-layout-20261204/step-boundary-audit/`。

下一项有依据的实验是分别追踪最终输出头、采样器与首层入口，验证在首次最终输出头前释放 allocator 空闲缓存能否减少外部 CANN 分配重试；必须用真实 768P 受控对照，不能凭小规格或时间相减宣布解决。本轮尚未实施这个未经验证的默认改动。

**产物与复现**

- 恢复及异步位复制单卡验证：`logs/conversion-layout-20261204/residency/validation.json`。
- 真实连续请求：`logs/conversion-layout-20261204/sequence/request/validation.json`。
- 逐请求视频、状态和配置：同目录 `request-0/`、`request-1/`、`request-2/`。
- 同提示词解码媒体比较：同目录 `same-prompt-media-comparison.json`。
- 八卡事件：`logs/conversion-layout-20261204/sequence/stage-release/`。
- 全部阶段边界审计：`logs/conversion-layout-20261204/step-boundary-audit/summary.json`。

```bash
source ./env.sh
python -u run_768p_experiment.py --output-dir logs/service-sequence-recheck \
  --nonfused-profile --attention-group-output --attention-direct-store \
  --native-attention --bf16-finite-bits --modulation-fusion all --norm-input-core \
  --linear-output-core --mlp-layout-core --qk-layout-core \
  --restore-released-weights --sequence-check --performance-mode
```

该命令是三条256P请求的诊断，不能当作新的完整768P稳态结果。
