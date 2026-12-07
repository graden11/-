# v0.5发布接入说明

以远端v0.4提交 `5900d7f235544d604b984636e583175604dd11d7` 的完整源码树为基础，
准备前逐个Git blob核对本地归档与远端一致；保留旧框架补丁、历史报告和全部已发布文件。

新增 `compat/native_attention/build_rowmax.py` 和 `build_optimized.py` 来自实测生成源码，
逐字节校验revision分别为 `8b7f0ef6a1`、`20eb7482c6`。原 `build_native.py`、
`native_operator.py` 及 `queued_native.cpp` 不变。

`optimized_operator.py` 将原实验的构建、注册及可选身份记录收拢为包内运行时，
继承原输入准备、保护检查、kernel提交、输出整理和BF16写回。构建仍以跨进程文件锁共享，
内核名由相同源码hash和heads/Q/K/valid Key确定。新增注册失败时注销已注册对象的清理。
路由按variant缓存模块及算子，不依赖实验目录，不提供诊断专用无检查或max重放路径。

`enable-v05.sh` 累积设置v0.4开关，再显式启用四项Attention最终版、Linear输入展开和标志批量归约。
`start-v05-single.sh` 保留纯T2VA闲置CPU放置、解码前卸载、原FP16范围保护和相同八卡服务参数，
清除额外同步计时与CPU参考，保留native调度和内核身份记录。
原v0.4启动配置文件不修改；当前每进程一条请求的限制不变。

完整768P测试来自原实验部署。本次打包后重新检查真实QKV的FP32/BF16逐位输出及完整标志、
异常输入拒绝、非默认stream、入口支持/回退、Linear输入及检查标志、八rank合成Attention和HCCL。
启动脚本用stub服务检查环境与参数，不执行模型，不声称这是干净安装或新包完整模型验收。
详细计数和状态见 `results/packaging-validation.json`。

报告仅归档精简JSON、来源SHA256和说明；宿主路径统一替换为部署路径，数值及计时保留。
不包含模型、媒体、真实捕获QKV、编译二进制或原始trace。
`SOURCE_PROVENANCE.json` 记录归档前后哈希以区分原始证据与路径脱敏文件。
通用历史审计的comparison仍针对旧狐狸基线；火车相同提示词对照必须采用
`results/train-repeat-comparison.json`，不能混用。
