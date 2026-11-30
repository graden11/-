# MiniMax-H3：Ascend910ProB 环境部署与适配补丁

本仓库用于 **8×Ascend910ProB、numeric SoC103、aarch64** 上的 MiniMax-H3 FL2VA 纯文字生成音视频（T2VA）。910B/A2 的部署方案仅作参考，本仓库保留独立的 ProB 硬件识别和兼容路径。

仓库提供补丁、运行时适配代码、启动脚本和版本清单。基础镜像、Python 依赖、三套框架源码及模型由使用者分别准备，不包含框架源码压缩包、wheel、模型权重、编译缓存、视频或原始实验日志。

2026-11-30 已按本仓库部署流程新建独立容器，完成依赖和框架安装、源码校验、八卡识别、服务启动及 1344×768 首个去噪步。本文首先说明部署；请求示例和验证边界放在最后。**当前启动方式适用于单请求实验，每个服务进程只处理一条请求。**

## 1. 组件与目录约定

### 1.1 固定组件

| 组件 | 本次部署使用的版本或来源 |
| --- | --- |
| 硬件 | 8×Ascend910ProB，SoC103，约 32 GiB/卡，aarch64 |
| 基础镜像 | `quay.io/ascend/cann:9.1.0-910-openeuler24.03-py3.12` |
| 容器系统 / Python | openEuler 24.03 LTS-SP3 / Python 3.12.13 |
| CANN / ATB | 镜像自带 9.1.0 / 9.1.0，ATB 组件 9.1.0.B150 |
| 宿主驱动 | 本机 26.1.0，通过只读挂载提供，不通过 pip 安装 |
| PyTorch / torch_npu | 2.10.0，运行时显示 2.10.0+cpu / 2.10.0.post4 |
| vLLM | 0.32.0，提交 `5df63a7203cdb9328d824a27b682e77c7b9928be` |
| vLLM-Omni | 提交 `5917730a4b02aedb44d374173cdc1b10484ccd52`，应用本仓库补丁 |
| vLLM-Ascend | 提交 `24487f4f48ee99cf45d86d1c504e645549b8c1ef`，应用本仓库补丁 |
| 模型 | [MiniMaxAI/MiniMax-H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) 的原始 FL2VA 分区 |

三套框架均需安装：vLLM 提供基础服务及并行层，Omni 提供扩散音视频流程，Ascend 提供 NPU 平台和通信适配。固定提交后再应用补丁，不以最新上游 `main` 替代。保留原 BF16/FP32 权重，不先转换成 FP16 模型。

`2.10.0+cpu` 是本次 torch 的运行时版本字符串；是否能使用 NPU 需要结合 `torch_npu` 导入和设备识别检查，不能仅由这个后缀判断。

### 1.2 路径分别在哪里

| 位置 | 示例路径 | 用途 |
| --- | --- | --- |
| 宿主机 | `/models/MiniMax-H3` | 模型来源，只读挂载 |
| 宿主机 | `/root/guojiangwei/experiments/h3-prob-data` | 日志与结果，创建容器前可改 |
| 容器内 | `/models/MiniMax-H3/FL2VA` | 服务和请求客户端使用的模型路径 |
| 容器内 | `/experiment-data` | 对应上面的宿主日志目录 |
| 容器内 | `/opt/h3-prob` | 本仓库、框架源码及兼容代码 |
| 容器内 | `/opt/.venv-h3-prob` | 独立 Python 虚拟环境 |

以下命令均为 Linux bash。标注“宿主机”的命令在 Docker 所在机器执行；进入容器之后的安装命令在容器内执行。每段按顺序执行，检查成功再继续。新终端需要重新设置变量并激活环境。

项目及 venv 保存在容器可写层，日志写入宿主挂载目录。停止或启动容器会保留安装，**删除容器会丢失未另行备份的项目和 venv**。已有 venv 及 editable 安装引用安装时的路径，不要直接搬目录。

## 2. 宿主机准备与容器创建

### 2.1 设置名称、模型及日志目录

