# MiniMax-H3：Ascend910ProB适配与优化补丁

仓库只保留本地补丁、运行时适配代码、少量启动/验证脚本和版本声明。**基础镜像、三套框架源码、Python依赖和模型由使用者按本文自行安装。** 不包含源码压缩包、wheel、模型权重、编译缓存、生成视频或原始运行日志。

目标是8×Ascend910ProB（numeric SoC103）的纯T2VA实验，**不是910B/A2或5090/CUDA方案**。保留成功运行时的BF16/FP32权重，仅部分算子临时FP16。原环境已跑通1344×768、124帧、8步音视频；本文从全新容器重装的流程尚未完整验证，不保证首次成功、同等画质或相同耗时。

## 1. 仓库内容

```text
patches/                    原始910基础兼容补丁（Omni、Ascend）
compat/                     Attention/四投影局部FP16、检查、闲置encoder CPU驻留
optimizations-768p/         去噪后DiT/text迁CPU、单请求启动入口
scripts/                    小规格和768P请求/媒体检查客户端
env.sh                      原成功环境的激活入口
requirements.lock.txt       当时venv版本快照，不包含基础软件本体
MANIFEST.json               上游基线及关键补丁/源码/运行时文件哈希
verify_sources.py           关键源码和适配器身份校验，不导入NPU模型
SHA256SUMS                  本仓库文件的统一校验
```

`patches/`中的基础兼容修改同样必须应用。只复制局部FP16算子到未经适配的上游环境，不能得到原始910运行能力。两个patch不修改vLLM源码；vLLM仍需安装，因为Omni使用它的并行层和服务结构，Ascend提供NPU平台及通信路径。

## 2. 自行准备基础环境

| 组件 | 原成功环境 |
|---|---|
| 硬件 | 8×Ascend910ProB，SoC103，约32GiB/卡，aarch64 |
| 基础镜像 | `quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12` |
| 系统 / Python | openEuler24.03 LTS SP3 / Python3.12.13 |
| CANN / ATB | 9.1.0 / 9.1.0（组件9.1.0.B150） |
| 宿主驱动 | 26.1.0，由宿主提供并只读挂载，不通过pip安装 |
| PyTorch / torch_npu | 2.10.0（runtime2.10.0+cpu）/2.10.0.post4 |
| vLLM | v0.32.0，提交 `5df63a7203cdb9328d824a27b682e77c7b9928be`，empty构建 |
| vLLM-Omni | 提交 `5917730a4b02aedb44d374173cdc1b10484ccd52`，叠加本仓库patch |
| vLLM-Ascend | 提交 `24487f4f48ee99cf45d86d1c504e645549b8c1ef`，叠加本仓库patch |
| 模型 | MiniMaxAI/MiniMax-H3的原FL2VA分区，不转换BF16张量 |

上游来源分别为 <https://github.com/vllm-project/vllm>、<https://github.com/vllm-project/vllm-omni>、<https://github.com/vllm-project/vllm-ascend>。固定上述提交，不使用最新main替代。本轮已通过GitHub接口核对三个上游提交存在；不是仅凭包版本号选源码。

宿主自行准备驱动、Docker和FL2VA权重，容器要能看到davinci0～7、davinci_manager、devmm_svm、hisi_hdc。原环境使用privileged、host network和host IPC；只读挂载驱动、dcmi、npu-smi、ascend_install.info和模型。以下是按原配置重建的示例，**不是找回的原始docker run命令**；替换宿主实验目录，核对驱动/npu-smi路径：

