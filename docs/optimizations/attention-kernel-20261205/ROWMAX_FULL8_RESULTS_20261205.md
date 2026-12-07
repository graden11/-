# 精确行最大值优化：768P、TP8、8 步完整测试

完整生成、媒体检查和八卡覆盖验收通过。去噪 **799.751 秒（13 分 20 秒）**，
完整服务端请求 **970.135 秒（16 分 10 秒，不含启动）**。
相对最近一次累积完整测试，分别少 **413.791 秒 / 34.098%**、
**429.585 秒 / 30.691%**。

原路径没有重跑。对照是历史单次完整请求，进程与编译缓存状态不同；本次还开启了
此前已通过局部验收、尚未覆盖完整 8 步的 Linear 输入精确展开与检查标志批量归约。
因此以上是本次累积版本的完整观测收益，不能全部归于行最大值这一项。

## 请求与配置

- MiniMax-H3 FL2VA，1344×768，124 帧，24 fps，8 步，seed 1101。
- 与历史对照相同的狐狸穿过清晨雾林提示词；video/audio flow shift 12/3。
- 八张 Ascend910ProB；DiT TP8、文本 TP8、USP1、ring1；eager、TORCH_SDPA。
- 启用此前累积优化：BF16 direct store、受保护局部 FP16 四类 Linear、512 行分块、
  输入复用、FP32 条件 gather、BF16 finite 位检查、三段外围融合、Norm 输入精确展开、
  Linear 输出转换、MLP/QK 布局、最终输出头 Norm 8192 行分块。
- 本次同时开启 Linear 输入精确展开、检查标志批量归约。
- 新增 `--native-attention-rowmax row_native_transpose_tree_offsets`：
  原生 16 位位重排后做精确 FP32 行内向量树形归约，保留原七次跨 Key-group vmax。
- 保留 BF16 接口、FP32 数学与原舍入边界、范围与有限值检查。关闭额外数值参考、
  同步逐层计时和 profiler；内核计数不增加设备同步。
- 保留解码前 DiT/文本权重卸载，关闭权重恢复，没有清除编译缓存。

## 完整耗时

| 阶段 | 最近累积完整测试 / s | 本次 / s | 少用 / s |
| --- | ---: | ---: | ---: |
| 文本编码 | 22.150 | 21.783 | 0.367 |
| 去噪 diffuse | 1213.542 | **799.751** | **413.791，34.098%** |
| 视频 VAE | 108.436 | 95.250 | 13.186 |
| 音频 VAE | 46.403 | 44.582 | 1.821 |
| decode，含卸载和两种 VAE | 158.392 | 143.195 | 15.197 |
| 完整服务端请求，不含启动 | 1399.720 | **970.135** | **429.585，30.691%** |
| 启动至观察到 health | 330.382 | 340.118 | -9.736 |

decode 包含两种 VAE，不能重复相加。解码变化不归因于去噪行最大值优化。
完整请求还包含其他准备和输出封装。客户端含轮询、下载和完整媒体校验为 **975.574 秒**。
启动加服务端请求合计约 **1310.253 秒（21 分 50 秒）**；本次是新进程首请求，不能称为热请求。

进度条给出的去噪累计时间为约 13 分 18 秒；服务端 diffuse 还包含外层工作，
因此最终采用服务端 **799.751 秒**作为完整去噪口径。

## 步骤与覆盖

进度条累计时间精度为整秒，以下除首步直接显示值外，单步均为累计时间之差的近似值。
进度条右侧 `s/it` 是平滑值，不将它当作当前步骤耗时。

| 步骤 | 累计 | 单步约 / s |
| --- | --- | ---: |
| 1 | 02:44 | 164.70 |
| 2 | 04:20 | 95 |
| 3 | 05:50 | 90 |
| 4 | 07:19 | 89 |
| 5 | 08:49 | 90 |
| 6 | 10:19 | 90 |
| 7 | 11:48 | 89 |
| 8 | 13:18 | 90 |

此前稳定步骤约 143–146 秒；本次后六步约 89–90 秒。
首步与步骤边界仍有准备和其他工作，不能把单卡微基准收益直接乘层数与步数。

八卡均完成 50 层×8 步，即每卡 **400 次**主干 Attention，合计 **3200 次**。
每卡加载的 kernel `.o` SHA256 都与单卡九轮验收最快候选一致：
`71c90f9e99b89efd1fb44db7e574852ff72dbfa9147c39f704c53048b7c04a00`。
kernel 名称包含 revision `8b7f0ef6a1`，没有使用预存 max 或诊断 replay。

