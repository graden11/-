# Ascend 910ProB：DiT Attention BF16输出直接写回优化总结

更新：2026-12-02。本文总结已保存的实验、源码和实测证据；属于人工维护的技术总结，不是应用原生完整会话历史。本次整理没有启动新实验或修改实现、环境。

## 1. 结论和交付状态

这项优化针对DiT Attention的**输出整理**：将逐块FP32 PV结果转换为BF16后再拼接的流程，替换为AI_CORE转换并直接写入预分配的最终BF16输出。QK/PV、softmax、数值缩放和原检查保持原逻辑。

当前已完成：单卡输出整理正确性与性能验证、修复版异步生命周期验证、八卡完整形状Attention/投影/归约逐位对照、真实768P首步第二层trace，以及独立重启后的完整八步音视频生成。

性能结论按范围区分：

| 范围 | 对照 | 本次/候选 | 可支持的结论 |
|---|---:|---:|---|
| 修复版295块输出整理，中位数 | 125.620 ms | 15.562 ms | 同轮微基准耗时少87.61%，约8.07倍；仅输出整理 |
| 完整Attention同步均值 | 2.350724 s | 2.197539 s | 历史对照低6.52%；不是受控因果收益 |
| 完整DiT block同步均值 | 5.947270 s | 5.793595 s | 历史对照低2.58% |
| 八步diffuse阶段 | 2555.883796 s | 2489.444167 s | 历史对照低2.60% |

完整Attention和block均值取rank0、步骤3～8、每次300个层样本。两次运行分别来自11月27日和12月2日；selected compat源码hash相同不能证明所有运行时、缓存及系统条件相同。**6.52%和2.60%是历史对照观测值，独立收益仍需当前同环境、充分预热、交错顺序的旧/新完整Attention A/B。**

完整请求本次2776.220秒（46分16秒），历史3315.021秒。整单少约539秒的大部分发生在VAE解码，原因尚未定位，不能算作Attention优化收益。

当前交付为隔离实验实现，尚未覆盖正式主线或发布GitHub，也未证明持续多请求服务、跨版本兼容或完整视频数值等价。

## 2. 优化对象与原始开销

在已成功部署的910ProB兼容Attention中：

- QK和PV采用原有局部FP16计算与缩放，PV恢复至FP32后保留数值检查。
- 对每个Query分块，原实现执行`pv.to(torch.bfloat16)`，保存至列表。
- 最后使用`torch.cat(..., dim=-2)`生成最终输出。

真实768P、TP8时，每rank的Attention形状为`[1, 7, 37760, 128]`，Query块大小128，因此每层有295块输出。

原输出路径需要295次分块转换、多个BF16临时结果及一次拼接。在该910ProB环境中，相关BF16转换可落到AI_CPU，输出整理的调用和搬运开销明显。

优化前后数据流：

```text
原路径：FP32 PV块 → 各块转换BF16 → 保存295个临时结果 → cat最终输出
新路径：预分配最终BF16输出 → FP32 PV块经AI_CORE转换 → 直接写入该块目标位置
```

优化没有增加BF16矩阵乘能力，没有将模型权重整体FP16化，也没有替换原Attention数学公式或关闭数值检查。输出整理只占完整Attention的一部分，因此微基准约8倍不等于完整Attention或整模型约8倍。

## 3. 实现结构与适用条件

### AI_CORE转换与布局

`handoff/experiments/bf16-direct-store-20261130/build_store.py`使用TBE/TIK为Ascend910构建kernel。将FP32位模式视为32位整数，以舍入到最近偶数的方式生成BF16高16位，不经由FP16中间值：

```text
u = FP32位模式
rounded = u + 0x7fff + ((u >> 16) & 1)
BF16位模式 = rounded >> 16
```

目标按head、最终Query长度和当前块偏移定位，直接写入最终输出。当前适用已验证的有限输入实验路径；不能据此承诺未测试NaN/Inf载荷语义或任意设备/布局都可用。

### 异步提交及生命周期

Python `QueuedStore.enqueue`检查设备、FP32输入/BF16输出、shape、连续布局、32字节对齐和推理模式。C++通过当前NPU流提交`OpCommand::RunOpApi`任务，回调使用`rtKernelLaunch`启动kernel。

回调按值捕获输入/输出Tensor，并对两者执行allocator `recordStream`，使异步执行期间的Tensor存活与流使用关系得到保留。修复没有删除这些生命周期保护。

binary名称中的`s0`是复用注册名称，当前输出位置通过每次enqueue的运行时字节偏移传入；不能根据名称认为295次都写向第一块。

### 仅接入DiT

`prob_direct_output.py`通过`DIT_CONTEXT`限定DiT block域，仅对已准备的形状、SoC103和BF16接口启用候选。文本编码器和VAE继续原Attention路径。真实形状在去噪计时循环之前编译/注册，未准备的形状会被拒绝。