```bash
docker pull quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12
docker run -d --name h3-prob-clean --network host --ipc host --privileged \
  --device /dev/davinci0 --device /dev/davinci1 --device /dev/davinci2 --device /dev/davinci3 \
  --device /dev/davinci4 --device /dev/davinci5 --device /dev/davinci6 --device /dev/davinci7 \
  --device /dev/davinci_manager --device /dev/devmm_svm --device /dev/hisi_hdc \
  -v /usr/local/Ascend/driver:/usr/local/Ascend/driver:ro \
  -v /usr/local/dcmi:/usr/local/dcmi:ro \
  -v /usr/local/sbin/npu-smi:/usr/local/bin/npu-smi:ro \
  -v /etc/ascend_install.info:/etc/ascend_install.info:ro \
  -v /models/MiniMax-H3:/models/MiniMax-H3:ro \
  -v /宿主实验工作目录:/experiment-data \
  -w /workspace --entrypoint bash \
  quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12 -lc 'exec sleep infinity'
docker exec -it h3-prob-clean bash
```

宿主实验工作目录可指向你自己的工作目录；当前用户约定为 `/root/guojiangwei`，使用容器所在宿主的实际挂载路径，不要在Linux bash中照抄Windows反斜杠路径。若容器已经创建，直接检查以下信息，无需重建：

```bash
uname -m
cat /etc/os-release
npu-smi info
cat /usr/local/Ascend/driver/version.info
```

## 3. 获取补丁仓库，建立独立venv

下文均为容器内bash。按原路径安装，避免改变原env.sh和启动链的路径约定；目标目录必须尚不存在。逐段执行，任何一步失败先停止、保存输出，不要跳过错误或静默改版本。

```bash
mkdir -p /workspace
git clone --depth 1 --branch main --single-branch \
  https://github.com/graden11/-.git /workspace/h3-prob
cd /workspace/h3-prob
sha256sum -c SHA256SUMS

source /usr/local/Ascend/ascend-toolkit/set_env.sh
source /usr/local/Ascend/nnal/atb/set_env.sh
/usr/local/python3.12.13/bin/python3 -m venv /workspace/.venv-h3-prob
source /workspace/.venv-h3-prob/bin/activate
python -m pip install --index-url https://mirrors.huaweicloud.com/repository/pypi/simple pip==26.3
python -m pip install --no-deps \
  --index-url https://mirrors.huaweicloud.com/repository/pypi/simple \
  -r requirements.lock.txt
```

锁文件是历史venv完整快照，包含通用依赖与诊断工具，不是最小依赖集合。`--no-deps`用于按快照重建而非重新求解，不能视为依赖天然完整。需要可访问对应版本的ARM64 wheel源。CANN的te/hccl/ge等由source脚本提供，不从过期的安装临时selfgz路径pip安装。torch metadata2.10.0与runtime后缀+cpu的差异不代表没有NPU扩展。

仓库默认分支 `main` 仅保存补丁和安装说明。也可从Release下载精简补丁包；解压到 `/workspace/h3-prob` 后按相同步骤操作。旧源码归档、视频和原始日志不作为当前Release附件提供；本地实验归档保留。不重写已有Git历史。

项目路径为 `/workspace/h3-prob`，独立venv为 `/workspace/.venv-h3-prob`。本次路径调整适用于新安装；已有venv及editable安装不要直接移动目录，应在新路径重新建立环境并安装三项框架。旧容器不需要随仓库更新迁移。

## 4. 从上游安装固定源码，应用补丁

