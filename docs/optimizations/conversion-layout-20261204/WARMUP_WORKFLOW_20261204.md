预热与缓存复用的当前可用流程

最新完整768P请求已实际预热1344×768、124帧、8步、TP8、原狐狸提示词，启动330.382秒，首个完整请求1399.720秒。不能把这条首请求的成本隐藏，也不能因已有磁盘缓存就把新进程称为热态。

当前持久化资源为项目`runtime/`（自研扩展、内核和锁文件）及`/root/atc_data/`（现有CANN缓存）。不要删除现有缓存；部署时连同源码与环境版本一起保留。`warmup_evidence.py` 从成功的完整验收目录生成规格与版本指纹，记录已测规格、依赖版本、计算开关和缓存位置；它不会移动/覆盖缓存或改变全局环境。

```bash
source ./env.sh
python experiments/conversion-layout-20261204/warmup_evidence.py \
  logs/cumulative-acceptance-20261204/full8
```

复用前核对SoC、CANN、torch/torch-npu、源码与计算开关，发生变化则重新建立对应规格证据。不能只按分辨率归类；还包括帧数、步数及时间表、TP、文本token长度、packed有效Key、dtype、stride、尾块。更换提示词可能改变token长度，长/短文本规格应分别计入首次准备预算。新增规格先在真实worker执行，并记录完整成功和真实耗时，再标记该worker的该规格已准备；磁盘编译缓存和进程内workspace/算子准备分开记录。

现有限制：解码前卸载仍保留，恢复默认关闭，用户已暂缓卸载/恢复研究。因此当前不能把一次完整预热成功后仍已卸载的worker标记为可持续接单，不能交付一个虚假的HTTP readiness闸门。`warmup-evidence.json`明确`readiness=false`：该完整测试worker已经退出，仅提供持久缓存与成功规格证据。正式同worker预热→服务接单流程仍需要现有驻留生命周期问题被解决；本轮不重新研究它。

此前256P顺序请求的首次/同提示词/换提示词耗时615.142/57.729/38.657秒只说明单进程缓存成本显著，不构成768P SLA。完整768P首请求时间和最新同规格结果均单列在`CUMULATIVE_ACCEPTANCE_FULL8_20261204.md`。不修改CANN JIT全局配置，不声称任意提示词已预热。
