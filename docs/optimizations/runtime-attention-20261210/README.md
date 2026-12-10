# v0.6：首次准备、运行时外围与Query64 Attention

这是基于v0.5（f0530b3）的v0.6预发布版本。包内包含可独立使用的运行入口和现有安装说明，保留旧版本选择。

硬件：8×Ascend910ProB，原始910/C100/SoC103；CANN9.1.0、torch2.10.0、torch-npu2.10.0.post4。没有将设备映射成910B/A2。

## 改动范围

- 首次准备：队列FP32文本RMSNorm、Refiner Q/K底层存储布局处理、指定CANN tiling辅助解释器跳过服务初始化。
- 外围复用：按运行时长度处理已支持的movement、BF16/FP32 Cast和RoPE；未覆盖所有隐式布局或转换。
- 去噪Attention：QK双缓冲前瞻、V预取、PV与独立Vector工作重叠、检查状态拆分、Query tile32→64。Key tile128和D128保留。
- 原有FP16保护路径、FP32在线归约/累加、BF16舍入边界、门控/Norm融合、转换布局和解码前权重卸载保留。

只收敛最终已测Query64生成器；不携带失败变体、实验生成链、原始trace或整份日志。没有加入省correction广播的组合、更深wavefront、VAE D64 Attention、batch2、NPU nan_to_num、全局关闭JIT、Graph或新的通信重叠方案。

## 运行与回退

在已完成根README安装的环境中：

```bash
cd /opt/h3-prob
export H3_PROB_VENV_PATH=/opt/.venv-h3-prob
export H3_RUN_DIR=/opt/h3-runs/v06-request-001
bash scripts/start-v06-single.sh
```

环境变量`H3_RUN_DIR`必须指向尚不存在的绝对目录，避免混淆测试产物。启动器开启全部本版累计优化与范围/有限值检查，使用Eager、TP8/textTP8/USP1及原VAE tile参数；CANN日志固定错误级别3。保留runtime缓存，不预热指定请求、不关闭JIT。

默认Query64缓存是`runtime/query64-attention/`，可用`H3_PROB_V06_CACHE`改到其他可写目录；CANN缓存是`runtime/cann-cache/`，可用`H3_PROB_CANN_CACHE_DIR`覆盖。包不附带机器相关编译缓存，首次使用仍会构建；预编译Norm指复用SDK的FP32实现，不表示仓库附送所有自研二进制。

回到v0.5时使用干净shell或先清除v0.6新增开关，再启动旧入口：

```bash
unset H3_PROB_PRECOMPILED_NORM H3_PROB_PRECOMPILED_NORM_LAYOUT
unset H3_PROB_COMPILER_MINIMAL_STARTUP H3_PROB_RUNTIME_MOVEMENT
unset H3_PROB_RUNTIME_CAST H3_PROB_RUNTIME_ROPE
export H3_RUN_DIR=/opt/h3-runs/v05-request-001
bash scripts/start-v05-single.sh
```

每个进程只处理一条请求。去噪完成后卸载DiT/文本权重到CPU以给解码腾空间，当前启动器不实现连续请求权重恢复。尚未重新验证参考媒体输入等其他任务。

## 完整8步数据

请求为1344×768、124帧、24fps、输入5秒、8步、seed1101、flow shift12/audio flow shift3。服务端请求和服务启动分开计时，decode已经包含视频和音频子阶段。

| 阶段（秒） | 灯塔49 tokens，已有规格缓存 | 制琴师46 tokens，新长度保留缓存 | 全空用户编译缓存 |
|---|---:|---:|---:|
| 文本编码 | 23.049 | 93.006 | 309.005 |
| 8步去噪 | 662.228 | 746.739 | 1657.459 |
| 视频VAE | 66.621 | 71.741 | 554.655 |
| 音频VAE | 44.653 | 51.513 | 660.703 |
| decode合计 | 114.900 | 127.208 | 1219.001 |
| **完整请求** | **805.465** | **974.148** | **3201.721** |
| 启动，另计 | 294.100 | 291.105 | 360.110 |

三轮都是新服务进程；不等同于常驻进程第二条请求。新长度请求仅改prompt字段，其余API参数与805秒轮相同，实际长度46与49不同；Query64新长度构建28.714秒计入请求。八卡每轮各400次长序列Attention，保护、媒体、源码快照及退出状态已审计。全冷源码运行包含固定算子与C++扩展首次构建，保留模型、SDK和OS页缓存。

数据来自实验服务入口；打包后的入口另外做集成验收，尚未在全新容器重新跑上述三条完整请求。全视频逐像素一致性未作声明。

## 独立性能与精度证据

Query64相对上一最快split_check_state，同轮单卡完整Attention436.350→385.536ms，降低11.65%；TP8完整层2549.204→2462.929ms，降低3.38%，12/12配对更快。它是同进程交错重放，不是12个独立完整请求；各阶段百分比不能相加。

既有局部验收覆盖0/1有效Key、奇偶/尾块、默认/0/负scale、异常Q/K/V与scale、FP32/BF16有效输出、非默认stream以及Query64扩展检查位图的定点溢出。Query分块改变每核任务分配，比较整体拒绝语义和有效输出，不宣称每核位图位置相同。

包内新测试入口：

```bash
source env.sh
python tests/check_v06_launcher.py --output /tmp/h3-v06-launcher.json
python tests/check_v06.py --output-dir /tmp/h3-v06-checks
```

若有历史真实QKV文件，可追加`--capture /path/to/real-qkv.pt`。该文件不随包发布。测试覆盖打包后的Attention与旧v0.5精确比较、保护、异步流、Norm及布局、movement、Cast、两种RoPE和回退；模型权重不参与这些局部测试。

[原始结果的精选摘要](results.json) · [包内源码来源](SOURCE_PROVENANCE.json) · [打包验收](packaging-validation.json)。原始大trace、视频及缓存仅在本地归档。

## 支持边界

Attention路由仍限定SoC103、无梯度、B1、BF16接口、head dim128、每卡1～8头、Q128～37760、K512～37760，以及连续有效Key前缀mask。不支持causal、GQA、任意非前缀mask等输入时保留原路径。内部数值保护拒绝会报错，不将异常吞掉。

新长度仍可能构建Attention和其他CANN对象。外围复用没有解决所有总长度特化，974秒和805秒均是具体条件下的一条实测，不是通用延迟保证。包维持源码发布，模型、wheel、缓存、视频、原始日志、失败实验和重复快照不上传。
