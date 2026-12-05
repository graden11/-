最新累积版本完整8步验收

1344×768、124帧、TP8、8步完整生成通过。去噪1213.542秒，完整服务端请求1399.720秒（不含330.382秒启动）。相对此前外围融合与Norm输入展开累积版本，去噪观测减少170.775秒（12.336%），整单减少182.076秒（11.511%）。原路径未重跑；这是历史单次结果比较，包含首次准备与进程/磁盘缓存状态差异，不是隔离各优化的因果收益。

本次开启全部已验收本地优化：native Attention、BF16 direct store、受保护局部FP16四类Linear、512行Linear块及输入复用、FP32条件gather、BF16 finite位检查、三段外围融合、Norm输入精确展开、Linear输出转换、MLP/QK布局、最终输出头Norm8192行分块。保留BF16接口、FP32数学与舍入边界、范围/有限值检查及解码前卸载。关闭权重恢复、诊断清缓存、额外精度参考和边界停止；未修改Attention内核。

| 阶段 | 此前累积完整运行 | 本次 |
| --- | ---: | ---: |
| 文本编码 | 21.842 s | 22.150 s |
| 去噪diffuse | 1384.317 s | 1213.542 s |
| 视频VAE | 123.875 s | 108.436 s |
| 音频VAE | 43.415 s | 46.403 s |
| decode含卸载/VAE | 170.719 s | 158.392 s |
| 完整服务端请求 | 1581.795 s | 1399.720 s |

decode嵌套VAE，不能重复相加。解码耗时变化不归因于去噪优化。首步约199.4秒，第二步约148.9秒，随后大致143～146秒。Norm2提交日志界定的rank0首个步骤间隔约19.3秒，之后约8～10秒，旧97秒等待本次未出现；此主机间隔不是独占设备耗时。

八卡各完成400次native主干Attention、59200次Norm输入展开，全部目标层/步覆盖。逐请求窗口核查八卡CANN run/debug plog，未发现out of memory或缓存回收重试记录；没有FloatingPointError或未恢复OOM。最终Norm分块的逐位精度来自此前真实首步8/8和局部21组，本次未执行额外参考，不能宣称完整视频逐位等价。

设备HBM15秒采样峰值rank0为31844MB，其他卡31626～31628MB；API峰值29138MiB。峰值仍高，保留卸载合理，不宣称显著减少整体显存。八卡均成功解码前卸载。

完整媒体校验：124帧H264视频，全部1344×768，时长5.166667秒；AAC音频每通道165600样本，全部有限，时长5.175秒；MP4大小5733879字节。客户端/服务端退出码0，源码快照hash核对通过。服务已停止，确认八卡释放后才启动下一项文本重放诊断。GitHub未推送，默认开关未改。

产物：

- `logs/cumulative-acceptance-20261204/full8/full8-audit.json`：完整审计、输出SHA256、底层日志SHA256、历史比较。
- 同目录`request/output.mp4`、`request/validation.json`、`request/status.json`：媒体和阶段计时。
- 同目录`source-snapshot/`、`parameters.json`、`effective-h3-environment.json`：复现配置。
- 同目录`full-allocation-failures-rank-*.log`、`native-attention/`、`norm-input-core/`、`stage-release/`：八卡覆盖及显存证据。