本次验证环境：8×910ProB，CANN 9.1.0、torch_npu 2.10.0.post4、PyTorch 2.10.0环境，vLLM 0.32系/vLLM-Omni，使用既有vLLM-Ascend通信适配。测试不是对910B、其他CANN或torch_npu版本的兼容性承诺。

## 4. 八卡接入问题及最小修复

### 触发条件与表现

初版单卡测试通过，但首次真实768P TP8请求中，部分rank停在新桥接提交位置；其他rank已完成Attention，在输出投影后的HCCL归约等待并超时。

diag03在旧路径先执行、已经预热后可通过；diag04改为新路径首次执行完整37760×37760 Attention，复现rank0/1持续停顿，并在20/60/100秒原生线程栈中取得等待环证据。首次编译、动态PV生成/释放、allocator与任务队列交织，是本次复现的关键执行条件；不能把295次写回直接等同于已证明队列4096槽位填满。

### 来源组件和调用链

```text
vLLM-Omni DiT Attention
  → 隔离Python输出适配
  → 交接queued_store.cpp/pybind enqueue
  → torch_npu allocator、回收线程与任务队列
  → CANN首次算子编译/执行
  → Attention返回后进入投影和HCCL归约
```

diag04原生栈支持以下锁等待关系：

1. Python主线程默认持GIL进入enqueue，在`recordStream`等待allocator互斥锁。
2. 后台Tensor回收路径持allocator锁，在事件记录/任务队列路径等待。
3. 任务执行线程在CANN首次算子编译路径等待GIL。

因此形成GIL→allocator锁→任务队列→GIL的等待环。HCCL超时是已到达归约的rank等待落后rank时暴露的后续错误。

这是新增实验桥接与torch_npu/CANN执行机制交互的现场问题；没有证据将其归为vLLM、vLLM-Ascend或vLLM-Omni的依赖声明冲突。相关包最初由哪个安装步骤引入，本轮未追溯。原模型停顿时没有同样原生栈，但修复后的最小诊断和同配置真实模型完成构成支持；不能由单次通过推广为所有负载下均无死锁。

### 修复内容

隔离C++桥接仅在enqueue绑定添加：

```cpp
module.def("enqueue", &enqueue_store,
    pybind11::call_guard<pybind11::gil_scoped_release>());
```

进入C++提交期间释放GIL，避免主线程持GIL等待allocator锁。Python使用独立扩展名及构建目录，并在导入输出适配前明确选择修复模块。

Tensor捕获、`recordStream`、队列提交、kernel数学、精度、通信、并行、卸载和超时保留。原handoff源码未覆盖。

修复代价：同进程、相同预分配输入、交错21轮、丢弃前5轮的旧/新桥接对照，295块输出中位数6.110→6.889ms，多0.780ms（12.76%），逐位一致。该开销只比较桥接版本；不能与125.620ms的原Cast/cat路径混淆。

## 5. 验证证据

| 层级 | 已完成 | 适用边界 |
|---|---|---|
| 转换kernel | 有限边界、舍入、保护区与布局验证通过 | 最初六阶段单卡验证，不能替代最终模型验证 |
| 初版Attention | 9类Attention逐位对照、9类非有限输入拒绝通过 | 证明已覆盖算子用例，不能独自证明异步多卡安全 |
| 修复版生命周期 | 同流、副流、提前释放输入、提前释放输出；各12轮，共48轮通过 | 每轮3次写回；额外由完整295块Attention补充覆盖 |
| 修复版八卡完整形状 | diag06新路径先执行；8rank每rank295写回，随后与旧Attention及投影归约逐位一致 | 含首次编译和取栈，不作性能A/B |
| 真实768P首步 | 8rank各50层及scheduler更新完成；118000次实际写回；第二步前按计划停止 | 保持原检查；原始profile内存记录存在限制 |
| 指定第二层trace | rank0/step1/blocks.1，离线确认295个AI_CORE写回和295次host桥接 | 4条内存记录不完整、无标准ProfilerStep，不称内存时间线完整 |
| 完整八步 | 8rank各400层、共944000次写回，64份步记录、32000条层计时齐全 | 单次请求；局部参考及finite检查不等同完整视频质量等价 |

第二层trace没有原PV块FP32→BF16输出Cast，Attention范围内没有`aten::cat`。整层仍包含投影、输入缩放、检查等所需Cast，不能说整层消除了全部Cast。

295个写回kernel的设备执行时间合计4.755ms，中位数16.13μs。这个数字不含Python、队列等待、检查及其他Attention操作，不能替代本层Attention约2.207秒的同步耗时。

部分早期诊断曾因代理脚本的启动开关、spawn推理上下文、文件名或导入路径错误失效；这些轮次未作为kernel正确性或故障根因证据。最终有效八卡结果以diag06及真实两条模型请求为准。