宿主机执行；可以修改下面三个变量，保持后续命令一致：

```bash
export H3_CONTAINER_NAME=h3-prob-clean
export H3_MODEL_HOST_DIR=/models/MiniMax-H3
export H3_EXPERIMENT_HOST_DIR=/root/guojiangwei/experiments/h3-prob-data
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

### 2.2 准备镜像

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

### 2.3 创建容器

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

### 2.4 容器内预检

```bash
uname -m
cat /etc/os-release
/usr/local/python3.12.13/bin/python3 --version
npu-smi info
cat /usr/local/Ascend/driver/version.info
ls -ld /models/MiniMax-H3/FL2VA /experiment-data
```

本次预期为 aarch64、openEuler 24.03 LTS-SP3、Python 3.12.13，`npu-smi` 显示八张 910ProB。宿主系统和容器系统是两回事；本次宿主为 openEuler 22.03，容器系统来自基础镜像。

## 3. 获取补丁并安装 Python 依赖

以下均在容器内执行。需要能够访问 GitHub 和华为云 PyPI 镜像；不要从旧容器复制 venv 或已修改源码替代这些步骤。

### 3.1 拉取仓库并校验

`/opt/h3-prob` 必须尚不存在。若已有安装，先确认其用途，避免在原目录上覆盖或重复打补丁。

```bash
mkdir -p /opt
git clone --depth 1 --branch main --single-branch \
  https://github.com/graden11/-.git /opt/h3-prob
cd /opt/h3-prob
git rev-parse HEAD | tee /experiment-data/h3-prob-repository-commit.txt
sha256sum -c SHA256SUMS
```

预期所有文件显示 `OK`。`main` 后续可能更新，保存提交号用于记录实际安装来源。也可使用 Release 补丁包，但只能选一种方式建立目录；包内的校验清单仍须通过。Release 不提供基础框架源码、依赖 wheel 或模型。

### 3.2 加载 CANN/ATB 并创建 venv

```bash
source /usr/local/Ascend/ascend-toolkit/set_env.sh
source /usr/local/Ascend/nnal/atb/set_env.sh
/usr/local/python3.12.13/bin/python3 -m venv /opt/.venv-h3-prob
source /opt/.venv-h3-prob/bin/activate
command -v python
python --version
```

创建前确认 `/opt/.venv-h3-prob` 不存在；不要在旧 venv 中重新执行这一段。激活后 `command -v python` 应为 `/opt/.venv-h3-prob/bin/python`。CANN 的 Python 组件及共享库由 `set_env.sh` 提供，不从历史 `selfgz` 临时目录安装。

### 3.3 安装锁定依赖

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

## 4. 安装固定版本的三套框架

### 4.1 获取干净源码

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

### 4.2 应用两份补丁并检查身份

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

### 4.3 依次安装框架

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

## 5. 激活、组件检查及已知依赖问题

### 5.1 每个新终端都要激活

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

### 5.2 单独记录 pip check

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

### 5.3 模型路径与文件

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

## 6. 启动服务

### 6.1 先确认资源可用

在宿主机检查八卡和端口；host 网络意味着容器服务与宿主共用端口：

```bash
/usr/local/sbin/npu-smi info
ss -lntp | grep ':18089'
```

端口检查没有输出表示未发现该监听；八卡应无其他计算任务。不要直接杀掉不明进程，先核对其所属服务。容器即使处于 `running` 状态，也只代表保活命令在运行，不表示 H3 服务已启动。

### 6.2 终端 A：进入容器并启动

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
| 数值诊断 | 缩放保护、有限值检查、分层计时和局部 CPU 参考 |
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

## 7. 可选请求示例与服务停止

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

### 7.2 仓库内的 768P 客户端

使用新的服务进程和新的运行目录，例如 `run-002`；启动方法仍是第 6 节，需同步修改 `H3_RUN_DIR` 和日志名。健康检查成功后执行：

```bash
cd /opt/h3-prob
source env.sh
python scripts/benchmark_baseline_tp8.py \
  --output-dir /experiment-data/experiments/h3-patch-validation/run-002/request
