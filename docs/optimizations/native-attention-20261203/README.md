# v0.3：独立C100融合Attention

在v0.2的根部署代码上逐项接入QK→在线Softmax→PV融合，保留已有FP32→BF16直接写回。运行代码统一维护在根`compat/`，本目录仅提供报告和精简测试结果。

融合实现参考TIK的分块和在线归约方式，独立编写；没有复制归档Attention类，不把SoC103伪装成910B。新内核沿用完整版实测的builder与C++桥接，Python包装只调整为包内导入和`runtime/native-attention/`缓存位置。

## 启用和回退

安装仍按[根README](../../../README.md)，固定CANN9.1、torch2.10、torch_npu2.10.0.post4及原框架补丁；没有增加新的框架或模型依赖。

默认`H3_PROB_NATIVE_ATTN=0`，运行行为保留v0.2。显式启用：

```bash
H3_PROB_NATIVE_ATTN=1 H3_PROB_ATTN_DIRECT_STORE=1 \
  bash optimizations-768p/start-stage-release.sh
```

如需记录原有诊断，仍可使用已有的单请求入口：

```bash
H3_RUN_DIR=/experiment-data/run-native-001 \
  H3_PROB_NATIVE_ATTN=1 H3_PROB_ATTN_DIRECT_STORE=1 \
  H3_PROB_NATIVE_DIAGNOSTICS_DIR=/experiment-data/run-native-001/native-attention \
  bash optimizations-768p/start-recorded-single.sh
```

`H3_RUN_DIR`必须不存在。该入口开启旧同步计时和CPU参考，会增加开销；不能把它与关闭诊断的结果直接比较。

只回退融合、保留BF16写回：

```bash
H3_PROB_NATIVE_ATTN=0 H3_PROB_ATTN_DIRECT_STORE=1 \
  bash optimizations-768p/start-stage-release.sh
```

`H3_PROB_ATTN_DIRECT_STORE=0`使融合输出使用标准BF16转换；如果融合也关闭，则恢复v0.1的逐块Cast/cat。开关在启动前设置，改变后重启服务。

## 覆盖和保护

- SoC103、推理、BF16输入、B1、D128、1～8头，128≤Q≤37760、512≤K≤37760，Q/K/V头数相同。
- 支持dense及原始`[1,K]` bool连续Key前缀，逐次核验mask内容与`valid_kv_length`；保留完整Query行。零有效Key输出精确零。
- causal、GQA、FP32、短Q、完整Q×K mask、非前缀和错误元数据等继续原路径，不能忽略语义强制融合。
- QKV投影、Norm/RoPE、输出投影、跨卡通信、MLP及VAE均不包含在新融合内核中。
- 输入范围扫描、二次幂缩放、FP16准备、内部范围/有限值/正分母检查均保留。在线统计和PV累积为FP32；在线算法改变舍入顺序，不要求与旧Attention逐位一致。
- `H3_PROB_NATIVE_VALIDATE=1`在设备0第1/26/50次真实调用做局部旧路径和CPU FP32参考，会额外增加工作；默认0。生产诊断可以用`H3_PROB_NATIVE_DIAGNOSTICS_DIR`记录分派计数。
- `H3_PROB_NATIVE_CACHE`可指定自研融合缓存，默认`runtime/native-attention/`。现有BF16缓存仍在`runtime/bf16-direct-store/`，均不入Git。首次shape仍可能编译/注册，没有实现自动启动预热。

所有启动入口仍使用原来的VAE前DiT/text卸载；当前按每进程一请求使用，没有下一请求权重恢复保证。

## 性能与完整生成

| 范围 | 原路径/历史 | 新融合 | 耗时下降 |
|---|---:|---:|---:|
| 单卡完整真实输入，含既有BF16写回 | 2161.039ms | 1598.825ms | 26.02% |
| 八卡重放，含测试投影/HCCL、取最慢rank | 2176.975ms | 1608.542ms | 26.11% |
| 同机768P模型Attention每层中位数 | 2196.4ms | 1606.8ms | 26.84% |
| 同机768P模型block每层中位数 | 4293.9ms | 3730.1ms | 13.13% |
| 完整8步diffuse，历史对照 | 2489.444s | 1640.183s | 34.11% |
| 完整请求，不含启动，历史对照 | 2776.220s | 2322.313s | 16.35% |