## 6. 完整请求和性能解释

最终完整请求：1344×768、124帧、24fps、8步、seed1101、flow_shift12/audio_flow_shift3；TP8/textTP8/USP1/ring1，原BF16/FP32权重、局部FP16、原检查和阶段释放。

rank0各步完成点增量：411.467、302.886、295.757、295.231、295.752、295.619、295.515、295.549秒。首步包含首次编译，不与热态层耗时直接相除作为加速比。

最终H264/AAC MP4完整解码得到124帧1344×768图像，以及每通道165600个音频样本，音频有限值通过；文件5671482字节。9份局部CPU FP32参考均通过。服务端、客户端和监督均退出0，最终八卡释放。

VAE前DiT和文本权重均移至CPU，框架allocated约22.996→9.285 GiB/卡。本次rank0阶段释放38.167秒，高于历史4.890秒，原因未定位；其余rank耗时不一。没有更改卸载或同步策略来掩盖该差异。

完整请求阶段计时如下，仅用于记录及识别跨次差异：

| 阶段 | 历史秒 | 本次秒 |
|---|---:|---:|
| diffuse | 2555.884 | 2489.444 |
| 视频VAE | 383.976 | 178.710 |
| 音频VAE | 334.331 | 42.927 |
| decode含阶段释放 | 723.316 | 259.934 |
| 服务总推理 | 3315.021 | 2776.220 |

decode包含VAE子阶段，不能重复累加。VAE大幅下降不属于已验证的直接写回收益，尚不能定为首次编译或缓存原因。微基准、历史Attention对照、完整请求分别回答“输出整理是否变快”“模型内Attention是否呈现较低耗时”“链路是否跑通”，三者不能混成一个加速倍数。

## 7. 交付文件及后续事项

所有产物位于本文件所在目录`experiments/h3-direct-store-model-20261202/`。

| 内容 | 路径 |
|---|---|
| 原kernel和适配源码 | `handoff/experiments/bf16-direct-store-20261130/` |
| 最小GIL修复C++/Python | `repairs/gil-release/queued_store.cpp`、`queued_store.py` |
| 已验证模型overlay | `overlay-gil-release/` |
| 两阶段监督入口 | `run_model_gil_release.py`，先trace、审查后full |
| 八卡修复验证 | `diagnostic-06-summary.json`、`eight-rank-diagnostic-06/` |
| 修复版单卡输出/生命周期 | `gil-release-validation/` |
| GIL释放开销对照 | `bridge-overhead-comparison/` |
| 真实首步及第二层原始profile | `run-trace-02/` |
| 离线trace和设备算子CSV | `trace02-offline-analysis/` |
| 真实八步请求和MP4 | `run-full-02/`、`run-full-02/request/output.mp4` |
| 完整请求统计 | `full02-result.json`、`full02-per-step.csv`、`full02-layer-timings.csv` |
| Attention历史对照原始复算 | `ATTENTION_ATTRIBUTION_AUDIT.json`、`audit_attention_attribution.py` |
| 完整请求校验和运行日志 | `full02-copy-verification.json`、`full02-runtime-logs.tar.gz` |

归档已核验：首步207文件，离线解析130文件，完整请求170文件及44份运行日志，均保留对应SHA256验证记录。

尚待完成的工作：

1. 要量化独立Attention收益，在当前环境对完整37760×37760形状做充分预热、交错顺序的旧/新输出路径A/B，保留相同检查并验证逐位一致。
2. 单独只读追溯VAE阶段及rank0释放耗时差异；没有证据前不归因于缓存或Attention。
3. 若准备正式合入，整理运行时形状/版本适用范围、异常与回退策略，并单独验证持续服务和更广输入；本次并未完成这些验收。
4. 汇总脚本有一处待确认的记录数量断言：错误预期8条Attention诊断，实际24条（每rank两种文本形状加一种DiT形状），全部finite检查开启。证据和拟补丁已保存，未因本次总结自动应用；不影响已验证的原始3200层、视频及本总结引用的独立复算。

以上后续实验或实现调整均未在本次总结中执行。遇到新的运行或性能问题仍按AGENTS保存现场、说明证据/方案/代价，确认后才修复。

## 8. 推荐对外表述

> 在Ascend 910ProB的DiT Attention中，将FP32 PV块转换BF16后拼接替换为AI_CORE转换并直接写入最终输出，并修复异步桥接持GIL引发的等待环。修复版295块输出整理微基准125.62→15.56ms；真实768P TP8首步trace及完整八步生成均通过。模型内Attention热态历史对照均值2.3507→2.1975s，约低6.52%，但仍需同条件A/B确认独立收益。VAE与整单跨次耗时差异不作为该优化收益。