各 rank 的 Norm 输入展开记录均完成 400 个层/步节点、59200 次展开。
rank0 主机 Norm2 提交间隔的普通层中位数为 **1.687 秒**，步骤边界约
17.792、8.761、7.008、6.911、6.902、6.799、6.867 秒。
这些是主机提交间隔，不是同步设备单层时间或互斥编译耗时。

## 显存与一次恢复的分配失败

API allocator 峰值 **29786 MiB**，历史完整对照为 29138 MiB。
15 秒 `npu-smi` 采样 HBM 峰值：rank0 **32408 MB**，其余卡 **32644–32648 MB**。
采样可能漏掉瞬时峰值；API allocator 与设备 HBM 不是相同口径。
本次没有显存峰值下降的证据，显存余量仍很小。

按请求窗口检查八个 worker 的 CANN run/debug plog：rank0 在
`2026-12-05 07:58:35.824.240 UTC` 出现一次 **20971520 bytes（20 MiB）**物理分配失败，
紧接着 allocator 记录回收缓存并重新分配。时间位于去噪期间；其余七卡无对应失败记录。
没有此前 1640824832-byte 大 Norm 分配失败，完整请求最终成功。
不能表述为“没有发生过底层 OOM”，也不能仅凭这次累积运行确定是哪一项优化造成显存变化。

证据保存在 `full8/full-allocation-failures-rank-0.log` 和
`full8/memory-retry-excerpt.txt`。原审计计数器匹配到一条驱动 OOM；补充摘录保留了紧邻的
allocator 回收重试记录。rank0 的 run/debug plog 路径与 SHA256 已写入 `full8-audit.json`。

八卡均在 VAE 前把 DiT/文本权重移到 CPU。rank0 卸载用时 **3.345 秒**，
allocated 从 26953063424 B 降至 12230500864 B。按此前约束继续保留卸载，未研究取消卸载。

## 输出与复现证据

- API completed；客户端、服务端、完整测试监督进程退出码均为 0。
- MP4 **5620450 bytes**，H264 视频 124 帧，全部 **1344×768**，时长 5.166667 秒。
- AAC 音频每通道 165600 样本，全部有限，时长 5.175 秒。
- 输出 SHA256：`72eddb10a37220acf5c2ab1b9bce2390a0d8e6c3a8cba1de0e4f394dc60289c8`。
- 10 项路由/语义回退检查通过；最快候选此前 21 项精度与行为验收通过。
  本次未运行额外完整视频数值参考，因此不宣称两次完整视频逐像素一致。
- 75 项源码快照哈希一致，运行后工作文件也与快照一致。原始
  `build_native.py`、`native_operator.py`、`queued_native.cpp` 哈希保持不变。
- 服务关闭后八卡均无运行进程，确认文件为 `full8/npu-final-verified.txt`。
- 退出阶段的 TBE 管理线程 EOF 日志出现在已完成生成后的清理阶段，服务端正常退出，
  不当作已完成生成的数值错误。
- GitHub 没有推送；新行最大值路径默认关闭，只有显式参数开启。

结果目录：`logs/rowmax-full8-20261205/`。

- `full8/request/output.mp4`、`validation.json`、`status.json`：视频、媒体验证与阶段时间。
- `full8/full8-audit.json`：八卡覆盖、底层日志来源与哈希、显存、历史对照及输出哈希。
- `full8/parameters.json`、`effective-h3-environment.json`、`source-snapshot/`：实际参数和源码。
- `full8/rowmax-kernels/`：每卡 kernel 哈希及 400 次调用证据。
- `full8/native-attention/`、`norm-input-core/`、`stage-release/`：调度覆盖与卸载记录。
- `integration/`：真实路由与回退检查。

使用新的输出目录复现完整请求：

```bash
source ./env.sh
export PYTHONDONTWRITEBYTECODE=1
python -u run_768p_experiment.py \
  --output-dir logs/rowmax-full8-recheck \
  --num-inference-steps 8 --npu-sample-interval 15 --performance-mode \
  --nonfused-profile --attention-group-output --attention-direct-store \
  --native-attention --native-attention-rowmax row_native_transpose_tree_offsets \
  --bf16-finite-bits --batch-finite-flags --modulation-fusion all --norm-input-core \
  --linear-output-core --linear-input-core --mlp-layout-core --qk-layout-core \
  --final-norm-chunk-rows 8192
python -S experiments/conversion-layout-20261204/audit_full8.py \
  logs/rowmax-full8-recheck \
  --reference logs/cumulative-acceptance-20261204/full8/request/status.json
```
