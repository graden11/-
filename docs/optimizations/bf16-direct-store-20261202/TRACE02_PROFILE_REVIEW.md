# 第二层profile离线解析与核对

用户已授权独立普通进程调用现有torch_npu官方analyse接口。解析在原始profile的独立副本执行，耗时70.431秒，进程正常退出0；没有重跑模型、修改profiler schedule或依赖。

## 已核实的算子证据

采集范围为rank0、step1、blocks.1。trace_view.json包含自定义标记h3_step1_layer2_blocks1_direct_store，CPU范围5.615222秒，与原同步block计时5.614215秒相符。导出832470个trace事件及21594条设备kernel记录。

- 295个prob_bf16_store写回kernel均为设备0的AI_CORE，全部位于第二层自定义范围内；host桥接cpu_op恰有295次，与本层运行日志一致。
- 写回kernel设备执行时间合计4755.13微秒（4.755ms），单次中位数16.13微秒。这只统计设备kernel执行，不能代替Python/排队/检查/同步或整个Attention耗时。
- 同步Attention范围2.206771秒，包含590个BatchMatMul（295个QK、295个PV），其FP16输入由host算子shape/dtype记录及保留源码相互印证。
- 整层未发现FP32→BF16的PV块形状[1,7,128,128]输出Cast；Attention同步区间内aten::cat为0。整层其余4次aten::cat发生于Attention前，不把整层ConcatD/Pack全部算作输出拼接。
- 整层仍有4403个AI_CPU Cast和1780个AI_CORE Cast，涉及投影、缩放、输入转换、检查等。可见1个完整形状FP32→BF16 Cast发生于首个输出写回之前；本报告不把它归为逐块PV输出转换，也不宣称整层没有Cast。

kernel名称均带s0，是复用注册binary的名称；实际目标偏移通过每次enqueue的运行时参数传入，不能根据名称推断295次都写到首块。

## 证据边界

采集时已有RECORD状态停止warning。离线解析又提示4条memory record不完整，且没有标准ProfilerStep节点，相关step_trace_time/通信step视图不能作为完整去噪步计时。当前自定义层scope、295次host调用和295个AI_CORE设备记录相互匹配，支持本层算子验证；不证明每条内存事件完整，也不将内存trace当作完整峰值来源。

没有同条件旧路径第二层trace，不给出整模型加速比。原同步数值检查保持开启、首步通过，仍不等于已完成全8步质量验证。无需为了本次算子结论改schedule或重跑模型；本轮未做这些修改。

## 产物与保存

原始run-trace-02/trace保持逐SHA256不变。解析目录130个文件从容器复制宿主并逐SHA256核验，见trace02-offline-copy-verification.json。

- trace02-offline-analysis/*_ascend_pt/ASCEND_PROFILER_OUTPUT/trace_view.json：Chrome/Perfetto trace，195202872字节。
- 同目录kernel_details.csv、operator_details.csv、op_statistic.csv：设备与host算子明细。
- trace02-offline-analysis/custom-store-kernels.csv：筛出的295条写回记录。
- trace02-offline-analysis/cast-shape-summary.json：按输入shape/dtype/core归类的Cast计数。
- trace02-profile-review.json：结构化核对结论及限制。
- trace02-offline-analysis.log及副本logs/：解析原始日志。

八卡仍无任务。完整8步未启动。