```bash
mkdir -p src
git clone https://github.com/vllm-project/vllm.git src/vllm-0.32.0
git -C src/vllm-0.32.0 checkout --detach 5df63a7203cdb9328d824a27b682e77c7b9928be
git clone https://github.com/vllm-project/vllm-omni.git src/vllm-omni
git -C src/vllm-omni checkout --detach 5917730a4b02aedb44d374173cdc1b10484ccd52
git clone https://github.com/vllm-project/vllm-ascend.git src/vllm-ascend
git -C src/vllm-ascend checkout --detach 24487f4f48ee99cf45d86d1c504e645549b8c1ef

git -C src/vllm-omni apply --check "$PWD/patches/omni-working-tree.patch"
git -C src/vllm-omni apply "$PWD/patches/omni-working-tree.patch"
git -C src/vllm-ascend apply --check "$PWD/patches/ascend-working-tree.patch"
git -C src/vllm-ascend apply "$PWD/patches/ascend-working-tree.patch"
python verify_sources.py

VLLM_TARGET_DEVICE=empty VLLM_VERSION_OVERRIDE=0.32.0 VLLM_REQUIRE_RUST_FRONTEND=0 \
  python -m pip install --no-deps --no-build-isolation -e src/vllm-0.32.0
VLLM_OMNI_TARGET_DEVICE=npu VLLM_OMNI_VERSION_OVERRIDE=0.32.0+npu \
  python -m pip install --no-deps --no-build-isolation -e src/vllm-omni
COMPILE_CUSTOM_KERNELS=0 SETUPTOOLS_SCM_PRETEND_VERSION=0.32.0rc2.dev0+g24487f4f4.d20261119 \
  python -m pip install --no-deps --no-build-isolation -e src/vllm-ascend
```

只对指定提交的干净源码应用一次。新增FP16和显存适配已在本仓库，无需安装之前的整合包或再执行增量migrate.py。vLLM empty表示不构建CUDA/CPU推理kernel，NPU后端由torch_npu和Ascend提供；禁止映射SoC103为A2来绕过硬件识别。

## 5. 检查组件与模型

```bash
source env.sh
python -m pip show torch torch-npu vllm vllm-omni vllm-ascend
python -m pip check
python -c 'import torch,torch_npu; print(torch.__version__,torch_npu.__version__); print(torch.npu.get_soc_version(),torch.npu.device_count())'
```

模型从 <https://huggingface.co/MiniMaxAI/MiniMax-H3> 自行准备FL2VA，包含transformer、text_encoder、tokenizer、processor、video_vae、audio_vae和model_index.json。挂载到 `/models/MiniMax-H3/FL2VA`，允许 `--trust-remote-code`。历史权重完整revision及全部权重哈希未记录，因此本仓库不能仅凭模型名称保证权重逐字节一致；不同下载版本要记录清楚。不要把模型改成FP16版来冒充本次配置。

已知依赖边界：vLLM-Ascend的通用pyproject引入memfabric-hybrid1.3.0与memcache-hybrid1.3.0，原环境未安装，本次扩散路径未验证其KV传输功能；这属于组件缺失，不能归因于CANN或torch_npu“环境不兼容”。原Ascend声明的torch_npu post7及Triton-Ascend pin由本仓库patch调整为记录的post4并去除Triton强依赖；它们是依赖声明调整，不表示已经验证post7必然失败。任一新冲突必须按实际报错追溯引入者、双方版本、触发条件和影响，不能直接忽略pip check全部输出。

## 6. 本地补丁分别做什么

| 位置 | 内容 |
|---|---|
| Ascend patch | 独立ProB/SoC103 profile、原始910不适用的AR全局patch绕开、依赖声明调整、BF16 SUM转FP32 HCCL再写回BF16 |
| Omni patch | 同类归约兼容、RMS残差基础实现、空条件/模态索引保护、indexed Norm/AdaLN/调制512行分块、异常栈保留 |
| compat | elementary SDPA query128分块；Attention QK/PV和四类投影scaled FP16；FP32缩放恢复及softmax，BF16权重/接口保留 |
| 原兼容入口 | SwiGLU基础实现、generic empty_cache转接NPU、VAE nan_to_num CPU往返，属于兼容回退并有开销 |
| 闲置encoder留CPU | 纯T2VA不用的vision/video encoder/audio encoder等每卡2.102388GiB参数留CPU |
| 阶段释放 | 去噪结束后DiT/text迁CPU并empty_cache，再执行视频/音频VAE，非逐层DLO |

AdaLN结果缓存不等于权重卸载。本次未启用AdaLN独立权重CPU卸载，也未启用小条件表先转FP32再Gather候选；不要打开没有打包的候选模块开关。数值检查、分层计时、投影诊断和9份局部CPU参考保留开启，不是去除检查后的最高性能配置。

