# v0.8-full-tail-rc1（2026-12-25 UTC，候选预发布）

新增 `scripts/start-v08-sequential.sh`。八卡尾部保留两次完整 FP32 求和，融合通信缓冲区写回、门控和 SwiGLU，并扩大尾部输入准备窗口。提供独立的确定性和长序列开关。完整音视频的热态灯塔两轮分别为 478.29 秒、483.89 秒，首次和新长度仍会受编译影响。[实现、缓存和验收记录](optimizations/full-tail-v08/README.md)。

# v0.7-linear-prepare（2026-12-17，实验性预发布）

在v0.6.1累计实现上加入Linear输出后处理融合与Attention输入准备；默认入口为`scripts/start-v07-sequential.sh`，两项均可显式关闭。MLP候选不采用，主Attention核不变。保留所有旧标签与下载附件。[范围、验收及限制](optimizations/linear-prepare-20261217/README.md)。

# 版本演进

## v0.6.1-text-residency（2026-12-11，预发布）

在 v0.6 上增加 `scripts/start-v061-sequential.sh`：默认文本编码后卸载文本模型，DiT 与 VAE 解码器保持驻留；下一条自动恢复文本模型。`H3_PROB_STAGE_POLICY=full` 在新服务中选择全卸载/恢复策略。策略固定于启动，不按请求配置特化，未改算术、精度检查、Attention 或 VAE 算法。

原实验同一服务连续九条请求通过，其中两条候选为完整 768P、5 秒、8 步，耗时 628.189/624.148 秒；配对基线 658.563/633.560 秒。已有缓存且提示词已用过，启动另计，不宣称陌生请求或长期稳定性。最终发布目录入口另做连续请求验收，见[实现、验收与限制](optimizations/text-residency-20261211/README.md)。原标签和旧入口不覆盖。

补充正式代码完整八步验收：同一服务首次A842.070秒、同配置热态A637.729秒、全新33-token B805.387秒；保留磁盘缓存，无额外目标推理预热，启动375.118秒另计。每条均完整124帧和音频，八卡无OOM或分配重试，结束后释放八卡。这是首次/热态/新提示词序列，不是版本A/B或长期稳定性证明。[报告](optimizations/text-residency-20261211/full8-acceptance-20261211.md)。本次只更新验收资料和元数据，原标签及源码附件保留首次发布快照。

## v0.6-runtime-attention（2026-12-10，预发布）

在v0.5上加入首次准备三项、runtime movement/Cast/RoPE及QK前瞻/V预取/PV重叠、检查状态拆分、Query64。缓存请求805.465秒，新长度保留缓存请求974.148秒，全冷源码首次请求3201.721秒，启动均另计。入口`scripts/start-v06-single.sh`；保留v0.5及历史tag。[范围、证据和限制](optimizations/runtime-attention-20261210/README.md)。

# 部署版本演进

`main`维护唯一一套当前部署代码。每项优化在该代码上独立提交，已发布阶段用不可覆盖的Git标签保存；历史报告位于`docs/optimizations/`，不再提供需要手动拼装的另一套runtime。

| 标签 | 版本内容 | 获取后的运行方式 |
|---|---|---|
| `h3-prob-v0.1-baseline` | 原基础部署及已回收的完整8步证据；逐块BF16转换后cat | 按该标签README启动 |
| `h3-prob-bf16-experiment-20261202` | 上次只发布BF16写回实验资料的原提交，尚未集成 | 仅作历史审阅；其部署runtime仍是基础版 |
| `h3-prob-v0.2-bf16-direct-store` | 本次把GIL安全的BF16直接写回接入根`compat/`，支持环境变量回退 | 按当前根README启动 |
| `h3-prob-v0.3-native-attention` | 在v0.2上增加独立C100的QK/在线Softmax/PV融合，默认关闭，保留BF16写回 | 按根README显式设置`H3_PROB_NATIVE_ATTN=1` |
| `h3-prob-v0.4-conversion-layout` | 在v0.3上接入转换、布局、外围融合和最终Norm分块 | `source scripts/enable-v04.sh` 后配置单请求启动 |
| `h3-prob-v0.5-attention-kernel` | 精确行max、检查准备和两阶段广播改进；累积启用Linear输入展开及标志批量归约 | 根README第8.7节，`bash scripts/start-v05-single.sh` |
| `h3-prob-v0.6-runtime-attention` | 运行时外围、首次准备与 Query64 Attention | `bash scripts/start-v06-single.sh` |
| `h3-prob-v0.6.1-text-residency` | v0.6 累积优化＋文本模型阶段卸载/恢复、DiT 常驻、串行连续请求 | `bash scripts/start-v061-sequential.sh` |