```

客户端固定请求为 T2VA、1344×768、124 **总帧**、24 fps、请求 5 秒、8 步、seed1101、video/audio flow shift 12/3，红狐狸森林提示词。模型地址固定 `/models/MiniMax-H3/FL2VA`、服务端口 18089。只改服务端 `MODEL_DIR` 不会自动改变客户端模型字段。

该客户端会等待完整请求，**没有“首步自动停止”参数**。本机首步验收使用外部监视后停服，监视脚本未打包进本仓库，不把它作为上述命令的内置功能。完整运行完成时，媒体位于 `request/output.mp4`，检查结果位于 `request/validation.json`。

### 7.3 停止与重新启动

当前服务在去噪完成后把 DiT/text 留在 CPU，下一请求的恢复没有实现。每个服务进程只提交一条请求；结束后停止进程、确认八卡资源释放，再用新的运行目录重启。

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

## 8. 补丁职责与验证范围

| 文件位置 | 作用 |
| --- | --- |
| `patches/ascend-working-tree.patch` | SoC103 独立识别、绕开不适用的 AR 全局补丁、依赖声明调整、BF16 SUM 转 FP32 HCCL 再写回 |
| `patches/omni-working-tree.patch` | 归约兼容、RMS/残差基础实现、空条件索引保护、Norm/调制分块和异常栈 |
| `compat/` | Attention query128 分块、四类投影局部 FP16、数值保护、分层诊断、闲置 encoder CPU 驻留 |
| `compat/sitecustomize.py` | 加载兼容入口，包括基础 SwiGLU、empty_cache 路由、VAE nan_to_num 的 CPU 往返 |
| `optimizations-768p/` | 去噪后阶段释放及单请求启动器 |
| `requirements.lock.txt` | 独立 venv 依赖版本快照，框架源码另装 |
| `MANIFEST.json` / `verify_sources.py` | 上游身份及指定源码/运行时文件校验 |
| `SHA256SUMS` | 仓库文件完整性校验 |

小条件表先转 FP32 再 Gather、额外权重卸载、其他后端或未打包候选不属于本启动路径，不要自行开启相应实验开关。

### 8.1 本次已执行的验证

2026-11-30，补丁仓库运行版本 `3528f1240383e9ae0ab0fad8d9ead16e7de7ddb5`；本次更新部署文档不改变安装包版本、补丁或运行时代码：

| 项目 | 结果 |
| --- | --- |
| 新容器创建、镜像/挂载/设备 | 完成，与原容器关键配置匹配 |
| 锁定依赖 | 251 个版本逐项一致 |
| 三套固定源码及两份补丁 | 获取、应用、安装成功 |
| 指定源码及运行时身份 | 30 项匹配 |
| torch/torch_npu 及设备 | 2.10.0+cpu / 2.10.0.post4，SoC103 / 8 卡 |
| pip check | 10 项已记录问题，与旧容器输出一致，见第 5.2 节 |
| 新容器服务与 768P | 服务启动，八卡各完成 50 层及第 1/8 去噪步；随后主动停服 |

新环境的首步含首次使用开销，不能据此保证其他机器的耗时。CPU 局部参考和有限值检查只覆盖各自范围，不代表完整输出质量等价。新容器的完整八步、VAE、最终音视频和持续服务未验收；`MANIFEST.json` 中 `fresh_install_and_inference_verified: false` 保留完整推理尚未验收的含义，不应改成全流程通过。

### 8.2 安装或启动失败时保留什么

记录容器名称、镜像身份、仓库提交、当前命令、完整报错、包版本、源码校验输出和 `npu-smi info`。已有服务日志在 `/experiment-data` 下；`run-*` 目录同时保存 placement、投影诊断、分层计时和局部参考。

网络超时、包版本缺失、补丁不匹配、依赖声明冲突、设备识别失败和算子执行失败需要分别定位。不要把所有问题写成“环境不兼容”，也不要跳过失败后静默调整算子、依赖、精度、并行、卸载或超时。先核对来源与影响，再决定修复方式。
