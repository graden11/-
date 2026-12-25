# MiniMax-H3：Ascend910ProB 部署、适配与使用说明

## v0.8 RC1 · 八卡完整归约与尾部融合

在 8×Ascend910ProB（SoC103）上，MiniMax-H3 FL2VA 的 1344×768、124 帧、8 步完整音视频请求，热态灯塔两轮分别为 **478.29 秒和 483.89 秒**。计时从客户端提交至下载完成，服务启动另计。首次请求和新长度可能需要现场编译。两轮首次灯塔分别为 1274.50 秒和 665.63 秒。

已有 v0.7 部署环境可沿用框架补丁及虚拟环境。以下命令复现验收开关。每次启动使用新的绝对记录目录，连续请求共用同一服务。

```bash
cd /opt/h3-prob
export H3_PROB_VENV_PATH=/opt/.venv-h3-prob
export H3_RUN_DIR="/opt/h3-runs/v08-$(date +%Y%m%d-%H%M%S)"
H3_PROB_DETERMINISTIC=1 H3_PROB_LONG_ATTENTION=1 bash scripts/start-v08-sequential.sh
```

新入口默认开启尾部优化，保留两次完整 FP32 求和。设置 `H3_PROB_V08=0` 可回退到原尾部。确定性和长序列开关相互独立，默认均关闭。仅在启用确定性的条件下验证了逐字节重复性。运行期间保留 `runtime/` 下的缓存，切换机器或重建容器时需重新检查缓存是否可用。

[v0.8 开关、验证范围及分阶段实测](docs/optimizations/full-tail-v08/README.md) · [结构化数据](docs/optimizations/full-tail-v08/results.json) · [版本历史](docs/VERSION_HISTORY.md)

## v0.7 历史版本 · Linear 后处理融合与 Attention 输入准备

两项在新入口默认开启，MLP 候选不接入。8卡768P、5秒、完整8步连续验收：首次灯塔 **11分59.30秒**、热态灯塔 **8分59.08秒**、换提示词清晨红狐狸 **9分15.96秒**；服务启动 **4分54.10秒另计**。保留已有磁盘缓存，第三条不是历史未见长度，不代表全冷部署成绩。

```bash
cd /opt/h3-prob
export H3_PROB_VENV_PATH=/opt/.venv-h3-prob
export H3_RUN_DIR=/opt/h3-runs/v07-service-001
bash scripts/start-v07-sequential.sh
```

`H3_PROB_LINEAR_EPILOGUE=0` 或 `H3_PROB_ATTN_PREPARE_CORE=0` 分别恢复原路径；所有数值保护和不支持输入的回退保留。Linear其他规格完整成片重复性仍有待隔离，请按支持边界使用。

[v0.7实现、测量口径与限制](docs/optimizations/linear-prepare-20261217/README.md) · [三条完整八步报告](docs/optimizations/linear-prepare-20261217/sequential-full8.md) · [版本历史](docs/VERSION_HISTORY.md)。旧tag和Release保留；本版只更新累计部署代码、局部检查和文档，不上传视频或缓存。

下文 v0.6.1 及更早数据和启动命令属于历史版本说明；首次安装仍按后文环境、源码补丁和API步骤操作，已有环境使用上方v0.7入口。


**v0.6.1 预发布：文本模型阶段卸载、DiT 常驻与连续请求。** 在 v0.6 全部优化之上，新增连续请求入口；文本编码完成后仅卸载文本模型，DiT 与 VAE 解码器保持驻留，下一条请求自动恢复文本模型。[本次实现、测试及限制](docs/optimizations/text-residency-20261211/README.md) · [版本历史](docs/VERSION_HISTORY.md)。

**优化总账：** [从55分钟完整请求到v0.6.1：有效优化与未采用实验](docs/optimizations/OPTIMIZATION_REVIEW_AFTER_55MIN_20261210.md)。汇总9组已接入优化和22项未采用或保留实验，补充模型驻留、连续请求、策略实验、正式代码完整八步验收与支持边界。

正式 v0.6.1 完整八步验收（8×Ascend910ProB，原始910/C100/SoC103）：

| 条件 | 文本/s | 去噪/s | decode合计/s | 服务端总计/s |
| --- | ---: | ---: | ---: | ---: |
| A首次，49 token，新进程未做目标推理预热 | 24.701 | 698.412 | 113.688 | **842.070，14分02秒** |
| A热态，相同表单、同一服务下一条 | 5.086 | 606.280 | 22.375 | **637.729，10分38秒** |
| 全新B，33 token，仅替换提示词 | 87.237 | 690.322 | 21.923 | **805.387，13分25秒** |

同一新服务连续执行三条 1344×768、请求5秒、124帧、24fps、8卡8步、seed1101请求，使用发布提交 `22d97f5` 的未经修改运行代码和正式入口。保留正常磁盘编译缓存与已构建扩展，没有额外目标推理预热、过渡请求、重启或请求间清缓存；服务启动 **375.118秒另计**。这是首次/热态/新提示词验收，不是新旧版本性能A/B，也不是全空缓存首次部署。

本轮三条服务端生成均低于15分钟；启动不计入该判断。三条视频和音频完整性检查通过，八卡无OOM或分配重试。第二、第三条每卡AdaLN均命中408次、未命中0次；新B对应Attention对象实际编译29.016秒，已计入请求。[完整报告](docs/optimizations/text-residency-20261211/full8-acceptance-20261211.md) · [结构化结果](docs/optimizations/text-residency-20261211/full8-acceptance-20261211.json)。

首次A→热态A少204.341秒是同版本进程内准备与缓存状态变化；不能作为权重卸载的独立净收益。此前策略实验的628.189/624.148秒及配对差额仍保留在[实验记录](docs/optimizations/text-residency-20261211/experiment-results.json)，与本轮正式代码验收分开解释。单次序列不保证所有陌生提示词均在15分钟内。

已有环境启动最新版：

```bash
cd /opt/h3-prob
export H3_PROB_VENV_PATH=/opt/.venv-h3-prob
export H3_RUN_DIR=/opt/h3-runs/v061-service-001
bash scripts/start-v061-sequential.sh
```

`H3_RUN_DIR`必须是新的绝对目录，**每次启动服务创建一次，连续请求共用同一服务和该记录目录**。服务默认监听 `127.0.0.1:18089`；沿用后文 API 请求方式，等上一条完成后再提交下一条。模型默认 `/models/MiniMax-H3/FL2VA`，可用 `MODEL_DIR` 覆盖。保留 `runtime/` 和 CANN 编译缓存，换提示词时不要清空缓存。

默认 `H3_PROB_STAGE_POLICY=text`。如需解码前释放更多显存，在**启动新服务前**设置 `H3_PROB_STAGE_POLICY=full`，仍支持下一条请求恢复两类权重；没有运行中自动 OOM 回退。策略只在工作进程安装适配器时读取一次，不绑定提示词、token 数、分辨率、帧数或步数。当前验证范围为串行纯 T2VA；不宣称并发、任意大规格、长时间压测或所有新请求均在 15 分钟内。

原 `scripts/start-v06-single.sh` 及 v0.5 入口保持原行为，原 v0.6 标签与下载附件保留。[v0.6 原测试与安装说明](docs/optimizations/runtime-attention-20261210/README.md)。旧版的缓存请求 805.465 秒、新长度请求 974.148 秒和全冷源码首次请求 3201.721 秒属于不同实验条件，不能直接与上表相减。后文历史单请求限制适用于对应旧入口；最新版生命周期以本节及 v0.6.1 说明为准。

## 1. 项目介绍与适用范围

本仓库提供 **8×Ascend910ProB、运行时 SoC103、aarch64** 上运行 MiniMax-H3 FL2VA 纯文字生成音视频（T2VA）的部署补丁、兼容代码和启动脚本。910B/A2 方案仅作参考；本适配使用独立的 ProB 硬件识别与兼容路径。

基础镜像、Python 依赖、三个框架的固定版本源码及模型需要分别准备。本仓库不包含模型权重、框架源码压缩包、wheel、编译缓存、视频或原始实验日志。

**已有两类验证：**2026-11-27 的历史部署完整完成 1344×768、124 总帧、8 步 T2VA，请求状态为 `completed`，视频和音频均完整解码通过。2026-11-30 又在本机新建独立容器，按 GitHub 指导完成依赖与框架安装、源码校验、八卡识别、服务启动和同规格第 1/8 个去噪步后主动停服。新容器首步与历史完整生成是两次不同验证，详细证据见第 8 节。

**使用限制：**旧阶段释放入口面向单请求实验；v0.6.1 新入口支持串行连续请求。它不是全模型 FP16 或所有组件全程驻留显存方案，尚未验证并发和长期压测；完整范围见页首说明和第 8 节。

阅读导航：

