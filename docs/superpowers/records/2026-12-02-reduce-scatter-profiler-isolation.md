# Reduce-scatter PMC 采集隔离诊断

当前 DTK 的基础 PMC 功能可用，但完整 rocSHMEM 两节点采集仍未成功。采集停滞可以在不运行 rocSHMEM、没有 GPU 间通信的程序中出现，不能直接把它当作集合通信算法死锁或硬件故障。

## 实测范围

独立 HIP 程序分配两个 4 MiB 缓冲区，执行 8 个简单读写 kernel，逐元素检查结果。它不包含 rocSHMEM 初始化、NIC 操作或 GPU 间通信。所有运行仅用于工具诊断，与 C28 CPU 构建重叠，不是 reduce-scatter 性能样本。

| 场景 | 采集方式 | 退出及结果 |
|---|---|---|
| bw61 单卡 | 无采集、普通 trace | 均退出0，数值正确 |
| bw61 单卡 | PMC READ，过滤 `pmc_probe` | 退出0；8条kernel，读写计数器非零 |
| bw45 单卡，同一APP | 无采集；同样过滤的PMC READ | 均退出0；PMC有8条非零读写计数器记录 |
| bw61/bw45 各8进程 | 无采集 | 16rank全部数值正确，退出0 |
| 同上，rank0/8采集 | PMC READ，不过滤kernel | 90s退出124；14个非采集rank与rank0完成，rank8未完成；rank0有8条计数器记录 |

两种单卡采集使用 `--hip-trace --trace-args --barrier --output-type 0 --flush-interval 1000 --exit-cleanup --pmc-read --pmc-type 3 --kernel-name pmc_probe`。MPI采集使用同一组选项但**没有**`--kernel-name`，因此并非只改变MPI一个因素；不能唯一归因于MPI或节点差异。超时后两个容器进程检查无探针残留。

## 可得结论与未解决项

- “hipprof没有PMC能力”不成立；已实际取得计数器数据，不能再用该说法解释原采集失败。
- 失败不必依赖rocSHMEM通信。尚需区分过滤条件、MPI继承环境、并发活动或其他时变因素；当前未证明具体工具或驱动缺陷。
- 本探针计数器不能替代reduce-scatter计数器。未得到原集合通信的有效PMC结果，不提供推测的带宽利用率或stall比例。
- 冻结基线普通HIP trace已独立复现8/16MiB数十毫秒kernel长尾，见[C27实测与诊断](2026-12-02-reduce-scatter-c27-measurements.md)。该长尾与PMC采集停滞是不同观察，不把它们合并为一个已证明根因。

## 身份与证据

所有日志位于 `tmp/logs/mlx5-rs-tuning-20261202T095446125Z/`；脚本及源文件位于对应 `tmp/scripts/rs-tuning-20261202T095446125Z/`。结果JSON包含完整命令、退出码和日志哈希。

- 单卡APP：`378fcc91099a6f60fce55f0f7a23f24dd5c452910c308e9a982dc62513b93289`，两节点相同。
- MPI探针APP：`50242d426ba82da9034682e490e2b229c55a8a29342b0f65d14ca9f0ad56ff40`；只增加按local rank选择HCU和rank完成标记。
- bw61单卡结果：`hipprof-pmc-probe-result.json`，SHA256 `6e10fb22fc306eff78630557c2127b0e09cd37205ea80bddf09494eabfab3d01`。
- bw45单卡结果：`hipprof-pmc-bw45-result.json`，SHA256 `8cb5c6ab47916c22b99ceaa4f0cf4f0b5df8347bf2c1b7bcc6ad88ee673b0136`。
- MPI结果：`hipprof-pmc-mpi-probe-result.json`，SHA256 `27ce67821ebb7d78bb8998dc8d7c12fb01c028fc15ace61ad5df93c4ae7f0c10`。
- bw61单卡CSV：`10efc2a568d73d0eeaee46ef99bffbe5b2a20c1fa56fb9c9c7a341d13a6e5af7`。
- bw45单卡CSV：`4f695908256ed568bb43e4273408d3e314b760d392574ec2f4954b6815115f18`。
- MPI rank0 CSV：`d7a1ad264b3350cf7315a9bd4c6ed71486bd33ec03aa7a74cf8f2a401f80b6ce`。

资源预检确认两节点八卡齐全且显存使用低于70%，MPI跨节点smoke通过。探针未按正式ABBA要求做全程资源资格认证，不将其数值用于性能验收。
