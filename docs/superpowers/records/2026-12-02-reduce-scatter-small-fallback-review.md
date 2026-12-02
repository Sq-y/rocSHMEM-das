# 小消息 fallback 单点修复审查（未应用）

状态：等待修改边界例外；补丁尚未部署，尚未验证性能收益。

## 当前阻塞证据

C25两接口各5组资源合格ABBA已完成，每版本各10条完整曲线。设备1/2/4/8MiB中位数为88.010/96.300/101.870/104.185 GB/s，四个硬性门槛通过。

但设备16B在五组中的吞吐分别回退6.421%、6.532%、5.345%、6.730%、5.226%，合并中位数回退6.214%，未满足其他有效小消息不稳定回退超过5%的要求。该尺寸不进入hybrid；不能只用四个大消息点通过关闭调优。

完整曲线及全部样本见[实测记录](2026-12-02-reduce-scatter-c25-measurements.md)。4B、512B合并回退分别5.154%、5.114%；4KiB第四组回退20.223%的数据也完整保留。

## 已确认的独立代码风险

- `src/gda/collectives/reduce_device.hpp`中`reduce_scatter_wg_das`原fallback由全WG调用`get_qp_index(pe, wf_info)`。
- `src/gda/queue_pair.hpp`中`ActiveWFInfo(ThreadScope::wg)`的logical lane通过每个wave的活动掩码计算；512线程、wave64时，八个wave各自有一个logical lane0。
- `src/gda/context_gda_tmpl_device.hpp`中`get_qp_index`在logical lane0执行非原子的`qp_counter[pe]++`。因此同WG的多个wave leader可并发更新同一计数器。
- `src/gda/context_gda_device.cpp`的`internal_putmem_nbi_wg`在NIC路径只有WG thread0使用QP索引；IPC路径不使用它。限制选择动作到WG thread0符合此调用契约，其他lane仍参与需要全WG执行的IPC copy。

该风险在冻结基线已存在。**尚未证明它是当前性能回退根因。** 修复后的正确性、生成代码和同参数ABBA都必须重新验证；不承诺这一补丁一定消除回退。

## 具体补丁

只改设备入口内部这一处调用，不改主机on-stream、`internal_try_reduce_scatter_wg_proxy`、共享QP/provider或公共API：

```diff
-        int qp_index = get_qp_index(pe, wf_info);
+        // Only the WG leader submits NIC work and advances the QP counter.
+        const int qp_index = is_thread_zero_in_block()
+                                 ? get_qp_index(pe, wf_info) : 0;
```

可应用补丁位于`tmp/scripts/rs-tuning-20261202T095446125Z/review-only-small-qp.patch`。原语句调用范围CPU模型记录8次选择而期望1次，退出1；草案只选择1次，退出0。该模型仅检验调用范围，不模拟GPU竞争时序。

## 为什么需要例外确认

[已批准计划](../plans/2026-12-02-reduce-scatter-performance-tuning.md)规定“实际优化只在 hybrid_reduce_scatter_wg_nopxn 与 RS 私有 helpers”。此处位于未进入hybrid的既有fallback，超出该严格边界。现有优化、测试和同步授权不等同于允许改动此处；批准前保持未应用状态。