## 7. 先冒烟：每个服务进程只发一条请求

终端A（八卡和18089端口需空闲），`/experiment-data`应已绑定到宿主实验工作目录：

```bash
cd /workspace/h3-prob
source env.sh
export MODEL_DIR=/models/MiniMax-H3/FL2VA
export ARTIFACT_ROOT=/experiment-data/experiments/h3-patch-validation
mkdir -p "$ARTIFACT_ROOT"
export H3_RUN_DIR="$ARTIFACT_ROOT/run-smoke-001"
bash optimizations-768p/start-recorded-single.sh > "$ARTIFACT_ROOT/run-smoke-001-server.log" 2>&1
```

终端B，等待health成功再提交：

```bash
cd /workspace/h3-prob
source env.sh
export ARTIFACT_ROOT=/experiment-data/experiments/h3-patch-validation
curl --fail http://127.0.0.1:18089/health
python scripts/smoke_request.py --output-dir "$ARTIFACT_ROOT/run-smoke-001/request" --timeout 1800
```

冒烟为TP8/textTP8/USP1、256×256、4秒请求、24fps、1步、seed73，历史输出107帧音视频。检查服务日志、placement、stage-release、request/validation.json；客户端检查解码、尺寸和finite音频。失败先保存日志，沟通来源、证据、方案及代价，得到确认再改实现或环境。

## 8. 重启后跑768P八步

冒烟完成后停服务，确认workers退出、显存释放，**不能复用原进程发第二条请求**。终端A重启同一启动脚本，改成新的 `H3_RUN_DIR="$ARTIFACT_ROOT/run-768p-001"`，服务日志名也改成 `run-768p-001-server.log`。

终端B待health成功：

```bash
python scripts/benchmark_baseline_tp8.py --output-dir "$ARTIFACT_ROOT/run-768p-001/request"
```

这条原客户端固定模型名 `/models/MiniMax-H3/FL2VA` 与端口18089，红狐狸森林prompt，1344×768、124帧、24fps、5秒请求、8步、seed1101、flow shift12、audio shift3、T2VA。DiT TP8、text TP8、USP1、ring1、eager、TORCH_SDPA、VAE tile256/overlap64/parallel8，原BF16/FP32模型加局部FP16。输出在request/output.mp4，完整解码结果在validation.json。

## 9. 实测、验证范围和限制

历史成功请求去噪2555.884秒（42分36秒），视频VAE383.976秒，音频VAE334.331秒，服务端推理3315.021秒（55分15秒），初始化333.397秒另计。完整124帧H264/AAC、无OOM，8rank×8step×50层完成，9份CPU局部参考通过。它们不等于全输出数学或画质等价证明。

阶段释放每卡allocated22.996063→9.284608GiB，减少13.711455GiB含缓存清理；同步搬运清缓存与记录每卡4.52～7.16秒，八卡并发不能相加。此前已有局部FP16但无阶段释放的同规格在VAE OOM。首步旧版20265.84秒、新版428.02秒的47.35倍是跨时段观测，缓存状态未受控，不能当补丁单项或端到端倍率。

仅验证纯T2VA单请求：误用闲置encoder会报错；去噪后DiT/text仍在CPU，下一请求前恢复未实现。异步隐藏搬运、持续服务、热VAE尚未验证。eager仍可能有torch_npu/CANN单算子准备，本仓库不含编译缓存，不能保证首次运行55分15秒。

本次精简不修改运行时数学代码、不改依赖版本和推理参数；当前仓库和Release仅提供补丁、脚本与说明，将基础安装来源写入README。只读/静态校验不等于全新容器重装验收；如上游下载、安装或测试有实际问题，应先保存现场并沟通，不自动修改算子、依赖、精度、并行、卸载或超时。历史Git提交未重写，既有本地实验归档保留。
