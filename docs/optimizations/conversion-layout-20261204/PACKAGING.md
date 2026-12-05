# 发布接入与验证边界

历史报告中的“尚未推送”和原实验路径是报告写作时状态。发布把已验收的 gate/affine 依赖收拢到 `compat/modulation_fusion/`，与原实验核心源码逐字节对照；保留原 square/mean/rsqrt，未启用失败的完整 Norm 归约原型。`tests/` 提供打包后转换、布局、故障注入及 hook 回归。原始 TP8 捕获张量、日志、trace 和媒体仍保存在实验机，报告中的完整实验命令依赖该本地归档。

新增 final Norm 接入同时覆盖根 compat 和原阶段释放启动器；不接入权重恢复、清缓存候选、固定树文本 Norm 或自动 readiness。单进程单请求限制保留。`H3_PROB_LINEAR_WEIGHT_METADATA` 仍默认关闭，不作为已验收优化启用。

Linear 输入展开 `H3_PROB_LINEAR_INPUT_CORE=1` 与标志批量归约 `H3_PROB_BATCH_FINITE_FLAGS=1` 仅通过局部/TP8 单层验收，默认关闭，未纳入 1213.542 s 的完整 8 步结果。

打包后重新执行路径路由、默认关闭、异常检查和算子回归；未额外重跑完整模型或新容器安装。正式检查结果记录在 `results/packaging-validation.json`。