完整请求为1344×768、124帧、24fps、8步、seed1101、TP8/textTP8/USP1/ring1。八个实际rank各400次融合调用，共3200次；124帧H264和每通道165600个AAC解码样本通过完整媒体检查。默认关闭不是未测试，仍需要按支持范围显式选择。

原始单卡/八卡重放使用有限个交替热样本；八卡真实重放复用同一保存rank输入。模型首步包括首次初始化、同步和额外参考采样。完整8步按用户要求复用既有基线，跨机器、诊断、缓存及FP32条件gather配置不同；34.11%和16.35%只是历史观测，不能全部归因于融合。比例不相加，媒体完整性通过不代表全视频数值或视觉质量等价。

本次v0.3根部署仅新增融合，不把原实验中其他FP32输入复用/gather等配置一并搬入。原完整生成的详细配置与本次打包不同，不宣称按新标签运行必然复现相同整单时间。原实验和本次根入口复测分别记录。

## 解码编译核查

本次完整请求decode647.385秒，比历史259.934秒多387.452秒：视频多134.588秒，音频多287.477秒，其他主要为卸载的部分反而少34.612秒。

音频330.403秒中CompileOp处理累计329.335秒；复用磁盘缓存的单卡同FP32形状重放43.674秒，CompileOp累计42.644秒；同一进程再次解码0.191秒且没有新CompileOp。前两次266条算子类型和顺序一致，解码减少286.729秒、编译准备减少286.691秒。重放用合成latent且没有八卡并发，不据此重算完整版时长。

视频CompileOp累计272.451秒，主要为AsStrided的164.852秒；未单独重放完整八卡视频VAE，历史plog也不完整，因此没有逐秒归因全部视频差额。CompileOp包含缓存查找/图构建/编译准备，不是纯设备kernel时间。

去噪HBM采样仍约31GB/卡，VAE前卸载后框架allocated约25.102→11.391GiB；不能从卸载后的占用推断无需卸载。启动预热、缓存持久化部署和连续请求恢复仍是后续工作，没有在本版本悄悄启用。

## 根部署复测与复现

本次包内导入和默认缓存位置调整后，对待发布代码复测支持/回退、异常输入、环境开关，以及八rank融合/投影/HCCL；结果在`results/packaging-20261203/`。检查不会重新跑完整模型，不替代干净容器验收。

```bash
source ./env.sh
H3_PROB_NATIVE_ATTN=1 H3_PROB_ATTN_FP16=1 H3_PROB_ATTN_FP16_CHECK=1 \
  python tests/check_native_attention.py --output-dir logs/native-routing-check
HCCL_BUFFSIZE=64 HCCL_NPU_SOCKET_PORT_RANGE=auto \
  H3_PROB_ATTN_FP16=1 H3_PROB_ATTN_FP16_CHECK=1 \
  torchrun --standalone --nproc-per-node=8 tests/check_native_tp8.py \
  --output-dir logs/native-tp8-check
```

输出目录请使用新目录，测试按顺序运行。八卡检查默认合成Q129/K512；可用`--capture <saved-real-qkv.pt>`重放自行准备的真实输入，仓库不包含捕获张量、模型、编译binary或视频。

## 报告和数据

- [完整阶段总结](SUMMARY.md)
- [内核实现、单卡正确性与重放](KERNEL_RESULTS.md)
- [八卡及模型首步结果](TP8_RESULTS.md)
- [768P完整8步结果](FULL8_RESULTS.md)
- [解码耗时核查](DECODE_AUDIT.md)
- `results/kernel-final-validation.json`、`tp8-experiment-summary.json`、`full8-result.json`为原实验精简结果。
- `results/decode-audit-summary.json`、`audio-replay.json`保存编译核查证据。
- `results/packaging-20261203/`为本次待发布根部署复测，与原模型实验数据分开。

报告中的`logs/...`等为本地归档索引，不表示这些大文件已上传；结果中绝对工作目录已替换为实验标记，数值保留。源码身份和打包映射记录于`SOURCE_PROVENANCE.json`，根`SHA256SUMS`覆盖可分发文件。

版本关系：[v0.1基础版 → v0.2 BF16写回 → v0.3融合Attention](../../VERSION_HISTORY.md)。
