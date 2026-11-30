# 部署包文件解读

本文按 GitHub 文件列表的顺序说明各目录和文件：文件夹优先，随后是根目录文件。对应 Ascend910ProB、运行时 SoC103 的 MiniMax-H3 部署版本。

本仓库直接保存部署包。提交到 [luoyc123/vllm-omni 的 PR #1](https://github.com/luoyc123/vllm-omni/pull/1) 时，这套部署文件放在 `deployment/ascend910-prob/` 下；这里描述的是该次部署版本，不是本机全部最新优化的快照。

部署适配分为两部分：`patches/` 修改固定版本框架的已有源码；`compat/` 等目录在启动时加载外部兼容代码。模型权重保持原格式，计算中按需选择 FP16、FP32，不能理解为把模型整体转成 FP16。

## 1. compat/：运行时兼容与计算适配

这里的代码不直接写进框架源码，通过 Python 启动时加载，接入框架执行过程。

| 文件 | 解读 |
| --- | --- |
| `prob_attention.py` | Attention 适配主体。SoC103 上使用分块计算，Query 每块 128；开启 FP16 后，对 Q/K/V 做二次幂缩放，QK、PV 使用 FP16 矩阵乘，softmax 和缩放恢复使用 FP32，最后返回 BF16。该部署版本仍是各块转 BF16 后 `cat`。 |
| `prob_checks.py` | 数值保护。检查 NaN、Inf、FP16 范围及饱和边界，发现异常时报错。 |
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

## 2. optimizations-768p/：阶段显存释放与启动方式

| 文件 | 解读 |
| --- | --- |
| `prob_stage_release.py` | 去噪结束、VAE 解码前，将 DiT 和文本模型移至 CPU，再清理 NPU 缓存，为解码腾显存，并记录释放前后的显存。 |
| `sitecustomize.py` | 先加载 `compat/sitecustomize.py`，再安装阶段释放适配。它是这一启动方式的入口。 |
| `start-recorded-single.sh` | 带诊断记录的启动脚本。配置输出目录，开启闲置组件 CPU 放置、去噪计时、数值诊断和精度抽样，然后调用下一个脚本。 |
| `start-stage-release.sh` | 实际服务启动脚本。加载环境，开启 Attention 和四类 Linear 的 FP16 路径及检查，设置 TP8、USP1、文本编码器 TP8、VAE 分块等参数，然后启动 vLLM-Omni 服务。 |

阶段释放没有实现下一条请求前自动恢复 DiT，因此这套启动方式按“每个服务进程处理一条请求”的实验方式使用。带诊断的启动脚本还会增加同步、CPU 参考计算和记录开销。

## 3. patches/：修改框架已有源码的补丁

这两个 `.patch` 在仓库里是独立文件；部署时应用它们，会修改固定版本框架中的已有文件。补丁内部没有新增框架文件。

### ascend-working-tree.patch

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

### omni-working-tree.patch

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

两处通信回退分别覆盖 Omni 自己的通信层和 Ascend 提供给 vLLM 使用的通信层。

调制部分使用普通 PyTorch 算子组合，没有新增底层融合算子。异常打印属于诊断辅助，不属于计算优化。

补丁用于 [README](README.md) 指定的固定提交：

- vLLM：0.32.0，`5df63a7203cdb9328d824a27b682e77c7b9928be`。
- vLLM-Omni：`5917730a4b02aedb44d374173cdc1b10484ccd52`。
- vLLM-Ascend：`24487f4f48ee99cf45d86d1c504e645549b8c1ef`。

在 `luoyc123/vllm-omni` 的部署目录里使用时，同样需要下载这些固定提交，不能直接把补丁应用到目标分支根目录的框架代码。

## 4. scripts/：请求与结果记录

| 文件 | 解读 |
| --- | --- |
| `benchmark_baseline_tp8.py` | 基准请求客户端，向已启动的服务发送请求、轮询任务并记录结果。它本身不创建八卡服务。 |
| `smoke_request.py` | 冒烟验证客户端，用于检查服务是否接受请求并推进生成流程。 |

## 5. 根目录文件：安装、版本及校验入口

| 文件 | 解读 |
| --- | --- |
| `.gitignore` | 排除日志、缓存等生成内容，避免误提交。 |
| `env.sh` | 加载 CANN、ATB、虚拟环境，设置 `PYTHONPATH`，使兼容代码在 Python 启动时加载。 |
| `FILES_EXPLAINED.md` | 本文，按目录顺序说明部署包各文件及框架改动。此文件为 PR #1 原始 22 文件之外新增的说明文档。 |
| `MANIFEST.json` | 记录框架基线提交，以及选定源码和运行文件的 SHA256，属于版本身份清单。 |
| `README.md` | 完整部署说明：镜像、容器创建、依赖和框架安装、补丁应用、源码校验、启动、请求及验证边界。 |
| `requirements.lock.txt` | 固定 Python 依赖版本，减少重装时的版本漂移。 |
| `SHA256SUMS` | 校验部署包文件是否完整、是否被修改。 |
| `verify_sources.py` | 按 `MANIFEST.json` 检查安装后的选定源码和兼容文件；不验证依赖兼容性或推理正确性。 |

建议阅读顺序：README → 两个 patch → `sitecustomize.py` → Attention/Linear → 启动脚本。这样可以顺着理解“安装了什么、修改了哪里、启动后怎么生效”。

## 版本与验证边界

本说明对应此前已验证的部署版本，不包含后来的 Attention 分组输出、FP32 预分配写回和位视图搬运实验。

按部署流程新建容器后的验证已覆盖依赖与框架安装、源码校验、八卡识别、服务启动，以及 1344×768 请求的首个去噪步。该轮在首步后主动停止，不代表完成了完整八步和最终视频质量验证。具体命令和限制见 README。
