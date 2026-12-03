# BF16直接写回：部署接入与历史结果

当前运行代码统一位于根`compat/`。本次纠正之前只上传资料包的方式，把BF16输出直接写回接入部署入口；历史源码快照可通过`h3-prob-bf16-experiment-20261202`标签查看，不再在main中维护另一套runtime。

## 原理和使用

在受保护局部FP16 Attention中，PV恢复为FP32后，由AI_CORE整数RNE转换写入预分配BF16输出，替代逐块Cast和最终cat。保留QK/PV、Softmax、mask、二次幂缩放、原DeferredChecks及PV检查。

异步桥接使用OpCommand任务队列，持有Tensor并recordStream，pybind入口释放GIL，避免之前的队列/allocator等待环。转换与运行时源码位于`compat/bf16_direct_store/`，入口为`compat/prob_direct_output.py`。

默认只在SoC103、启用局部FP16和检查、BF16输出、推理模式、Q≥128且V宽度为16倍数时启用；不支持形状继续走旧路径。原阶段释放启动器直接使用这套compat，无须复制实验目录。

```bash
bash optimizations-768p/start-stage-release.sh
```

回退到逐块Cast/cat：

```bash
H3_PROB_ATTN_DIRECT_STORE=0 bash optimizations-768p/start-stage-release.sh
```

默认启用不等于所有Attention调用都会命中；短Q、宽度不匹配及未开启保护FP16的调用继续回退。阶段卸载仍是每进程一请求，不保证连续服务。

## 验证层级

之前已完成：本机正式兼容层10类Attention对照、9类非有限值拒绝、48次stream/生命周期检查、完整TP8小视频，以及远端实验overlay完整768P八步和真实trace。远端overlay与本次根部署代码属于不同集成方式，历史完整生成不能代替本次新部署的整模型验收。

本次用待发布根compat重新执行数值与生命周期检查、八rank Attention及HCCL验证，结果归档到`results/integration-20261203/`。未重新安装全新容器或重跑完整版；没有给本次接入新增整模型性能数字。

在已安装固定框架和依赖的环境复测：

```bash
source ./env.sh
python tests/check_bf16_direct_store.py --output-dir logs/bf16-regression
HCCL_BUFFSIZE=64 HCCL_NPU_SOCKET_PORT_RANGE=auto \
  torchrun --standalone --nproc-per-node=8 tests/check_bf16_tp8.py \
  --output-dir logs/bf16-tp8-regression
```

## 历史性能证据

| 范围 | 原路径/历史 | BF16直接写回 | 口径 |
|---|---:|---:|---|
| 295块输出整理 | 125.620ms | 15.562ms | 同轮微基准，低87.61%；仅输出整理 |
| Attention同步均值 | 2.350724s | 2.197539s | 跨日期rank0步骤3～8，低6.52% |
| 八步diffuse | 2555.883796s | 2489.444167s | 跨日期观测，低2.60% |

历史完整Attention缺少同环境充分预热交错A/B，6.52%和2.60%不是受控独立因果收益。整单及VAE时间差不能全部归给输出整理。

原报告保留当时的叙述，包括“隔离实现/尚未接入”等历史状态；当前状态以本页和版本演进为准。

- [历史机制与优化总结](OPTIMIZATION_SUMMARY.md)
- [历史Attention归因复核](ATTENTION_ATTRIBUTION_AUDIT.md)
- [历史完整8步结果](FULL02_RESULTS.md)
- [历史第二层trace核对](TRACE02_PROFILE_REVIEW.md)
- `results/`：保留数值、逐步计时和trace摘要；`results/integration-20261203/`为本次重新验证。
- 原始实验源码与完整资料包保留在`h3-prob-bf16-experiment-20261202`标签；模型、视频、二进制缓存及原始大日志不随本次提交发布。

依赖、框架补丁和安装入口见[根README](../../../README.md)；版本关系见[版本演进](../../VERSION_HISTORY.md)。