基础版标签对应`2167a8101f267f96c720e71dedf2da25524e8312`；实验资料标签对应`00c0921beadafe02d9404799c36ff629a27ba780`。v0.2标签对应本次集成提交，不把之前的资料发布追认为已集成。

获取指定版本：

```bash
git clone --branch h3-prob-v0.2-bf16-direct-store --single-branch https://github.com/graden11/-.git h3-prob
```

比较版本：

```bash
git diff h3-prob-v0.1-baseline h3-prob-v0.2-bf16-direct-store -- compat/
```

已经部署v0.2时，设置`H3_PROB_ATTN_DIRECT_STORE=0`可在同一代码版本恢复原Cast/cat路径。这是运行时回退，不等同于切换到基础版：源码、文档及诊断字段仍属于v0.2。

## v0.2范围

- 原QK/PV矩阵乘、Softmax、mask、缩放及数值检查不变，只替换受保护FP16 Attention的输出整理。
- 根`compat/prob_attention.py`调用`prob_direct_output.py`及`bf16_direct_store/`，不依赖历史实验目录或其sys.path覆盖。
- 默认在支持的SoC103 BF16推理形状启用；关掉开关或不满足条件则保留旧路径。
- 核心转换内核和GIL释放队列来自本机已验证集成版本，构建产物写入忽略的`runtime/`目录。新进程首次形状仍可能编译和注册。
- 新QK/在线Softmax/PV融合、启动预热和连续请求权重恢复尚未接入本版本。

本次检查结果见[集成说明](optimizations/bf16-direct-store-20261202/README.md)。历史完整生成及性能报告明确保留其当时版本和测量范围，不能由单次打包更新变成新容器完整推理验收。

## v0.3范围

在v0.2同一套根运行代码上接入`compat/prob_native_attention.py`和`compat/native_attention/`。融合默认关闭；启用后在支持形状及验证过的mask语义下运行，不支持条件回退。原BF16写回、精度保护及单请求阶段卸载保留。

原实验已完成八卡真实首步和完整768P八步；包内导入与缓存目录调整后另做根入口及八rank复测。没有新建干净容器或重跑完整模型，也没有接入启动预热、改动框架补丁或增加连续请求权重恢复。

报告和精简结果见[v0.3说明](optimizations/native-attention-20261203/README.md)。历史对照的整单低16.35%和diffuse低34.11%存在跨机器、缓存和诊断配置差异，不代表融合的独立因果收益。

```bash
git clone --branch h3-prob-v0.3-native-attention --single-branch https://github.com/graden11/-.git h3-prob
git diff h3-prob-v0.2-bf16-direct-store h3-prob-v0.3-native-attention -- compat/
```

## v0.4 — 转换与布局优化（2026-12-04）

在 v0.3 native Attention 之上增加默认关闭的 Linear 输出转换、MLP/QK 布局复制、Norm 输入展开和最终 Norm 行分块；保留 v0.3 Attention 内核、BF16 直接写回、旧 tag 与回退路径。详细验收见 `docs/optimizations/conversion-layout-20261204/README.md`。

## v0.5 — Attention内核优化与缓存实测（2026-12-06）

在v0.4同一套部署代码上增加包内精确行max及最终检查/广播builder，原v0.3 builder和C++队列保留不变。
所有新路径仍显式启用，最终累积配置包含四项Attention改进、Linear输入展开和finite标志批量归约。
相同最终版本、768P、TP8、8步：已有对应缓存的木船/狐狸/火车分别929.940/966.754/949.703秒；
火车陌生规格首次1264.242秒，启动分别单列。完整媒体、实际内核覆盖和源码记录保留。
新规格首次成本、显存余量、连续请求生命周期及文本归约波动未在本版本解决。

报告与精简JSON证据见 `docs/optimizations/attention-kernel-20261205/`。
历史tag、release、报告和框架补丁不覆盖；默认仍可运行旧路径。完整实验数据与包内回归分别陈述。

```bash
git clone --branch h3-prob-v0.5-attention-kernel --single-branch https://github.com/graden11/-.git h3-prob
git diff h3-prob-v0.4-conversion-layout h3-prob-v0.5-attention-kernel -- compat/ scripts/
```