- [2. 环境与组件版本](#2-环境与组件版本)
- [3. 目录结构与文件功能](#3-目录结构与文件功能)
- [4. 适配原理与功能开关](#4-适配原理与功能开关)
- [5. 环境安装与校验](#5-环境安装与校验)
- [6. 服务启动与停止](#6-服务启动与停止)
- [7. 请求示例与结果检查](#7-请求示例与结果检查)
- [8. 测试验证情况](#8-测试验证情况)
- [9. 已知限制与常见问题](#9-已知限制与常见问题)

首次部署按第 5 节顺序执行，再使用第 6.2 节已实测的诊断启动方式。第 3、4 节解释文件职责、加载方式和可选功能，不要求通过删除文件来关闭功能。

## 2. 环境与组件版本

| 组件 | 已验证版本或来源 | 提供方式 |
| --- | --- | --- |
| 硬件 | 8×Ascend910ProB，SoC103，约 32 GiB/卡，aarch64 | 宿主设备映射 |
| 基础镜像 | `quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12` | 容器镜像 |
| 容器系统 / Python | openEuler 24.03 LTS-SP3 / Python 3.12.13 | 镜像自带 |
| CANN / ATB | 9.1.0 / 9.1.0，ATB 组件 9.1.0.B150 | 镜像自带 |
| 宿主驱动 | 本机 26.1.0 | 宿主只读挂载，不通过 pip 安装 |
| PyTorch / torch_npu | 运行时 2.10.0+cpu / 2.10.0.post4 | 锁定依赖安装 |
| vLLM | 0.32.0，`5df63a7203cdb9328d824a27b682e77c7b9928be` | 固定源码 editable 安装 |
| vLLM-Omni | `5917730a4b02aedb44d374173cdc1b10484ccd52` | 固定源码、应用 Omni 补丁后安装 |
| vLLM-Ascend | `24487f4f48ee99cf45d86d1c504e645549b8c1ef` | 固定源码、应用 Ascend 补丁后安装 |
| 模型 | [MiniMaxAI/MiniMax-H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) 的原始 FL2VA 分区 | 宿主只读挂载 |

三个框架均需安装：vLLM 提供基础服务和并行层，Omni 提供扩散音视频流程，Ascend 提供 NPU 平台和通信适配。固定提交后再应用补丁，不以最新上游 `main` 代替。

`2.10.0+cpu` 是 torch 的实际版本字符串；能否使用 NPU 要结合 `torch_npu` 导入和设备检查判断，不能仅根据该后缀判断。保留原 BF16/FP32 模型权重，不先将模型整体转换为 FP16。

本机验证镜像 ID 为 `sha256:3139b0f7fc2dd61df9ba55227a87e37a239ba8882f84537fcbb43db8434e8799`，RepoDigest 为 `quay.io/ascend/cann@sha256:9bf9132fe27947555751bcc4c9d9742fd3c84d0afcffd0609233c5333fa767b9`。第 5.3 节给出记录当前镜像身份的方法；标签相同不自动证明内容相同。

## 3. 目录结构与文件功能

按 GitHub 文件列表的顺序介绍：文件夹优先，随后是根目录文件。逐文件说明统一维护在本 README。

```text
.
├── compat/
│   ├── bf16_expand/
│   ├── bf16_finite/
│   ├── bf16_io/
│   ├── modulation_fusion/
│   ├── native_attention/
│   │   ├── __init__.py
│   │   ├── build_native.py
│   │   ├── build_rowmax.py
│   │   ├── build_optimized.py
│   │   ├── native_operator.py
│   │   ├── optimized_operator.py
│   │   └── queued_native.cpp
│   ├── bf16_direct_store/
│   │   ├── __init__.py
│   │   ├── build_store.py
│   │   ├── direct_store.py
│   │   ├── queued_store.cpp
│   │   └── queued_store.py
│   ├── prob_attention.py
│   ├── prob_checks.py
│   ├── prob_direct_output.py
│   ├── prob_bf16_checks.py
│   ├── prob_denoise_timing.py
│   ├── prob_final_norm.py
│   ├── prob_layout_io.py
│   ├── prob_layout_paths.py
│   ├── prob_linear.py
│   ├── prob_linear_reference.py
│   ├── prob_native_attention.py
│   ├── prob_modulation.py
│   ├── prob_modulation_fusion.py
│   ├── prob_operator_ab.py
│   ├── prob_weight_metadata.py
│   ├── prob_t2va_idle_cpu.py
│   └── sitecustomize.py
├── docs/
│   ├── VERSION_HISTORY.md
│   └── optimizations/
│       ├── bf16-direct-store-20261202/
│       ├── native-attention-20261203/
│       ├── conversion-layout-20261204/
│       └── attention-kernel-20261205/
├── optimizations-768p/
│   ├── prob_stage_release.py
│   ├── sitecustomize.py
│   ├── start-recorded-single.sh
│   └── start-stage-release.sh
├── patches/
│   ├── ascend-working-tree.patch
│   └── omni-working-tree.patch
├── scripts/
│   ├── benchmark_baseline_tp8.py
│   ├── enable-v04.sh
│   ├── enable-v05.sh
│   ├── start-v05-single.sh
│   └── smoke_request.py
├── tests/
│   ├── check_bf16_direct_store.py
│   ├── check_bf16_tp8.py
│   ├── check_native_attention.py
│   ├── check_attention_v05.py
│   ├── check_native_tp8.py
│   ├── native_helpers.py
│   ├── validate_batch_flags.py
│   ├── validate_chain.py
│   ├── validate_final_norm.py
│   ├── validate_gate.py
│   ├── validate_integration.py
│   ├── validate_io.py
│   ├── validate_linear_input.py
│   ├── validate_paths.py
│   └── probe_queue_lifecycle.py
├── .gitignore
├── env.sh
├── MANIFEST.json
├── README.md
├── requirements.lock.txt
├── SHA256SUMS
└── verify_sources.py
```

### 3.1 compat/：运行时兼容与计算适配

这里的代码不直接写进框架源码，通过 Python 启动时加载，接入框架执行过程。

| 文件 | 解读 |
| --- | --- |
| `prob_attention.py` | Attention 适配主体。SoC103 上使用分块计算，Query 每块128；开启FP16后，对Q/K/V做二次幂缩放，QK、PV使用FP16矩阵乘，softmax和缩放恢复使用FP32。v0.2在满足保护和形状条件时，直接写入预分配BF16输出；关闭开关则逐块转换后cat。 |
| `prob_direct_output.py` | BF16写回路由、形状/设备缓存及目标块定位，不依赖历史实验目录。 |
| `bf16_direct_store/` | FP32→BF16整数RNE TIK内核、动态构建/注册及GIL安全的任务队列桥接。Tensor捕获和recordStream保留，生成内容写入`runtime/`。 |
| `native_attention/` | v0.6另加入`build_query64.py`，启用时缓存位于`runtime/query64-attention/`。SoC103独立QK/在线Softmax/PV TIK融合及队列桥接。保留 `build_native.py` 与原运行时；v0.5 增加精确行max和最终检查/广播内核及包内运行时，默认缓存分别位于 `runtime/native-attention/`、`runtime/optimized-attention/`。 |
| `prob_native_attention.py` | 默认关闭的SDPA入口路由，逐次核验前缀mask；不支持的dtype、形状、causal/GQA等条件回退。 |
| `prob_checks.py` | 数值保护。检查 NaN、Inf、FP16 范围及饱和边界，发现异常时报错。 |
| `bf16_expand/`、`bf16_finite/`、`bf16_io/` | 精确BF16输入展开、指数位有限值检查、FP32输出RNE舍入和带stride原始位复制；不满足条件时回退。 |
| `modulation_fusion/`、`prob_modulation_fusion.py` | 三段门控/残差及Norm仿射融合，保留原归约和BF16中间舍入。 |
| `prob_layout_io.py`、`prob_layout_paths.py` | Linear转换及MLP、Q/K、RoPE布局接入和开关。 |
| `prob_final_norm.py` | 最终输出头Norm按行分块，缓解高显存压力下的工作区申请重试。 |
| `prob_denoise_timing.py` | 耗时统计。包装 DiT 各层，记录 QKV、Attention、输出投影、MLP、整层等同步耗时。测量本身会增加同步开销，嵌套计时不能直接相加。 |
| `prob_linear.py` | Linear 的选择性 FP16 适配。包装 vLLM 的 `UnquantizedLinearMethod.apply`，只处理选定的 H3 QKV、Attention 输出、MLP up/gate、MLP down。保留 BF16 权重，计算时缩放并转 FP16，再恢复输出。 |
| `prob_linear_reference.py` | 精度抽样检查。抽取真实输入的首尾行，在 CPU 上执行 FP32 参考计算，与适配路径比较误差。抽样验证不代表完整视频质量验证。 |
| `prob_t2va_idle_cpu.py` | 闲置组件显存管理。将纯文字 T2VA 不使用的视觉塔、视频和音频编码组件留在 CPU。若请求实际调用这些组件，会明确报错，不能直接用于有参考媒体的任务。 |
| `sitecustomize.py` | 上述适配的加载入口。还处理 SoC103 的 SwiGLU 算子回退、`nan_to_num` 经 CPU 执行，以及缓存释放接口路由。部分功能由环境变量控制。 |

关键计算文件是 `prob_attention.py` 和 `prob_linear.py`；`sitecustomize.py` 负责加载它们。

`prob_linear.py` 只在 SoC103、输入和权重为 BF16、未量化 Linear、层名称匹配且对应开关开启时使用适配计算。其他情况继续调用原方法。因此，vLLM 没有源码补丁，但运行时方法确实会被选择性包装。

`sitecustomize.py` 中的额外兼容处理：

- SwiGLU：使用拆分、SiLU、乘法组合，绕过本机不支持的算子。
- `nan_to_num`：SoC103 NPU 张量经 CPU 执行后传回，保证功能可用，但有传输代价。
- `empty_cache`：将通用 accelerator 接口路由到 NPU 的缓存释放接口。

### 3.2 optimizations-768p/：阶段显存释放与启动方式

| 文件 | 解读 |
| --- | --- |
| `prob_stage_release.py` | 去噪结束、VAE 解码前，将 DiT 和文本模型移至 CPU，再清理 NPU 缓存，为解码腾显存，并记录释放前后的显存。 |
| `sitecustomize.py` | 先加载 `compat/sitecustomize.py`，再安装阶段释放适配。它是这一启动方式的入口。 |
| `start-recorded-single.sh` | 带诊断记录的启动脚本。配置输出目录，开启闲置组件 CPU 放置、去噪计时、数值诊断和精度抽样，然后调用下一个脚本。 |
| `start-stage-release.sh` | 实际服务启动脚本。加载环境，开启 Attention 和四类 Linear 的 FP16 路径及检查，设置 TP8、USP1、文本编码器 TP8、VAE 分块等参数，然后启动 vLLM-Omni 服务。 |

旧 `prob_stage_release.py` 没有实现下一条请求前自动恢复 DiT，因此旧启动方式按“每个服务进程处理一条请求”的实验方式使用。带诊断的启动脚本还会增加同步、CPU 参考计算和记录开销。

### 3.3 patches/：修改框架已有源码的补丁

这两个 `.patch` 在仓库里是独立文件；部署时应用它们，会修改固定版本框架中的已有文件。补丁内部没有新增框架文件。

<details>
<summary>ascend-working-tree.patch：展开 7 个框架文件的改动说明</summary>

修改 vLLM-Ascend 的 7 个已有文件：

| 框架内文件 | 作用 |
| --- | --- |
| `pyproject.toml` | 构建依赖固定到已验证的 `torch-npu 2.10.0.post4`，移除强制 Triton-Ascend 依赖。 |
| `requirements.txt` | 同步调整运行依赖。 |
| `tests/ut/device/test_device_config.py` | 增加 ProB 名称及 SoC103 识别测试。 |
| `vllm_ascend/device/hardware.py` | 新增独立的 `PROB` 类型，识别 `Ascend910ProB` 和编号 `103`。 |
| `vllm_ascend/device/hardware_profile.py` | 建立 ProB 兼容配置，避免沿用 A2/A3 算子能力假设。 |
| `vllm_ascend/distributed/device_communicators/npu_communicator.py` | BF16 all-reduce 转 FP32 通信，再写回 BF16，供张量并行 Linear 使用。 |
| `vllm_ascend/utils.py` | ProB 跳过不适用的全局和 worker 补丁加载。 |

识别设备和建立兼容配置，不代表本机已支持 vLLM 的全部模型、执行模式及 A2/A3 自定义算子。这是服务于当前 H3 扩散部署的配置。

</details>

<details>
<summary>omni-working-tree.patch：展开 9 个框架文件的改动说明</summary>

修改 vLLM-Omni 的 9 个已有文件：

| 框架内文件 | 作用 |
| --- | --- |
| `tests/diffusion/layers/test_norm.py` | 验证 ProB 的 residual RMSNorm 回退及输出契约。 |
| `tests/diffusion/models/minimax_h3/test_minimax_h3_modulation.py` | 验证分块调制计算，包括空输入、非连续输入和尾块。 |
| `tests/diffusion/models/minimax_h3/test_minimax_h3_step_execution.py` | 验证 timestep 填充跳过空索引后结果正确。 |
| `vllm_omni/diffusion/distributed/group_coordinator.py` | Omni 通信层增加 BF16 SUM 经 FP32 归约的回退，并保持原地写回契约。 |
| `vllm_omni/diffusion/layers/indexed_modulation.py` | 为调制、门控残差、RMSNorm 等增加 SoC103 的 FP32 分块实现，每块 512 行；每一行仍沿完整隐藏维度做归约。 |
| `vllm_omni/diffusion/layers/norm.py` | 带 residual 的 RMSNorm 避开本机不支持的融合算子，调用 native 实现。 |
| `vllm_omni/diffusion/models/minimax_h3/denoise_loop.py` | 跳过空条件位置的 timestep 写入，避免 `IndexPutV2` 错误。 |
| `vllm_omni/diffusion/models/minimax_h3/minimax_h3_transformer.py` | 跳过空模态位置的 `index_add_`，避免 `InplaceIndexAdd` 错误。 |
| `vllm_omni/diffusion/worker/diffusion_model_runner.py` | 打印完整异常栈后重新抛出，方便定位 OOM 等问题，不改变错误为成功结果。 |

</details>

两处通信回退分别覆盖 Omni 自己的通信层和 Ascend 提供给 vLLM 使用的通信层。

调制部分使用普通 PyTorch 算子组合，没有新增底层融合算子。异常打印属于诊断辅助，不属于计算优化。

补丁对应以下固定提交，与第 2 节一致：

- vLLM：0.32.0，`5df63a7203cdb9328d824a27b682e77c7b9928be`。
- vLLM-Omni：`5917730a4b02aedb44d374173cdc1b10484ccd52`。
- vLLM-Ascend：`24487f4f48ee99cf45d86d1c504e645549b8c1ef`。

安装时先获取这些固定提交，再应用补丁；不要把补丁直接应用到其他分支或较新版本的框架源码。

### 3.4 scripts/：请求与结果记录

| 文件 | 解读 |
| --- | --- |
| `benchmark_baseline_tp8.py` | 基准请求客户端，向已启动的服务发送请求、轮询任务并记录结果。它本身不创建八卡服务。 |
| `smoke_request.py` | 冒烟验证客户端，用于检查服务是否接受请求并推进生成流程。 |

### 3.5 根目录文件：安装、版本及校验入口

| 文件 | 解读 |
| --- | --- |
| `.gitignore` | 排除日志、缓存等生成内容，避免误提交。 |
| `env.sh` | 加载 CANN、ATB、虚拟环境，设置 `PYTHONPATH`，使兼容代码在 Python 启动时加载。 |
| `MANIFEST.json` | 记录框架基线提交，以及选定源码和运行文件的 SHA256，属于版本身份清单。 |
| `README.md` | 完整部署说明：镜像、容器创建、依赖和框架安装、补丁应用、源码校验、启动、请求及验证边界。 |
| `requirements.lock.txt` | 固定 Python 依赖版本，减少重装时的版本漂移。 |
| `SHA256SUMS` | 校验部署包文件是否完整、是否被修改。 |
| `verify_sources.py` | 按 `MANIFEST.json` 检查安装后的选定源码和兼容文件；不验证依赖兼容性或推理正确性。 |

表中的三个测试文件用于回归验证；本次文档更新没有重新运行完整框架测试集。源码校验、依赖检查和推理验收的区别见第 8 节。

`tests/`为当前部署的BF16写回数值、异步生命周期及八rank/HCCL检查。`docs/optimizations/`只保存说明和结果，运行时代码只维护在根`compat/`；旧实验源码快照通过历史标签获取。`runtime/`为首次使用时生成的内核和扩展缓存，不进入Git或校验包。

## 4. 适配原理与功能开关

### 4.1 安装补丁与运行时加载的区别

```text
安装时：固定框架源码 → 应用 patches/ 中的补丁 → editable 安装

启动时：启动脚本 → env.sh → PYTHONPATH → sitecustomize.py
                                             ↓
                                  加载或包装选定运行方法
```

`env.sh` 将 `compat/` 加入 Python 路径；阶段释放启动器把 `optimizations-768p/` 放在更前面，所以后者的 `sitecustomize.py` 先加载基础适配，再安装阶段释放。派生 worker 继承此环境。

vLLM 没有源码补丁，但 `prob_linear.py` 会包装其 `UnquantizedLinearMethod.apply`；Omni 和 Ascend 则同时涉及源码补丁及运行时适配。不要只复制某个 `.py` 文件而省略加载入口。

开关通常在模块导入时读取，需在服务启动前设置并重启服务才能改变。运行中的进程不会因另一个终端执行 `unset` 而改变。

### 4.2 精度策略

服务参数 `--dtype float16` 不会覆盖 H3 内部所有显式 dtype。当前部署保留 BF16/FP32 权重和模型接口：

| 位置 | 本版本的处理 |
| --- | --- |
| 模型加载和多数隐藏状态接口 | 保留模型内部的 BF16/FP32 设置 |
| Attention 的 QK / PV | 满足 BF16 输入和开关条件时，二次幂缩放后使用 FP16 矩阵乘 |
| DiT QKV、输出投影、MLP up/down | 只对选定层临时转换为受保护的 FP16 计算；注册权重仍是 BF16 |
| softmax、缩放恢复、调制及归一化的相关兼容计算 | 保留必要的 FP32 |
| BF16 通信回退 | FP32 HCCL 求和后写回 BF16 |

缩放保护避免直接将超出 FP16 表示范围的数据转成 Inf；范围检查、CPU FP32 抽样参考分别检测不同问题。保留缩放不意味着与完整 FP32 或原模型输出质量等价。

### 4.3 功能分类

| 分类 | 内容 | 使用方式与限制 |
| --- | --- | --- |
| 必需兼容 | ProB 识别、BF16 通信回退、空索引保护、RMSNorm/SwiGLU/SDPA 等兼容 | 来自补丁或基础加载入口，不是计时开关 |
| 计算优化 | 选择性 FP16 Attention、QKV、输出投影、MLP | 验证启动器显式开启，不能概括为全模型 FP16 |
| 数值保护 | 缩放、NaN/Inf 和 FP16 边界检查 | 验证启动器开启；关闭诊断不等于关闭这些保护 |
| 显存策略 | 闲置 encoder 留 CPU；v0.6.1 默认文本编码后释放 text、保留 DiT | 新入口支持串行 T2VA；旧入口仍在解码前释放 DiT/text |
| 可选诊断 | 去噪计时、数值诊断日志、CPU FP32 抽样参考 | 有同步、传输和 CPU 计算开销；已实测入口会开启 |

### 4.4 主要开关与启动器的最终设置

下表“默认”指模块本身；“验收启动器”指 `start-recorded-single.sh` 调用 `start-stage-release.sh` 后的结果。

| 功能 | 环境变量 | 模块默认 | 验收启动器 |
| --- | --- | --- | --- |
| Attention FP16 | `H3_PROB_ATTN_FP16` | `0` | 设置为 `1` |
| Attention 数值检查 | `H3_PROB_ATTN_FP16_CHECK` | `0` | 设置为 `1` |
| BF16直接写回 | `H3_PROB_ATTN_DIRECT_STORE` | `1`，只在受保护FP16及支持形状启用 | 不覆盖用户设置；设`0`恢复旧Cast/cat |
| 完整Attention融合 | `H3_PROB_NATIVE_ATTN` | `0` | 不覆盖用户设置；设`1`显式启用支持路径 |
| 融合局部参考抽样 | `H3_PROB_NATIVE_VALIDATE` | `0` | 可选；开启会增加实际推理工作和计时 |
| QKV FP16 | `H3_PROB_QKV_FP16` | `0` | 设置为 `1` |
| MLP up/gate FP16 | `H3_PROB_MLP_UP_FP16` | `0` | 设置为 `1` |
| MLP down FP16 | `H3_PROB_MLP_DOWN_FP16` | `0` | 设置为 `1` |
| Attention 输出投影 FP16 | `H3_PROB_ATTN_OUT_FP16` | `0` | 设置为 `1` |
| 四类投影的数值检查 | `H3_PROB_QKV_FP16_CHECK`、`H3_PROB_MLP_UP_FP16_CHECK`、`H3_PROB_MLP_DOWN_FP16_CHECK`、`H3_PROB_ATTN_OUT_FP16_CHECK` | `1` | 均设置为 `1` |
| 去噪计时 | `H3_PROB_DENOISE_TIMING_DIR` | 不设置则关闭 | 设置日志目录 |
| Attention 数值日志 | `H3_PROB_ATTN_DIAGNOSTICS_DIR` | 不设置则关闭 | 设置日志目录 |
| 四类投影数值日志 | `H3_PROB_QKV_DIAGNOSTICS_DIR`、`H3_PROB_MLP_UP_DIAGNOSTICS_DIR`、`H3_PROB_MLP_DOWN_DIAGNOSTICS_DIR`、`H3_PROB_ATTN_OUT_DIAGNOSTICS_DIR` | 不设置则关闭 | 均设置日志目录 |
| CPU 精度抽样参考 | `H3_PROB_MLP_UP_REFERENCE_DIR`、`H3_PROB_MLP_DOWN_REFERENCE_DIR`、`H3_PROB_ATTN_OUT_REFERENCE_DIR` | 不设置则关闭 | 均设置日志目录 |
| 纯 T2VA 闲置组件 CPU 放置 | `H3_PROB_T2VA_IDLE_CPU` | `0` | 设置为 `1`，并提供 `H3_PROB_T2VA_IDLE_DIAGNOSTICS_DIR` |
| 解码前释放与记录 | `H3_PROB_STAGE_RELEASE_DIR` | 由阶段释放入口安装 | 设置目录；没有单独的 `0/1` 关闭开关 |
| 额外调制实验 | `H3_PROB_MODULATION_FP32_GATHER` | `0` | 显式设为 `0`；所需实验模块未打包，不能开启 |

阶段释放入口的 import loader 还会调用闲置组件适配，因此仅把 `H3_PROB_T2VA_IDLE_CPU` 改成 `0`，不能视为在这条入口中禁用了该显存策略。不要据此宣称所有组件显存常驻。

CPU 精度参考只在卡 0 的第 0、25、49 层抽取首尾共八行。MLP down 和 Attention 输出投影使用独立的已采样标记；MLP up 的重复抑制依赖对应诊断标记，所以只关闭日志、保留 MLP up 参考时，可能重复运行参考计算。常规运行应成组关闭不需要的诊断，见第 6.4 节。

### 4.5 不要通过删文件关闭功能

- 删除 `prob_denoise_timing.py` 但保留计时目录变量，会触发模块导入错误，可能中断后续适配加载。
- 删除 `prob_linear_reference.py` 但保留参考目录变量，会在符合抽样条件的层运行时导入失败，使请求报错。
- 两者均属于校验清单；删文件还会使仓库完整性或运行文件校验失败。
- 禁用功能应清除对应开关并重启，而不是删模块。FP16 数值保护 `prob_checks.py` 与计时、CPU 参考是独立功能。

## 5. 环境安装与校验

以下命令保留自已经执行过的新容器部署流程。依次执行；除本节标明的宿主机步骤外，都在容器内执行。每步检查成功后再继续，不复用旧 venv 或已修改源码。需要能访问 GitHub 和依赖镜像。

### 5.1 执行位置与目录约定

| 位置 | 示例路径 | 用途 |
| --- | --- | --- |
| 宿主机 | `/models/MiniMax-H3` | 模型来源，只读挂载 |
| 宿主机 | `/data/h3-prob` | 日志与结果，创建容器前可改 |
| 容器内 | `/models/MiniMax-H3/FL2VA` | 服务和请求客户端使用的模型路径 |
| 容器内 | `/experiment-data` | 对应上面的宿主日志目录 |
| 容器内 | `/opt/h3-prob` | 本仓库、框架源码及兼容代码 |
| 容器内 | `/opt/.venv-h3-prob` | 独立 Python 虚拟环境 |

以下命令均为 Linux bash。标注“宿主机”的命令在 Docker 所在机器执行；进入容器之后的安装命令在容器内执行。每段按顺序执行，检查成功再继续。新终端需要重新设置变量并激活环境。

项目及 venv 保存在容器可写层，日志写入宿主挂载目录。停止或启动容器会保留安装，**删除容器会丢失未另行备份的项目和 venv**。已有 venv 及 editable 安装引用安装时的路径，不要直接搬目录。

### 5.2 宿主机：名称、设备、模型与日志目录

宿主机执行；可以修改下面三个变量，保持后续命令一致：

```bash
export H3_CONTAINER_NAME=h3-prob-clean
export H3_MODEL_HOST_DIR=/models/MiniMax-H3
export H3_EXPERIMENT_HOST_DIR=/data/h3-prob
mkdir -p "$H3_EXPERIMENT_HOST_DIR"
```

确认同名容器尚不存在。若已存在，先检查，不要重复创建或删除原容器：

```bash
docker ps -a --filter "name=$H3_CONTAINER_NAME"
docker version
uname -m
```

检查设备、挂载源和模型。以下检查在独立 bash 中执行，失败会返回非零状态；失败时先修正实际路径，不继续创建容器：

```bash
bash -e <<'CHECK_HOST'
test "$(uname -m)" = aarch64
for dev in /dev/davinci{0..7} /dev/davinci_manager /dev/devmm_svm /dev/hisi_hdc; do
  test -e "$dev"
done
test -d /usr/local/Ascend/driver
test -d /usr/local/dcmi
test -f /usr/local/sbin/npu-smi
test -f /etc/ascend_install.info
test -f "$H3_MODEL_HOST_DIR/FL2VA/model_index.json"
test -d "$H3_EXPERIMENT_HOST_DIR"
printf '%s\n' 'Host paths and devices: OK'
CHECK_HOST
```

模型还应包含后文列出的组件和相应权重；只有 `model_index.json` 并不代表模型完整。基础驱动与 Docker 的安装属于宿主准备，本文不修改宿主系统。

### 5.3 宿主机：准备并记录镜像

若本机已经有指定镜像，直接检查并使用；缺少时再拉取：

```bash
docker image inspect quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12
```

需要拉取时执行：

```bash
docker pull quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12
```

建议保存本次实际使用的镜像身份，便于以后核对同一标签是否变化：

```bash
docker image inspect quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12 \
  --format 'image={{.Id}} digests={{json .RepoDigests}}' \
  > "$H3_EXPERIMENT_HOST_DIR/image-identity.txt"
cat "$H3_EXPERIMENT_HOST_DIR/image-identity.txt"
```

### 5.4 宿主机：创建并进入容器

以下命令根据原容器实际配置整理，并已用于新容器安装验证；它不是从历史中找回的原始命令。镜像、设备、驱动和模型挂载与原 `h3-cann` 一致，日志挂载及 `/opt` 工作目录用于新部署。

```bash
docker run -d --name "$H3_CONTAINER_NAME" \
  --network host --ipc host --privileged \
  --device /dev/davinci0 --device /dev/davinci1 \
  --device /dev/davinci2 --device /dev/davinci3 \
  --device /dev/davinci4 --device /dev/davinci5 \
  --device /dev/davinci6 --device /dev/davinci7 \
  --device /dev/davinci_manager \
  --device /dev/devmm_svm --device /dev/hisi_hdc \
  -v /usr/local/Ascend/driver:/usr/local/Ascend/driver:ro \
  -v /usr/local/dcmi:/usr/local/dcmi:ro \
  -v /usr/local/sbin/npu-smi:/usr/local/bin/npu-smi:ro \
  -v /etc/ascend_install.info:/etc/ascend_install.info:ro \
  -v "$H3_MODEL_HOST_DIR:/models/MiniMax-H3:ro" \
  -v "$H3_EXPERIMENT_HOST_DIR:/experiment-data" \
  -w /opt --entrypoint bash \
  quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12 \
  -lc 'exec sleep infinity'
```

预期输出容器 ID，状态为 `running`。宿主机保存实际配置，然后进入容器：

```bash
docker inspect "$H3_CONTAINER_NAME" > "$H3_EXPERIMENT_HOST_DIR/container-inspect.json"
docker inspect "$H3_CONTAINER_NAME" --format '{{.State.Status}}'
docker exec -it "$H3_CONTAINER_NAME" bash
```

### 5.5 容器内：预检

```bash
uname -m
cat /etc/os-release
/usr/local/python3.12.13/bin/python3 --version
npu-smi info
cat /usr/local/Ascend/driver/version.info
ls -ld /models/MiniMax-H3/FL2VA /experiment-data
```

本次预期为 aarch64、openEuler 24.03 LTS-SP3、Python 3.12.13，`npu-smi` 显示八张 910ProB。宿主系统和容器系统是两回事；本次宿主为 openEuler 22.03，容器系统来自基础镜像。

### 5.6 容器内：获取部署包并校验

`/opt/h3-prob` 必须尚不存在。若已有安装，先确认其用途，避免在原目录上覆盖或重复打补丁。

```bash
mkdir -p /opt
git clone --depth 1 --branch main --single-branch \
  https://github.com/graden11/-.git /opt/h3-prob
cd /opt/h3-prob
git rev-parse HEAD | tee /experiment-data/h3-prob-repository-commit.txt
sha256sum -c SHA256SUMS
```

预期所有文件显示 `OK`。`main` 后续可能更新，保存提交号用于记录实际安装来源。本次整理以 GitHub main 的源码目录为安装入口。历史 Release 附件有各自的 README 和校验清单，不与 main 的文件交叉覆盖；本次文档更新不替换历史 Release 附件。仓库不提供基础框架源码、依赖 wheel 或模型。

### 5.7 容器内：创建独立虚拟环境

```bash
source /usr/local/Ascend/ascend-toolkit/set_env.sh
source /usr/local/Ascend/nnal/atb/set_env.sh
/usr/local/python3.12.13/bin/python3 -m venv /opt/.venv-h3-prob
source /opt/.venv-h3-prob/bin/activate
command -v python
python --version
```

创建前确认 `/opt/.venv-h3-prob` 不存在；不要在旧 venv 中重新执行这一段。激活后 `command -v python` 应为 `/opt/.venv-h3-prob/bin/python`。CANN 的 Python 组件及共享库由 `set_env.sh` 提供，不从历史 `selfgz` 临时目录安装。

### 5.8 容器内：安装锁定依赖

```bash
cd /opt/h3-prob
python -m pip install \
  --index-url https://mirrors.huaweicloud.com/repository/pypi/simple \
  pip==26.3
python -m pip install --no-deps \
  --index-url https://mirrors.huaweicloud.com/repository/pypi/simple \
  -r requirements.lock.txt
python -m pip freeze > /experiment-data/h3-prob-dependencies.txt
```

锁定清单是当时 venv 的完整快照，不是最小依赖集合；`--no-deps` 用于按清单固定版本，不会自动解决清单之外的依赖。部分 ARM64 包需要从源码构建，本次 `arctic_inference` 和 `openai-whisper` 均完成构建。出现下载失败、缺少版本或构建失败时，保存完整报错，不自行删包、换源或升级依赖后继续。

### 5.9 容器内：获取固定框架源码

保持 venv 激活，工作目录为 `/opt/h3-prob`，下面三个目标目录都应尚不存在：

```bash
cd /opt/h3-prob
mkdir -p src
git clone https://github.com/vllm-project/vllm.git src/vllm-0.32.0
git -C src/vllm-0.32.0 checkout --detach 5df63a7203cdb9328d824a27b682e77c7b9928be
git clone https://github.com/vllm-project/vllm-omni.git src/vllm-omni
git -C src/vllm-omni checkout --detach 5917730a4b02aedb44d374173cdc1b10484ccd52
git clone https://github.com/vllm-project/vllm-ascend.git src/vllm-ascend
git -C src/vllm-ascend checkout --detach 24487f4f48ee99cf45d86d1c504e645549b8c1ef
```

核对提交，输出应依次为上面三个完整提交号：

```bash
git -C src/vllm-0.32.0 rev-parse HEAD
git -C src/vllm-omni rev-parse HEAD
git -C src/vllm-ascend rev-parse HEAD
```

若 clone 中断，先检查网络和下载现场。恢复下载或重试时仍使用相同 URL 和提交，不从其他机器的修改版目录代替上游源码。

### 5.10 容器内：检查并应用补丁

```bash
cd /opt/h3-prob
git -C src/vllm-omni apply --check "$PWD/patches/omni-working-tree.patch"
git -C src/vllm-omni apply "$PWD/patches/omni-working-tree.patch"
git -C src/vllm-ascend apply --check "$PWD/patches/ascend-working-tree.patch"
git -C src/vllm-ascend apply "$PWD/patches/ascend-working-tree.patch"
python verify_sources.py
```

补丁只对指定提交的干净源码应用一次。`apply --check` 失败时停止，不加 `--reject` 或强行合并。身份检查预期 `checked: 30`、`mismatches: []`。它检查指定源码和适配文件，不代表依赖或推理质量检查。

两份补丁分别修改 Omni 和 Ascend；没有 vLLM 源码补丁。局部 FP16 兼容层已包含在本仓库，不需要额外整合包、增量迁移脚本或没有打包的候选模块。

### 5.11 容器内：依次安装三个框架

保持工作目录 `/opt/h3-prob`、venv 已激活，依次执行；每条都应以 `Successfully installed` 结束：

```bash
VLLM_TARGET_DEVICE=empty \
VLLM_VERSION_OVERRIDE=0.32.0 \
VLLM_REQUIRE_RUST_FRONTEND=0 \
python -m pip install --no-deps --no-build-isolation -e src/vllm-0.32.0
```

```bash
VLLM_OMNI_TARGET_DEVICE=npu \
VLLM_OMNI_VERSION_OVERRIDE=0.32.0+npu \
python -m pip install --no-deps --no-build-isolation -e src/vllm-omni
```

```bash
COMPILE_CUSTOM_KERNELS=0 \
SETUPTOOLS_SCM_PRETEND_VERSION=0.32.0rc2.dev0+g24487f4f4.d20261119 \
python -m pip install --no-deps --no-build-isolation -e src/vllm-ascend
```

`empty` 表示此次不构建 vLLM 的 CUDA/CPU 推理内核，NPU 执行由 `torch_npu` 和 Ascend 平台提供。`COMPILE_CUSTOM_KERNELS=0` 对应本次安装配置，不代表没有算子执行，也不代表首次推理无需 CANN 编译。`-e` 是 editable 安装，后续必须保留源码目录及其路径。不要把 SoC103 改报为 A2 来绕过识别。

### 5.12 容器内：激活、检查版本和八卡识别

```bash
cd /opt/h3-prob
source env.sh
command -v python
command -v vllm
python -m pip show torch torch-npu vllm vllm-omni vllm-ascend
python verify_sources.py
python -c 'import torch,torch_npu; print(torch.__version__,torch_npu.__version__); print(torch.npu.get_soc_version(),torch.npu.device_count())'
```

`env.sh` 加载 CANN、ATB、venv，设置 multiprocessing 的 `spawn` 方式，并把本仓库 `compat/` 加到 `PYTHONPATH`。不要只激活 venv 后绕过它启动服务。

本次包版本预期：torch 2.10.0、torch_npu 2.10.0.post4、vLLM 0.32.0、Omni 0.32.0+npu、Ascend 0.32.0rc2.dev0+g24487f4f4.d20261119。设备命令预期输出 `2.10.0+cpu 2.10.0.post4` 和 `103 8`。

### 5.13 容器内：记录依赖检查结果

```bash
pip_check_status=0
python -m pip check > /experiment-data/pip-check.txt 2>&1 || pip_check_status=$?
cat /experiment-data/pip-check.txt
printf 'pip check exit=%s\n' "$pip_check_status"
```

实际新容器与原 `h3-cann` 的检查输出逐行一致，退出码均为 1，具体如下。它们不是“全部依赖通过”，也不能笼统归因于 CANN 运算不兼容。

| 引入组件 | 本次实际问题 | 来源与影响边界 |
| --- | --- | --- |
| 镜像 affinity-sched 26.1.0 | 缺少 argparse 分发包 | 位于 CANN Python 路径；标准库可导入 argparse 不等于满足该分发依赖声明 |
| 镜像 mindstudio-kpp 26.1.0 | 缺少 plotly | 镜像性能工具依赖，相关工具功能未在本次部署中验收 |
| 镜像 ms-service-profiler 26.0.0 | 缺少 matplotlib、msguard、openpyxl | 同上，不代表所有 profiler 功能可用 |
| 镜像 ms-service-profiler 26.0.0 | 要求 pandas~=2.2，venv 锁定为 3.1.1 | 镜像工具与项目依赖快照的版本声明冲突 |
| 镜像 ms-service-profiler 26.0.0 | 要求 OTLP proto grpc/http exporter 1.33.1，venv 为 1.45.2 | 同上，两个 exporter 各报告一项 |
| vLLM-Ascend | 缺少 memfabric-hybrid、memcache-hybrid，要求均为 1.3.0 | Ascend 通用依赖；该 KV 传输功能未验证，当前 T2VA 首步实际可运行 |

CANN 的 `set_env.sh` 把镜像自带工具加入 Python 路径，因此独立 venv 的 `pip check` 也能看到这些声明。表中的已有问题应明确记录；遇到新增输出先定位引入者、双方版本和触发功能，再决定处理。不要为消除退出码而自行降级 pandas/OpenTelemetry 或静默补装组件。

Ascend 原声明的 torch_npu post7 和 Triton-Ascend 强依赖由本仓库补丁调整为记录的 post4、移除 Triton 强依赖；这是复现当前路径所用的依赖声明，不是 post7 必然失败的证明。

### 5.14 容器内：确认模型组件

容器内应有以下结构，并包含各目录所需的权重及配置：

```text
/models/MiniMax-H3/FL2VA/
  model_index.json
  transformer/
  text_encoder/
  tokenizer/
  processor/
  video_vae/
  audio_vae/
```

模型由宿主只读挂载，服务端和仓库客户端均使用该容器内路径。历史模型的完整 revision 和全部权重哈希没有记录，因此仅有同名模型不能证明逐字节一致。若自行下载，应另记 revision；不要转换原模型张量来代替当前配置。

至此完成环境部署。后续是服务启动和可选请求验证。

## 6. 服务启动与停止

### 6.1 先确认资源可用

在宿主机检查八卡和端口；host 网络意味着容器服务与宿主共用端口：

```bash
/usr/local/sbin/npu-smi info
ss -lntp | grep ':18089'
```

端口检查没有输出表示未发现该监听；八卡应无其他计算任务。不要直接杀掉不明进程，先核对其所属服务。容器即使处于 `running` 状态，也只代表保活命令在运行，不表示 H3 服务已启动。

### 6.2 已实测入口：带诊断的单请求启动

在宿主机执行；若使用不同名称，替换 `h3-prob-clean`：

```bash
docker exec -it h3-prob-clean bash
```

容器内执行：

```bash
cd /opt/h3-prob
source env.sh
export MODEL_DIR=/models/MiniMax-H3/FL2VA
export ARTIFACT_ROOT=/experiment-data/experiments/h3-patch-validation
mkdir -p "$ARTIFACT_ROOT"
export H3_RUN_DIR="$ARTIFACT_ROOT/run-001"
bash optimizations-768p/start-recorded-single.sh > "$ARTIFACT_ROOT/run-001-server.log" 2>&1
```

`H3_RUN_DIR` 必须是一个**尚不存在的绝对目录**；启动脚本会创建它。每次新服务使用新的编号，例如 `run-002`，同时修改日志文件名。不要提前 `mkdir "$H3_RUN_DIR"`，也不要复用旧目录。

这条命令前台运行并把输出写入文件，终端没有持续输出是正常的。保持终端 A，不要用 `docker logs` 代替查看该日志；模型服务由 `docker exec` 启动，其输出按上面的重定向保存。

启动脚本设置的主要配置：

| 项目 | 当前值 |
| --- | --- |
| DiT / text encoder 并行 | TP8 / TP8 |
| USP / ring | 1 / 1 |
| 精度参数 | `--dtype float16`，同时保留模型内部显式 BF16/FP32 和局部 FP16 适配 |
| 执行模式 | eager，`TORCH_SDPA` 配合本地 ProB 基础算子回退 |
| 视频 VAE | tile 模式，启用 tiling，patch parallel size 8 |
| 数值保护与诊断 | 缩放保护、有限值检查；另开启分层计时和局部 CPU 参考 |
| 内存策略 | 纯 T2VA 闲置 encoder 留 CPU；去噪结束后 DiT/text 迁 CPU，再解码 |

`--dtype float16` 不会覆盖模型所有显式精度设置。当前权重及多数隐藏状态接口仍是 BF16，主要投影和 QK/PV 临时使用带二次幂缩放保护的 FP16，softmax/恢复等保留 FP32。不要将本启动器描述为全模型 FP16、全组件显存常驻或长期多请求服务。

### 6.3 终端 B：查看日志和健康状态

宿主机打开第二个终端，同样进入容器，然后执行：

```bash
cd /opt/h3-prob
source env.sh
tail -n 60 /experiment-data/experiments/h3-patch-validation/run-001-server.log
curl --fail http://127.0.0.1:18089/health
```

尚未初始化完成时健康检查可能连接失败，先查看日志，稍后重新检查；不要把该阶段计入去噪耗时。首次服务启动还需加载权重、初始化通信和运行环境，首次请求仍可能发生 CANN 单算子编译。

### 6.4 常规运行的诊断关闭方式

第 6.2 节是已经完成新容器首步验收的入口，它会强制设置计时、数值日志和 CPU 参考目录。只在外面 `unset` 再执行 `start-recorded-single.sh`，这些变量仍会被重新设置，不能达到关闭效果。

如果只需要计算，不需要附加计时与参考检查，可直接使用它调用的 `start-stage-release.sh`，显式保留相同的显存策略和数值保护，清除附加诊断变量。以下在新的容器终端执行：

```bash
cd /opt/h3-prob
source env.sh
export MODEL_DIR=/models/MiniMax-H3/FL2VA
export ARTIFACT_ROOT=/experiment-data/experiments/h3-patch-validation
mkdir -p "$ARTIFACT_ROOT"
export H3_RUN_DIR="$ARTIFACT_ROOT/run-regular-001"
mkdir "$H3_RUN_DIR"
export H3_PROB_T2VA_IDLE_CPU=1
export H3_PROB_MODULATION_FP32_GATHER=0
export H3_PROB_STAGE_RELEASE_DIR="$H3_RUN_DIR/stage-release"
export H3_PROB_T2VA_IDLE_DIAGNOSTICS_DIR="$H3_RUN_DIR/placement"
unset H3_PROB_DENOISE_TIMING_DIR
unset H3_PROB_ATTN_DIAGNOSTICS_DIR H3_PROB_QKV_DIAGNOSTICS_DIR
unset H3_PROB_MLP_UP_DIAGNOSTICS_DIR H3_PROB_MLP_DOWN_DIAGNOSTICS_DIR H3_PROB_ATTN_OUT_DIAGNOSTICS_DIR
unset H3_PROB_MLP_UP_REFERENCE_DIR H3_PROB_MLP_DOWN_REFERENCE_DIR H3_PROB_ATTN_OUT_REFERENCE_DIR
bash optimizations-768p/start-stage-release.sh > "$ARTIFACT_ROOT/run-regular-001-server.log" 2>&1
```

此入口不使用 `start-recorded-single.sh`，所以由上述命令创建 `H3_RUN_DIR`，目录仍须尚不存在。这里仅关闭附加计时、数值日志和 CPU 参考，`*_FP16_CHECK=1`、FP16 缩放保护、闲置 CPU 放置和解码前阶段释放仍由原启动器保留。

**验证口径：**关闭诊断的环境设置和底层服务参数可与实测启动器逐项对照；它不是此前新容器实际运行首步时使用的配置。本次文档整理不新增模型请求或无诊断模式的性能、输出质量验收，因此首次复现优先使用第 6.2 节。关闭诊断后的真实速度需要另测，不能由日志开销推算。

### 6.5 停止与重新启动

本节旧入口在去噪完成后把 DiT/text 留在 CPU，没有下一请求恢复，每个进程只提交一条请求。需要连续请求时使用页首的 `scripts/start-v061-sequential.sh`，等待上一条完成后在同一服务提交下一条；最终停止服务并确认八卡释放。

如需确保专用实验容器中的服务及子进程全部退出，可在宿主执行：

```bash
docker stop h3-prob-clean
/usr/local/sbin/npu-smi info
```

停止运行中的请求会取消生成，不产生完整结果；停止容器不删除安装内容。需要重新使用时：

```bash
docker start h3-prob-clean
docker exec -it h3-prob-clean bash
```

重新进入后仍需 `cd /opt/h3-prob`、`source env.sh`，再按第 6 节启动新的服务。若只在终端 A 中按 Ctrl+C，仍应核对 worker 和显存是否已退出，不能只看终端返回。

## 7. 请求示例与结果检查

### 7.1 小规格请求

健康检查成功后，在终端 B 的容器内执行：

```bash
cd /opt/h3-prob
source env.sh
python scripts/smoke_request.py \
  --output-dir /experiment-data/experiments/h3-patch-validation/run-001/request \
  --timeout 1800
```

脚本使用 256×256、24 fps、4 秒请求、1 个去噪步、seed73，历史输出 107 总帧。结果和媒体检查写入该 `request` 目录。不要把总帧数与 fps 混为一谈。

### 7.2 768P 基准请求

使用新的服务进程和新的运行目录，例如 `run-002`；启动方法仍是第 6 节，需同步修改 `H3_RUN_DIR` 和日志名。健康检查成功后执行：

```bash
cd /opt/h3-prob
source env.sh
python scripts/benchmark_baseline_tp8.py \
  --output-dir /experiment-data/experiments/h3-patch-validation/run-002/request
```

客户端固定请求为 T2VA、1344×768、124 **总帧**、24 fps、请求 5 秒、8 步、seed1101、video/audio flow shift 12/3，红狐狸森林提示词。模型地址固定 `/models/MiniMax-H3/FL2VA`、服务端口 18089。只改服务端 `MODEL_DIR` 不会自动改变客户端模型字段。

该客户端会等待完整请求，**没有“首步自动停止”参数**。本机首步验收使用外部监视后停服，监视脚本未打包进本仓库，不把它作为上述命令的内置功能。完整运行完成时，媒体位于 `request/output.mp4`，检查结果位于 `request/validation.json`。

### 7.3 基准参数和结果判断

| 请求项 | 768P 客户端固定值 |
| --- | --- |
| 任务 | 纯文字 T2VA，FL2VA 分区 |
| 提示词 | A red fox walks through a misty forest at dawn. The camera slowly follows at ground level, with soft birdsong and the rustling of leaves under its paws. |
| 分辨率 | 1344×768 |
| 总帧数 / FPS | 124 总帧 / 24 FPS；124 不是每秒帧数 |
| 请求时长 | 5 秒；请求字段与帧数约束分别记录，不由简单相乘代替 |
| 去噪步数 / seed | 8 / 1101 |
| video / audio flow shift | 12 / 3 |
| 服务端并行 | TP8、USP1、ring1、text encoder TP8；由启动器设置，不由客户端设置 |

客户端通过 `/v1/videos` 提交任务并轮询状态，保存请求、任务信息和状态；完成后下载 `output.mp4` 并生成 `validation.json`。`failed` 或取消状态、客户端异常均不是成功。仅有 HTTP 提交成功或进度 1/8，也不代表完整视频生成完成。

客户端超时不会自动取消服务端作业；需要取消时按第 6.5 节停服并核对资源。小规格脚本的媒体校验含历史 107 总帧等固定断言，改请求参数时不能沿用原断言声称通过。

## 8. 测试验证情况

### 8.1 新容器实测证据（2026-11-30）

2026-11-30 从镜像创建独立容器，实测部署包提交为 `3528f1240383e9ae0ab0fad8d9ead16e7de7ddb5`。下表对应基础版的当时证据；基础版可通过`h3-prob-v0.1-baseline`标签获取。v0.2增加BF16直接写回并更新身份清单，不能把本次接入追认为那次新容器已验证的runtime。复现时保存自己实际获取的提交或标签。

| 验证项目 | 实际结果 | 边界 |
| --- | --- | --- |
| 新容器与镜像 | 创建成功；镜像、设备、驱动和模型挂载与原环境关键配置匹配 | 项目、venv 在新容器独立创建 |
| Python 依赖 | 锁定的 251 个包安装，版本逐项一致 | 完整快照，不是最小依赖集 |
| 三套框架与两个补丁 | 指定提交获取、补丁应用、editable 安装成功 | 不代表可换成其他版本 |
| `verify_sources.py` | `checked: 30`，`mismatches: []` | 校验指定文件身份，不等于算子或质量验收 |
| torch / torch_npu / 设备 | 2.10.0+cpu / 2.10.0.post4，SoC103 / 8 卡 | NPU 导入与识别通过 |
| `pip check` | 退出码 1，10 项已知输出与旧环境一致 | 依赖声明并非全部满足，详见第 5.13 节 |
| 模型服务 | 启动并通过健康检查 | 实测使用第 6.2 节的带诊断入口 |
| 768P 请求 | 八卡分别完成 50 个 DiT 层，进度到第 1/8 去噪步 | 随后主动停止；不是 OOM 导致停止 |
| 新容器完整八步、VAE 与最终媒体 | 未在该轮验收 | 不能据首步结果声称完整推理通过 |
| 关闭诊断的常规入口 | 本次检查其命令和开关与实测入口的对应关系 | 没有新增模型推理或性能结果 |

新容器首步停止后的容器退出码为 137，`OOMKilled=false`，与主动停容器的记录一致。历史成功任务标识仍保留在 `MANIFEST.json`；它不替代本轮新容器的完整媒体验收。字段 `fresh_install_and_inference_verified: false` 保留完整推理尚未验收的含义。

### 8.2 新容器首步的耗时口径

| 已记录指标 | 实测值 | 包含内容 |
| --- | --- | --- |
| 服务启动到健康 | 412.54 秒 | 模型加载、初始化等启动工作 |
| 客户端启动到观察到首步完成 | 1438.09 秒 | 请求预处理、进入去噪前的工作及首步等 |
| 去噪进度条的首步时长 | 1229.37 秒 | 首次使用开销、去噪及该配置下的诊断开销；不含之前的服务启动 |

这是冷缓存、开启诊断的首步记录，不是稳态八步平均值。首层包含显著首次使用/编译开销，各层同步计时和 CPU 参考也有代价；不能直接与另一平台的热身后端到端数据比较。嵌套计时不相加，单算子实验收益也不直接外推为整请求收益。

### 8.3 历史完整八步验证（2026-11-27）

历史记录已找到并复核：任务 `video_gen_afaa94c7f4d54c71aecea9fb67de41b3`，完成时间为 2026-11-27 04:19:46 UTC。API 状态 `completed`、progress 100、error 为 null；原始服务日志有 `8/8 [42:34<00:00]` 进度，重新统计八张卡各有 400 条主干层完成记录，即每卡 8 步×50 层，总计 3200 条。

请求与本仓库 768P 客户端的基准相同：红狐狸森林提示词、1344×768、124 总帧、24 FPS、5 秒请求、8 步、seed1101、video/audio flow shift 12/3。服务使用 DiT TP8、text encoder TP8、USP1、ring1、eager、TORCH_SDPA、Attention 和四类投影局部 FP16及数值检查、闲置 encoder 留 CPU，并在去噪结束后将 DiT/text 移至 CPU 再进行 VAE 解码。

| 指标 | 历史完整请求实测值 | 口径 |
| --- | --- | --- |
| 初始化 | 333.397 秒 | 服务启动，另计 |
| 文本编码 | 23.196 秒 | 请求内阶段 |
| 八步去噪 | 2555.884 秒，约 42 分 36 秒 | profiler 阶段计时；进度条为 42:34 |
| 视频 VAE | 383.976 秒，约 6 分 24 秒 | decode 子阶段 |
| 音频 VAE | 334.331 秒，约 5 分 34 秒 | decode 子阶段 |
| decode 合计 | 723.316 秒 | 已包含两个 VAE 子阶段和阶段释放等工作，不重复相加 |
| 服务端总推理 | **3315.021 秒，约 55 分 15 秒** | 不含前面的服务启动；含编码、去噪、解码及封装等 |
| 客户端至下载及验证完成 | 3316.372 秒 | 客户端记录 |
| API 峰值内存 | 27916 MiB，约 27.26 GiB | rank0 框架指标，不是八卡总和或所有卡的驱动峰值 |

生成的 MP4 为 5,714,276 字节，视频 H.264、音频 AAC，完整解码得到 124 帧 1344×768 图像，以及每通道 165600 个音频样本，音频有限值检查通过。视频时长 5.1667 秒，音频 5.175 秒。文件 SHA256 为 `a6669b7cc9e4b6c209bd89fbf493eed2d622332494e6aea5ae517efa74260c69`。

该轮解码前阶段释放使每卡 allocator allocated 从约 22.996 GiB 降至 9.285 GiB，减少约 13.711 GiB；此差值包含迁移和衍生缓存清理，不能全部算作权重。各卡同步、搬运、清缓存和记录耗时约 4.52–7.16 秒，八卡并发，不相加；两类 VAE 均完成，没有 OOM。

当时重新对照历史`source-snapshot`，七个`compat/*.py`文件和`prob_stage_release.py`均与基础版发布文件逐字节一致；v0.2的`prob_attention.py`已增加写回路由，不再宣称与旧快照完全相同。路径和启动编排由打包脚本整理，不能据此声称所有历史目录文件完全相同。九份CPU局部参考记录全部通过。

证据包括当次 `request.json`、`status.json`、`validation.json`、`result.json`、服务日志、八卡分层计时和实际 MP4，均已保留于实验归档。记录证明历史版本完成过一次完整生成，但不代表与其他精度路径的最终 latent 或主观画质等价，也不证明持续多请求服务或无诊断热态性能。第 8.1 节的新容器当次仍只验收到首步，二者分别陈述。

### 8.4 历史README整理的核查范围

此次只合并说明、调整章节和校验清单，不改变已实测的安装与验收启动命令、依赖、框架补丁或运行代码。核查命令语法、文件与变量引用、固定提交与源码校验记录，并对照新容器安装日志和首步结果。关闭诊断入口另行与原启动器做无模型的参数/环境核对。

该次文档整理没有重新安装依赖、运行新的768P或完整八步请求，也没有声称完整框架测试、所有性能工具或视频质量验证通过。当时基础版不包含后来的Attention分组输出、FP32预分配写回等实验；v0.2接入情况另列如下。

### 8.5 v0.2 BF16写回部署接入

2026-12-03把之前只作为资料发布的BF16写回接入根兼容层，并用待发布runtime复测10类Attention对照、9类异常输入、48次stream/生命周期及八rank/HCCL。验证入口与结果见[BF16接入说明](docs/optimizations/bf16-direct-store-20261202/README.md)。

历史远端实验overlay曾完整生成124帧768P八步音视频，但本次部署接入没有新建干净容器或重跑完整版；不把两种集成方式混作同一验收。`MANIFEST.json`记录本版本文件身份，根`SHA256SUMS`覆盖当前可分发文件。原标签与历史报告保留各自版本和测量口径。

### 8.6 v0.3融合Attention部署接入

独立编写的C100融合以32行Query、128个Key为tile，在片上执行QK、前缀mask、在线FP32 Softmax及PV累积。输入准备和最终BF16直接写回仍在融合内核外；不包含QKV/输出投影、通信、MLP或VAE。适用范围、开关、原实验和本次包内复测见[融合Attention说明](docs/optimizations/native-attention-20261203/README.md)。

```bash
H3_PROB_NATIVE_ATTN=1 H3_PROB_ATTN_DIRECT_STORE=1 \
  bash optimizations-768p/start-stage-release.sh
```

当日原实验完整768P八步耗时2322.313秒，diffuse1640.183秒；124帧和音频完整解码通过，8卡各400次融合命中。与历史记录相比整单低16.35%、diffuse低34.11%，但存在跨机器、缓存、同步诊断及FP32条件gather差异，不能宣称这些比例是融合独立收益。相同机器真实层Attention中位数2196.4→1606.8ms，是另一范围的证据。

本次根部署只接入融合，不改变v0.2的Linear/调制配置；因此原实验时长不能承诺为新标签安装后的固定性能。本次包装后另做入口/回退/异常输入和八rank/HCCL复测，没有新建干净容器或重跑模型。

解码比历史多387.452秒，核查指向首次CANN编译和图准备，音频相同形状缓存重放已支持这一判断；不把解码差异归到去噪融合。视频差额未完整单独复现。启动预热和连续多请求恢复尚未实现，仍按每进程一请求使用。

### 8.7 v0.5 内核优化、完整请求与缓存对照

本版本在 v0.4 上增加四项 Attention 改进：精确位重排行 max、检查常量复用与冗余重置消除、精确半字广播、八行向量广播。Q/K tile32/128、FP32数学及求和顺序、范围/有限值检查、原舍入边界和 BF16 输出保留。Linear 输入展开及检查标志批量归约在本阶段完成累积完整生成验收。没有接入诊断用无检查、max重放、完整Norm归约原型或权重自动恢复。

完成第5节安装后，可在容器内显式使用累积配置；运行目录必须尚不存在：

```bash
cd /opt/h3-prob
export MODEL_DIR=/models/MiniMax-H3/FL2VA
export ARTIFACT_ROOT=/experiment-data/experiments/h3-v05
mkdir -p "$ARTIFACT_ROOT"
export H3_RUN_DIR="$ARTIFACT_ROOT/run-001"
bash scripts/start-v05-single.sh > "$ARTIFACT_ROOT/run-001-server.log" 2>&1
```

另一个终端按第6.3节检查health，再按第7节提交一条请求。该入口清除额外逐层同步计时和CPU参考，保留数值保护、轻量native计数及内核身份记录。每进程一条请求；停止和释放资源按第6.5节进行。

自定义启动器可在 `source env.sh` 后执行 `source scripts/enable-v05.sh`，再显式配置纯T2VA闲置CPU放置及阶段卸载。不要与强制设置诊断和旧配置的 `start-recorded-single.sh` 混用。

| 控制项 | 默认/作用 |
| --- | --- |
| `H3_PROB_NATIVE_ATTN=1` | 启用受支持形状的融合路由；默认0，不满足条件回退 |
| `H3_PROB_NATIVE_ROWMAX=postmax_vector_broadcast` | 四项新改进最终版；默认 `off`，保留 v0.3 内核 |
| `H3_PROB_NATIVE_ROWMAX=row_native_transpose_tree_offsets` | 仅行max改进，供阶段复现；不包含后续检查/广播改进 |
| `H3_PROB_LINEAR_INPUT_CORE=1`、`H3_PROB_BATCH_FINITE_FLAGS=1` | 默认0，v0.5配置显式开启；原检查位置及错误标签保留 |
| `H3_PROB_NATIVE_CACHE`、`H3_PROB_ROWMAX_CACHE` | 可选持久化缓存目录；包含源码hash及shape/valid Key专用产物 |
| `H3_PROB_ATTN_DIRECT_STORE=0` | 关闭BF16直接写回，使用保留输出路径；默认启用 |

要回到旧融合核，在自定义启动流程中设 `H3_PROB_NATIVE_ROWMAX=off`；调用 `start-v05-single.sh` 会重新选最终配置。要完整复现历史部署版本，使用对应Git标签。

| 提示词和条件 | 文本编码 / 秒 | 去噪 / 秒 | decode / 秒 | 整单，不含启动 |
| --- | ---: | ---: | ---: | ---: |
| 木船，已有对应磁盘缓存 | 31.183 | 755.191 | 138.035 | 15分30秒 |
| 狐狸，已有对应磁盘缓存 | 22.307 | 766.369 | 172.767 | 16分07秒 |
| 新火车规格，首次 | 193.919 | 911.391 | 151.414 | 21分04秒 |
| 火车，原样复测 | 21.980 | 759.972 | 162.355 | 15分50秒 |

均为1344×768、124帧、8卡、8步、seed1101，四项优化及此前累积优化全部开启。实际文本31/35/45个token，Q/K37760不变，有效Key37741/37745/37755。79份运行源码及除提示词外参数一致；每条请求重启服务、保留磁盘缓存，无请求预热。启动345.787～366.631秒单列，完整视频/音频校验通过；每卡400次主干native调用，总3200次。

新火车规格首次共享构建一次自研核25.017秒，其余卡等待后复用；复测未构建自研核。文本及去噪首步贡献主要差额，稳定步骤仍约86～88秒。CANN CompileOp包含缓存查找、准备和可能的编译且可重叠，不能把整单少314.539秒全部称为纯编译。已有磁盘缓存也不等于同worker预热。

模型内 TP8 增量 A/B 及单卡测量范围另见[v0.5报告](docs/optimizations/attention-kernel-20261205/README.md)。打包后核心builder与实测源码逐字节一致，补做包内精度/异常/回退和八rank检查；完整请求记录来自原实验部署，不代表新容器或调整包内导入后重新跑过完整模型。

显存峰值仍高：API allocator29786MiB，HBM采样约32.65GB；上述每条当前请求rank0均有一次20MiB分配失败后回收重试，最终成功。卸载策略保留。首次规格准备、连续请求生命周期及已知文本归约波动尚未解决；媒体完整校验不代表全量数值或视觉等价。

### 8.8 v0.6 首次准备、运行时外围与Query64（预发布）

本轮启用预编译FP32文本Norm、Refiner布局处理、指定CANN辅助进程精简、runtime movement/Cast/RoPE，以及QK/V/PV流水、检查状态拆分和Query64。新增入口为`scripts/start-v06-single.sh`，核心代码在`compat/`内独立运行，不引用本地实验目录。

完整8步两条主要记录：49-token已有规格缓存请求805.465秒，46-token新长度、保留缓存请求974.148秒。全空用户编译缓存、包含自研算子和扩展源码构建时为3201.721秒；这不是新提示词测试。启动分别294.100、291.105、360.110秒另计。视频、音频、八卡实际调用、保护开关及退出状态均审计通过。

局部打包检查与原实验完整生成分开记录，未在新容器重新跑完整模型。[本版内容和限制](docs/optimizations/runtime-attention-20261210/README.md) · [精选结果](docs/optimizations/runtime-attention-20261210/results.json)。

## 9. 已知限制与常见问题

| 现象或需求 | 原因或检查方向 | 处理方式 |
| --- | --- | --- |
| GitHub 下载停滞或超时 | 网络或源码传输；历史上重新下载同一 URL 成功 | 保留日志，检查网络，恢复或重试相同来源和提交，不用修改版目录替代 |
| 包下载、构建失败 | 锁定版本可用性、ARM64 wheel 或构建环境 | 保存完整报错并追溯具体依赖，不删包跳过或直接升级继续 |
| `git apply --check` 失败 | 提交不匹配、补丁已应用或源码被改动 | 先核对提交与工作树；不用 `--reject` 强行继续 |
| 校验失败 | 文件缺失、内容被修改或混用不同版本 | 对照清单定位文件；不跳过校验声称环境一致 |
| 删除计时/参考文件后报错 | 对应开关仍开启，或文件已在清单中 | 恢复原文件，用第 6.4 节方式关闭功能 |
| `pip check` 非零 | 镜像工具和 Ascend 的已记录声明问题 | 对照第 5.13 节；新增条目单独分析来源与影响 |
| 启动健康检查连接失败 | 尚在加载、进程已报错或端口不一致 | 查看重定向的服务日志，核对进程和端口 |
| 容器 running，但没有服务 | 保活命令运行不等于服务已启动 | 按第 6 节在容器中启动服务 |
| `docker logs` 看不到推理日志 | 服务由 `docker exec` 启动并单独重定向 | 查看指定的 `*-server.log` |
| 首层比后续层慢 | 首次算子编译/初始化，以及抽样参考等开销 | 结合首次使用和诊断记录判断；不把首层当稳态 |
| 换提示词首次约21分钟、重复约16分钟 | 文本token及有效Key变化可能产生新的CANN和自研专用规格 | 保留匹配软件版本和源码的磁盘缓存，分别记录启动、首步及稳定步骤；尚无任意规格预热方案 |
| 诊断模式慢 | 同步计时、CPU 参考、传输及记录都会增加耗时 | 明确记录启动模式；按第 6.4 节关闭附加诊断后需另测 |
| OOM 或显存异常 | 权重驻留、激活、临时张量、其他进程和分配器均需区分 | 保存完整栈、阶段显存和设备进程信息，再定位；不把所有问题归为 CANN 不兼容 |
| 旧入口第二条请求不能直接运行 | 旧阶段释放在解码前卸载 DiT/text，没有自动恢复 | 使用 `scripts/start-v061-sequential.sh` 支持串行连续请求；旧入口需要重启 |
| 参考图像、视频或音频任务失败 | 当前纯 T2VA 闲置编码器在 CPU，并有误调用保护 | 该启动方式不宣称支持参考媒体任务 |
| 想开启额外后端/调制实验 | 不是本仓库验证启动路径，部分模块未打包 | 不启用未提供的实验开关 |
| 想使用 profiler 工具 | 镜像存在工具，不代表依赖齐全或功能均可用 | 分别验收具体工具，先对照已知依赖问题 |

安装或启动失败时，保留容器名称、镜像身份、仓库提交、执行命令、完整报错、包版本、源码校验和 `npu-smi info`。`/experiment-data` 下保留服务日志、placement、阶段释放、分层计时、数值诊断及局部参考结果；关闭某项诊断后对应文件不再生成，不代表程序一定失败。

报告问题时区分 CANN、torch_npu、vLLM、vLLM-Ascend、vLLM-Omni 的职责，注明已复现原因和未验证判断。记录现场后再决定算子、依赖、精度、并行、卸载和超时的调整，不静默改变后继续声称复现同一环境。


### v0.4 转换与布局开关

可显式启用 `H3_PROB_LINEAR_OUTPUT_CORE=1`、`H3_PROB_MLP_LAYOUT_CORE=1`、`H3_PROB_QK_LAYOUT_CORE=1`、`H3_PROB_NORM_INPUT_CORE=1` 和 `H3_PROB_FINAL_NORM_CHUNK_ROWS=8192`。它们默认关闭，不满足 SoC103、BF16、连续/对齐布局或推理条件时回退原实现；必要的 BF16 舍入、FP32 数学、finite 检查和解码前权重卸载保持不变。
