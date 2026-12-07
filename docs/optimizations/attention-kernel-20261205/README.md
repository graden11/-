# v0.5：Attention内核优化与请求缓存实测

在v0.4上累积接入四项Attention改进：

1. 精确高低半字重排及FP32行max向量树，减少转置、地址设置、UB拷贝和barrier。
2. 检查常量按核复用，消除比较前被完全覆盖的冗余标志重置。
3. 精确半字广播，替换逐行标量UB读及vector_dup。
4. 每次repeat处理8行，三条广播位复制各32→4 repeats。

最终第4项包含第3项的改进，不重复运行两套广播。Q/K tile32/128、在线softmax、
FP32数学及求和顺序、FP16舍入点、范围/finite/分母检查及BF16接口保留。
Linear输入精确展开及finite标志批量归约沿用v0.4已有默认关闭实现，本阶段补齐累积完整验收并显式启用。

## 启用和回退

按根README安装后，以新的绝对 `H3_RUN_DIR` 执行 `bash scripts/start-v05-single.sh`。
该入口配置全部累积优化、纯T2VA闲置组件CPU放置、解码前卸载，关闭额外同步诊断，保留轻量证据。
`source scripts/enable-v05.sh` 仅设置计算开关，自定义启动还需配置内存策略。

- `H3_PROB_NATIVE_ROWMAX=off`：原v0.3内核，默认值。
- `row_native_transpose_tree_offsets`：只启用行max阶段。
- `postmax_vector_broadcast`：最终四项合用，v0.5启动器显式选择。
- `H3_PROB_NATIVE_ATTN=0`：整个native路由关闭；不支持的形状和mask仍按原语义回退。
- `H3_PROB_NATIVE_CACHE` 管理共享队列及原核缓存；`H3_PROB_ROWMAX_CACHE` 管理优化核缓存。

builder位于 `compat/native_attention/`，不依赖实验目录或历史日志。两个新builder逐字节等于原实测生成源码，
运行时继承原 `prepare/launch/finish/close`，构建按文件锁跨进程共享，缓存键包含源码hash和有效Key。
无自动预热、权重恢复或新的输入规格泛化。

## 内核收益

各行为各自同进程交错A/B，不相加百分比，不用单层收益乘步数外推整单。

| 阶段 | 单卡完整Attention / 毫秒 | 真实TP8整层增量 / 毫秒 |
| --- | --- | --- |
| 精确行max | 1598.211→580.447（-63.68%） | 原报告以完整生成补充验收 |
| 检查准备及精确半字广播 | 578.089→557.077（-3.63%） | 1681.523→1658.947（-1.34%，12/12对改善） |
| 跨行向量广播 | 556.144→535.672（-3.68%） | 1661.326→1643.568（-1.07%，11/12对改善） |

最终设备内核约480毫秒，单卡完整调用约535毫秒，均为预热后的相应测量范围。
21项精度/行为验证和15组内部标志对照通过；真实TP8 Attention及整层BF16结果逐位一致。
这些是相对原融合核的精确替换，原v0.3融合与更早分块算子的误差口径仍按历史报告保留。

## 完整请求和首次准备

| 当前最终版本请求 | 文本 / 秒 | 去噪 / 秒 | decode / 秒 | 整单，不含启动 |
| --- | ---: | ---: | ---: | ---: |
| 木船复测，31token | 31.183 | 755.191 | 138.035 | 929.940秒，15分30秒 |
| 狐狸，35token | 22.307 | 766.369 | 172.767 | 966.754秒，16分07秒 |
| 新火车首次，45token | 193.919 | 911.391 | 151.414 | 1264.242秒，21分04秒 |
| 火车原样复测 | 21.980 | 759.972 | 162.355 | 949.703秒，15分50秒 |

固定1344×768、124帧、24fps、8步、seed1101；四项及此前累积优化全部开启。
每条新起服务、保留缓存，无请求预热；启动345.787～366.631秒单列。79份运行源码及除提示词外参数一致。
八卡各400次主干命中，共3200次，短文本回退保留，完整音视频校验通过。

火车有效Key37755首次共享构建一次25.017秒，新增335个缓存文件；复测自研核未构建、无新增缓存。
文本及去噪首步贡献主要差额，稳定步骤86～88秒。完整分析见[请求缓存矩阵](REQUEST_CACHE_MATRIX_20261206.md)。
CANN CompileOp处理可重叠且含查找/准备/可能的编译，不能把整单差额全部称为纯编译。
磁盘缓存和进程内预热不同；当前没有干净缓存完整部署或同worker连续768P请求结果。

## 发布验证和限制

完整请求来自原实验部署；本次将依赖收拢到正式包内，另做精确输出/异常/stream、
服务路由与回退、Linear输入/检查标志和八rank/HCCL回归。结果见 `results/packaging-validation.json`。
不声称打包后重新跑过完整模型或干净容器安装。

峰值显存没有改善证据：API29786MiB、HBM约32.65GB，每条当前请求rank0一次20MiB分配失败后重试成功。
解码前卸载和每进程单请求限制保留。已知文本归约波动尚未正式修复，相同seed媒体可能不同，
媒体完整校验不是全视频数值或视觉等价。

历史报告中的“尚未推送”和本地实验路径描述原记录时点。
当前发布入口以本页和根README为准；报告精简归档不包含模型、媒体、张量、原始trace或编译二进制。
无检查及max重放只用于历史定位，不存在于可用runtime。

## 证据导航

- [每日总结](OPTIMIZATION_SUMMARY_20261205.md)、[内核基线](ATTENTION_PERFORMANCE_BASELINE_20261205.md)、[内部分析](ATTENTION_INTERNAL_ANALYSIS_20261205.md)。
- [行max比较](ROWMAX_BENCHMARK_20261205.md)、[检查与广播](ATTENTION_POSTMAX_RESULTS_20261205.md)、[跨行广播](ATTENTION_VECTOR_RESULTS_20261205.md)。
- [新提示词首次](NEW_PROMPT_FULL8_RESULTS_20261205.md)、[木船复测](CACHE_RETEST_RESULTS_20261206.md)、[完整请求缓存矩阵](REQUEST_CACHE_MATRIX_20261206.md)。
- `results/` 保存局部验证、TP8配对、完整请求、源码快照哈希、阶段耗时、媒体校验和缓存审计的精简JSON。
- `SOURCE_PROVENANCE.json` 保存原始证据及打包文件SHA256，归档路径统一脱敏为部署路径。
- `tests/check_attention_v05.py`、`tests/check_native_attention.py`、`tests/check_native_tp8.py` 提供包内验证入口。

在已安装环境、八卡空闲时，可从仓库根目录运行以下包内检查；每次使用新的输出目录。
真实捕获QKV不随仓库提供，`check_attention_v05.py` 可选 `--capture /path/to/real-qkv.pt` 补充真实输入。

```bash
source env.sh
source scripts/enable-v05.sh
export PYTHONPATH="$PWD/compat:$PWD/tests:${PYTHONPATH}"
python tests/check_attention_v05.py --output-dir /experiment-data/v05-check-exact-001
python tests/check_native_attention.py --output-dir /experiment-data/v05-check-route-001
python tests/validate_linear_input.py --output-dir /experiment-data/v05-check-linear-001
python tests/validate_batch_flags.py --output-dir /experiment-data/v05-check-flags-001
torchrun --standalone --nnodes=1 --nproc-per-node=8 tests/check_native_tp8.py \
  --output-dir /experiment-data/v05-check-tp8-001
```
