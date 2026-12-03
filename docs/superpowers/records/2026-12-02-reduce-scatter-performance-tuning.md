# Reduce-scatter 性能调优执行记录

计划：../plans/2026-12-02-reduce-scatter-performance-tuning.md

状态：执行中，尚未完成性能目标。日期：2026-12-02（Asia/Shanghai）。

## 基线与边界

- 分支 perf/reduce-scatter-optimization，HEAD 09421a5；沿用用户指定的现有工作目录及固定远程部署目录。
- 本轮开始时已有 .gitignore、reduce_device.hpp 修改及 .agents/skills、tests/unit 未跟踪内容；不重置、不打包进新改动。
- 冻结 513 个已跟踪源/构建/测试文件，快照 tmp/scripts/rs-tuning-20261202T095446125Z/baseline.json。
- reduce_device.hpp SHA256：337304d0e196d72c1d9ff6ec57d20ba08ce473ee362774ff36498749cb50e57f。
- 既有远程应用 SHA256：51b73743d4bf50599a8c19b64d540c8bef0bb488b8b32e6b6c38d021164932b9；库 48f80cde842097a1ac8725aeb90f73eae0d1e427edaf18bb36d455b58f0c052f。本轮连接后重新读取一致。
- /opt/dtk 解析到 /opt/dtk-origin，dcc 25.10.0-0，Clang 17。

## 执行决策

1. Ruling：保持当前专用分支/工作目录，不新建 worktree——用户任务延续已有未提交优化，远程技能固定本地路径；冻结快照和限定文件维护隔离，代价是必须防止并行修改混入。
2. Ruling：暂不提交未测 kernel 候选——先完成用户计划要求的当前版本基线与定位；没有测量不能证明哪个候选有效，代价是资源阻塞时优化不能交付。
3. Ruling：新增离线验收辅助工具只判定数值与输入完整性——ABBA、资源、正确性、无突降均需外部证据，工具固定 overall_accepted=false，代价是最终验收不能一键自动认证。
4. Ruling：Windows 下进度和证据使用既有忽略的 docs/tmp 目录——不改用户 .gitignore，不依赖 Bash 的 SDD 辅助脚本；保留相同的计划身份和任务状态。

## Task 1 进度

- 已保存批准计划，冻结本地源码和基线差异。
- 首次沙箱 SSH 被拒绝；升级到批准的网络执行后两节点曾超时。稍后重试两节点连接成功，不能把此前超时当成当前阻塞。
- 首轮资源预检：两节点各 8 HCU、10 mlx5；bw61 显存 0–2%，bw45 60–66%，均 <70%，瞬时 utilization 0%。bw45 存在外部占用，预检通过不代表完整测试窗口合格。
- 已执行 DCU KB Python CLI 检索并读取 Hygon hipprof guide。结果支持 --hip-trace/--trace-args/--barrier 时间线定位；没有检索到足以证明当前 quiet/HDP 物理根因的直接材料。
- 两节点各 513 个冻结文件 SHA256 一致；构建与测试脚本经 staging 校验同步，确认共享部署树及两容器最终哈希。
- 正常 build/ 构建 exit 0，GDA_MLX5=ON、GDA_SHCA=OFF、BUILD_FUNCTIONAL_TESTS=ON；应用/库哈希保持冻结身份。
- 主机/设备两侧本轮基线均 exit 0，完整曲线已下载并核对远程 SHA256；资源日志保留。这是本轮先导基线，不是 5 组 ABBA 验收。

| 接口 | MsgSize | 本轮 BusBwAlignRccl (GB/s) |
|---|---|---:|
| 设备 | 512 KiB | 55.58 |
| 设备 | 1 MiB | 65.16 |
| 设备 | 2 MiB | 73.57 |
| 设备 | 4 MiB | 79.65 |
| 设备 | 8 MiB | 82.38 |
| 主机 | 4 MiB | 31.21 |
| 主机 | 8 MiB | 2.77 |
| 主机 | 16 MiB | 2.44 |
| 主机 | 32 MiB | 73.35 |
| 主机 | 64 MiB | 85.58 |

设备四个硬目标尚未达到；主机 8/16 MiB 低谷复现。命令完全沿用计划，设备侧没有 -single，主机侧保留 -single。

## 本轮 hipprof 定位

外部 hipprof 只包装 rank 0/8，标准 505 参数不变；exit 0，两个 trace 各约 102 MB，各有 750 个目标 kernel，符合 25 尺寸 × (10 预热 + 20 计时)。按时间顺序分组，仅分析各组后 20 次；这是诊断时间，不替代无插桩性能。

| PE | 主机 MsgSize | kernel 平均耗时 (us) | kernel 最大耗时 (us) | kernel 间隙占比 | launch API 中位耗时 (us) |
|---|---|---:|---:|---:|---:|
| 0 | 8 MiB | 26800.92 | 190161.06 | 0.0482% | 4.810 |
| 8 | 8 MiB | 26807.80 | 190164.88 | 0.0413% | 2.057 |
| 0 | 16 MiB | 104614.56 | 167123.00 | 0.0125% | 4.905 |
| 8 | 16 MiB | 104616.92 | 167123.77 | 0.0108% | 2.274 |

结论：这次 trace 的低谷主要在 GPU kernel 内，不是主机 launch API 或 kernel 间隙主导。kernel 内仍包含 context 生命周期、准入与实际通信，不能据此把全部开销归因给 SMALL READ，更不能宣布 NIC/驱动根因。

hipprof-analysis.json SHA256：43e817ca002d6a165d0def6d33a40f282bbe99173bdf777affaacd7711184364，含完整 25 点逐调用样本与两份 trace 哈希。

## 独立阶段诊断与专项校验准备

- 生成 588 文件诊断副本，仅修改其中 reduce_device.hpp 的 RS 私有区域；正常生产源码仍为冻结哈希。
- source-phase 逐文件 staging/hash/mv 发布；独立目录 build-rs-phase-20261202T095446125Z，单独 install prefix。两节点运行前 verify-phase.py 核对全部副本及正常源码。
- Small 路径记录 p0 准入、p1 本地输入握手、p2 TX 归约/发布、p3 ready、p4 READ 提交、p5 本地 partial、p6 drain、p7 HDP/acquire、p8 merge/consumed、p9 ACK/drain、p10 最终 join；Pipeline 暂仅记录准入和其余总耗时，不冒充逐阶段分解。
- 诊断构建进行中；用户中断后复用原进程，没有重新构建。暂未运行阶段校验。
- 已准备独立 rs-correctness.cpp：6 类型与支持操作、按 PE/元素/调用/WG 变化输入、浮点分数、每次调用校验、非对齐与延迟 rank；标准测试器未改。该辅助程序仍待编译及实际运行，不能据源码声称覆盖通过。

## 新增离线工具与审查修复

scripts/functional_tests/reduce_scatter_acceptance.py 解析固定 149/505 完整曲线；检查尺寸集合、工作量、16 PE 带宽换算、有限非负值、成功退出及原始日志 SHA256；输出各点全部样本/中位数/min–max，逐点比较 ≥88。不将数值通过标记成整体验收。

tests/unit/test_reduce_scatter_acceptance.py 为 CPU 工具测试，不是 collective/GPU 正确性测试。已运行 19 项通过。

- 测试先于工具建立，首次因工具不存在而导入失败；这只是基础设施缺失，不宣称算法 RED→GREEN。
- 随后新增两个行为回归测试，实际观察到“历史标记丢失”和“输出可覆盖原日志”断言失败；修复后 19/19 通过。
- 已重读并校验旧单次曲线哈希；设备 1/2/4/8 MiB 为 64.24/73.67/78.92/82.54 GB/s，工具正确判为未达标。这是历史样本，非本轮重测、非正式基线。
- 独立只读复审已返回 5 类证据完整性问题，均已修复；新测试实际复现 6 个失败断言。硬链接测试在沙箱中因操作权限失败，随后在批准的沙箱外执行全部 25 项测试，exit 0。

| 审查项 | 修复 | 验证 |
|---|---|---|
| 输出硬链接绕过路径保护 | 报告使用 exclusive create，不覆盖任何既有文件 | hard-link output 测试通过 |
| 同一日志复制后重复计票 | 除重复路径外还拒绝重复内容 SHA256 | copied-log 测试 RED→GREEN |
| 诊断文本冒充完成标记、列重排 | 独立完成行、严格顺序表头、所有测量位于表头与完成行之间 | marker/header 测试 RED→GREEN |
| 退出状态没有哈希 | 强制 exit_sha256，记录状态文件身份，拒绝重复状态路径 | 状态修改测试 RED→GREEN |
| stdout 丢失历史标签 | JSON 文件和 stdout 均保留 historical_only | 历史标签测试 RED→GREEN |

复审未判定 GPU 性能、ABBA、资源隔离、正确性、ISA 和无突降：这些明确保留为硬件验收项，不因本地工具通过而关闭。旧汇总文件保留；修复后新结果为 historical-*-reviewed-summary.json。

## 证据位置

- 本轮脚本与快照：tmp/scripts/rs-tuning-20261202T095446125Z/
- 本轮本地/远程日志：tmp/logs/mlx5-rs-tuning-20261202T095446125Z/
- 计划与记录在既有忽略目录 docs/，尚未纳入 Git；原始证据保留，不改历史文件。

## 待完成

当前版本基线和外部 hipprof 已取得；尚待 kernel 私有阶段证据、SMALL READ/大消息候选、设备正确性与 ISA、双侧各 5 组正式 ABBA、消融、四点 ≥88 和无未解决异常低谷、最终部署及报告。上述尚未取得证据的项目不得标记通过。

## 2026-12-02 继续执行：诊断结果与 C1

- 正常基线二进制和静态库已归档到 build-rs-baseline-20261202T095446125Z；baseline-artifacts.json 保存 SHA256 和动态依赖。
- 阶段诊断构建完成，两次主机正确性运行 exit 0。首次合并 stdout 少 10 条；第二次 PRTE 分 rank 输出仍存在跨 rank 截断前缀及少量缺行。解析器拒绝把缺失组计入统计，phase-analysis-partial.json / phase-analysis-second-partial.json 明确 complete=false，原始日志保留。首次 8/16 MiB 全组齐全。
- 两次诊断均显示 SMALL READ 的 read_drain 有约 2.5M ticks 长尾，merge/consumed 与 ACK 等待传播明显；HDP/acquire 为几十 ticks。辅助校验查询 16 个 HCU 的 wall_khz 均为 25000（即 25 ticks/us），约 2.5M ticks 对应约 100ms；该频率在校验运行查询，不冒充诊断内同时采集。插桩数字不作正式带宽。
- 独立校验器 v1 在 MPI/UCX 初始化阶段遇到 ibv_create_ah 超时；已仅终止自身作业并保留 exit 143。v2 改为标准测试器既有 PMIx unique-ID 引导，不改全局网络配置。设备 int/SUM 256KiB×16 WG、主机 int/SUM 8MiB 各 5 次变化输入，16 PE 全部 errors=0 / exit 0。
- C1 只修改 RS 私有常量和 small_wg/helper：READ 128KiB、每 WG 在途深度 1；全量 TX 预归约及最终 ACK 生命周期不变，每窗口 READ 与对应本地 partial 重叠，完成/HDP/acquire 后合并。此限制不是跨 WG 全局预算。大消息 pipeline、准入及上层接口未改。
- C1 源码 SHA256 c81aa1fe5e2dce092f3ed88b4577d976c91560549697820ac98057adacc1925a，快照与相对冻结基线 diff 已保存，两节点同步一致。源码暂存目录由诊断安装遗留为 root，恢复挂载用户归属后重试成功；没有扩大权限位。
- 候选构建使用原 build/ 的 rocshmem 静态目标，再按原 link.txt 链接冻结的标准测试对象、校验对象；对象前后哈希必须一致。独立候选目录保留产物。避免重复生成不参与本次 RS 测试的 bitcode tester HSACO；最终交付仍需完整构建检查。
- C1 目前编译静态库完成，链接中，尚无候选正确性/性能结论。下一步先顺序执行变化输入、分片尾部/非对齐/延迟 rank、多 WG 独立 team 的试验，再固定参数双接口完整曲线。

## C1 试验结果与异常保留

- C1 完整构建/链接 exit 0；标准 APP SHA256 f8845db2aa63bc53795b78b3ae2d769b3304ad8bdb7dc5a1e288920bc378849e，库 695c7338f355954c16c52a8f1587627c9441b5c1f49cdd0be14d440825c5f640。build-c1-read128-window1.json 保存冻结对象逐个 SHA256，链接前后未变。
- 7 组变化输入正确性全部通过（每组 16 PE，5 次调用）：设备 int/SUM 256KiB；float/SUM 512KiB+4B 且偏移 1；float/SUM 1MiB pipeline；主机 int/SUM 8/16MiB、float/SUM 32MiB；设备 double/MAX 128KiB+8B、偏移 1、延迟末 rank。不是完整正确性验收。
- 首次主机性能在 8MiB 行后持续无进展，8MiB 已输出 10.95GB/s，但后续曲线不完整；只精确匹配本轮 C1 可执行文件及完整参数终止自身作业，exit 143，原始日志 SHA256 f7def311e9eedea32e1e45f2820c98eeff248548e5cf0072dcebdd732b4d9a58。该样本不纳入带宽验收，停滞原因未关闭。
- C1 设备完整曲线 exit 0：512KiB 55.76，1/2/4/8MiB 64.73/73.53/79.34/82.09GB/s；大消息未改变且均未达标。
- 随后按时间顺序复测冻结基线主机、C1 主机，均 exit 0；基线 8/16/32/64MiB 3.71/2.53/44.76/84.58，C1 为 5.87/2.88/73.19/85.87GB/s。首次停滞未复现，不据此宣称已修复。两版本低谷仍在；尚无正式资源资格认证，也不是 ABBA。
- C2 仅把 READ 分片改为 64KiB，窗口深度仍 1，大消息 pipeline 不动。源码 06e039c22c4b6492026c7f0d56a47a6176c11db6c268950f9f62f8d7a8663836 已双节点同步，正在链接。
- 基线 dccobjdump 已提取 gfx936/gfx938 的设备 float/SUM 调用体和主机 int/SUM kernel，共 4 份 ISA；私有 helper 已内联，不能按原 helper 名称宣称提取成功。首次 llvm-nm 路径不存在以及随后空 helper 选择均保留为诊断工具失败，改用已确认 /usr/bin/nm 及实际入口符号后取得完整 ISA。
- gfx936 设备调用体可见 flat_load_dwordx4、v_pk_add_f32，同时有动态 s_set_gpr_idx_on 和逐路 vmcnt(0) 等待。后续考虑消除动态索引/提升寄存器累加并行性，但还需 CFG 路径归属及性能消融，尚未更改。
- DCU KB 两次补充检索没有给出可直接证明本项目 NIC 完成/可见性的供应商规则；DeepEP 源码展示 quiet/fence/信号的区分，不能代替本实现证明。因此保留既有 HDP/acquire 和 read-after-write 依赖，不凭通用建议删等待。

## C2 首轮性能与连续监控

- C2 APP SHA256 74390585b200ead02a5324d4701f7dbeed19a9b9c74b0d1768381fa3b9135e0c，库 6fd01dcb8d7fe23311fa6c3f360af257bcc99a0488f9fb086a0b036bb92d1d07；7 组专项正确性（同 C1）全部 16 PE errors=0，exit 0。
- 主机首轮完整曲线 exit 0：4/8/16/32/64MiB 为 31.37/46.93/62.75/73.52/86.13GB/s，首次未观察到 8/16MiB 低谷。两节点各 24 个 1s KFD 样本，最大间隔约 1.0011s，采集无错误，外部进程 CU 占用均为 0，SMI 查询均 exit 0；不是正式验收。
- 设备首轮 exit 0，但 512KiB 为 22.33GB/s（基线 55.58），形成新的可疑低谷；1/2/4/8MiB 为 64.04/73.38/79.13/82.33，均未达标。须复测/定位，不能以主机收益忽略设备侧异常。
- 新增整组连续物理主机监控：记录 own/foreign 进程 CU、VRAM、evicted_ms、faults，1s 样本，10s SMI，起止时间/脚本哈希；不因闲置进程存在而拒绝运行。物理主机 Python 3.6 不支持 subprocess text=True，实测失败后改为 universal_newlines=True；双节点 3s 采样回归通过。首次失败日志保留。
- 主机 ABBA pilot 按 A/B/B/A 顺序执行：前 3 次 exit 0，最后冻结基线 A 停在 8MiB 后，300s timeout exit 124，controller_exit=1。整组不计正式验收。基线也会停滞，因此不能把 C1 首次停滞仅归因于新窗口代码；问题仍未解决。
- 正在执行设备 ABBA pilot，复核 512KiB 低谷；后续监控追加 mlx5 hw_counters 原值，寻找传输重试的相关证据。共享 provider/QP 配置仅只读，不修改。

## C2 ABBA pilot 复核

主机顺序 A/B/B/A：A1 的 8/16/32/64MiB 为 3.56/2.51/74.36/70.77；B2 为 46.91/62.49/73.39/81.42；B3 为 46.84/62.85/73.71/86.22；A4 在 8MiB 后超时。两节点各 381 个 KFD 样本，无读取错误、无外部 CU 活动。超时基线未剔除历史，整组不计正式验收。

设备 ABBA 四次均 exit 0，按 512KiB、1/2/4/8MiB 顺序：
- A1：48.24 / 59.31 / 70.95 / 76.48 / 80.33。
- B2：54.84 / 64.02 / 73.02 / 79.26 / 82.47。
- B3：55.74 / 64.41 / 73.81 / 79.32 / 82.56。
- A4：55.84 / 64.26 / 73.35 / 79.26 / 81.94。

C2 首轮 512KiB=22.33 的低谷未在本组复现，仍作为异常长尾线索保留，不宣布排除。设备大消息全部未达标。

新增 hw_counters 后，两节点所读 300/320 个计数器在组首尾无增量，无读取错误；这些暴露计数器没有变化不能证明 NIC 没有任何重试。KFD 未记录外部 CU 活动；bw45 最大采样间隔约 1s，bw61 慢查询造成最大 7.52s 间隙，故此组仍仅作 pilot，不宣称满足完整资源资格。正在将慢查询与 KFD 采样解耦。

C3（READ256、窗口1）源码 617f3ab3c392599a9a6cc01b66195af07ae73d2e90fa4c76e9dbafc1ba187eb3 已同步；静态库完成，链接中。后续继续单因素 READ 分片/窗口对照，再进行大消息本地归约优化。

## C3（256KiB × 1）

- 构建、7 组专项正确性和两接口完整曲线均 exit 0。
- 主机 4/8/16/32/64MiB：30.98 / 1.29 / 2.15 / 56.61 / 86.28GB/s。低谷比 READ64 明显严重，不晋升。
- 设备 512KiB、1/2/4/8MiB：57.25 / 64.09 / 73.34 / 78.56 / 81.68GB/s；四个硬目标均未达标。
- 新监控已将 KFD 采样、慢查询、文件写入分离。两节点 12s 预检及本次两接口采样均无错误；本次最大 KFD 间隔均约 1.0011s，无外部 CU 活动。原先 7.52s 采样间隙的旧记录保留，不追溯改写。
- C4 以 C2 为对照，仅将 READ64 在途深度从 1 改为 2；源码 40bb86263bdf81ce276ea9ae52207c6847d67a1293c404d98e1df0f57defd3a0 已双节点同步，构建中。
- 大消息草案 C7 只对 pipeline 中 local_size==8 的归约使用编译期固定边界，其余拓扑及 SMALL 保持泛型实现；草案源 fd2c2a5036cabd053d7d426ec47fbaf3bb3967410b676a32d8e7f08b7cc83889，仅保存在本地 tmp，未部署/未验证。依据是已读取基线实际 ISA 中的动态索引与逐路等待；不宣称收益。

## C4 与设备阶段诊断

- C4（READ64 × 2）构建、7 组专项正确性和双接口曲线全部 exit 0。APP 357eb428965037302c2948a1f0327ab110e7c9f9855a6cdb7346cd9566056428，库 08a5037819a999e4fe0eddd432ccfa65279d8f2184192e4facb2820e4e8ec6bc。
- 主机 4/8/16/32/64MiB：31.17/47.50/63.57/73.51/86.31GB/s；设备 512KiB、1/2/4/8MiB：56.50/63.39/73.81/79.52/82.17。未出现主机低谷，但四个大消息目标仍未满足。
- READ64 × 2 与 READ128 × 1 的每 WG 在途字节上限同为 128KiB，主机表现明显不同，提示单个 READ 大小是重要因素；不能据此证明 NIC、驱动或 PCIe 物理根因。
- 当前已比较 64/128/256KiB 深度1，以及 64KiB 深度2。选择推进较简单且已有多次改善的 C2（64KiB × 1）作大消息优化对照；128/256KiB × 2 尚未测试，不能称作全参数笛卡尔网格。
- 独立冻结诊断构建运行 device-correctness-phase3，exit 0；16 rank 文件齐全，解析 7 尺寸 × 16 PE × 16 WG × 30 次=53760 条完整阶段记录，未排除任何组。device-phase-analysis.json complete=true。源码为原 baseline 诊断副本，正常候选不是该诊断的链接输入。
- 各设备尺寸 128/256/512KiB、1/2/4/8MiB 的准入阶段 aggregate leader ticks 占比约82.24/74.83/63.75/42.91/24.57/8.49/4.37%。这是插桩阶段分布，不是正常性能开销，也不能把并行 leader 等待相加当整机时间。GPU printf、寄存器压力、跨调用调度可改变占比。该证据支持后续检查私有准入控制请求推进，但未证明其全部是串行 READ 开销。
- C7 已部署并构建中（source fd2c2a5036cabd053d7d426ec47fbaf3bb3967410b676a32d8e7f08b7cc83889），相对 C2 只在大消息 pipeline 的局部归约里使用 local_size==8 的编译期循环边界。标准对象与上层接口保持冻结。额外准备 6 项 pipeline 阈值/尾部、short/int/float/double、PROD/XOR/MIN 和延迟 rank 正确性用例，需实测后方可报告通过。

## 网络恢复后的 C7 正确性回归定位与 C8 修复

- C7 构建 exit 0，APP 347fad6fdf213ac3d82ed163ce21120a525dbc969e29b52aaa217c9d452e253e、checker 0acbb9452282592d3d31fce1e2467a38a920a8de6925af86ff719211018cf94f、库 6faa3cf3225778d097c683e59174f608adf9f7e97dde139c0d75c0273725d67e。前两项 SMALL 正确性通过，第三项 device float SUM 262144 elements、16 WG、5 次失败；不是网络错误。原日志 SHA256 19022f988e07a4aae27046e536fe2ae5eef921bfbe770aa2f8ae5b4299f49979。
- 网络恢复后相同 C7 二进制、相同用例再次失败，日志 4a2f441b8abb04f6cee20a83689f0adaf99359239471edd22b55de45b3b62b1c；归档 C2 二进制相同用例 16 PE errors=0 / exit 0，日志 d9fe159c920f4fa2bd09849dbe2c103c349abd8b4c6ca39c2c6b067f693bdce6。C7 缩为 1 WG 仍失败（仅诊断，正式性能参数不变）。C7 暂不进行性能测试、不晋升。
- 新增独立 leaf 诊断，抽取 C7 局部归约，不包含 IPC/RDMA。最初诊断缺少 512 launch bounds，保留其警告及结果；v2 补齐后重测同样失败，不能用首版警告解释正式错误。v2 泛型与非对齐路径通过，固定 8 路对齐路径失败；单独改标量加载或标量加法仍失败，改标量存储通过。v2 日志 655342feedb74f0d687f0901f02336bbe1770dc291b57ef743cdbf4bf7a98eb7。诊断脚本总体 exit 0 表示完成四个实验，各 CASE_EXIT 分别 1/0/1/1，并非所有正确性通过。
- v2 gfx936 汇编显示 flat_store_dwordx4 的源为 v[36:39]，紧接 v_mov_b32 v36,s20（s20=0），部分 lane 第一个 float 写出 0，典型首错索引 48/52/56/60。仅在同一 asm 语句加入 s_waitcnt vmcnt(0) 的 v3，泛型/固定 8 路、对齐/偏移 1 四项全部 errors=0，日志 1c1ea96088ab69d7b9f3c18fe2d1e903ea2205d1a20af04db0e749348ac1ebd1，诊断 APP a040ff138dd5680d209dde30b8c8841f3a58f4402262b3f30858c3d4e1625600。证据定位到内联向量存储的源 VGPR 生命周期；不是 NIC 根因证据，也不宣称其他 DTK/架构都有同样问题。
- DCU KB 检索及原文 inline-asm-and-builtin-patterns.md 提供约束、等待和 ISA 检查方法；具体 VGPR 提前复用结论来自本轮最小复现与汇编对照，非 KB 供应商故障公告。
- C8 源码 2cd60dfdbf43f7dbcb3e9cb26baa8ce2f6fe965426bef47fd3328d86c635b610：在 RS 私有 store_system 中，仅 gfx936/gfx938 的 16B 内联存储将完成等待放进同一个 asm 语句，防止编译器在等待前复用 payload VGPR；保留原 glc/slc 及调用方 publish/acquire 协议。共享 assembly.hpp 和上层接口未改。所有 RS 向量输出都经过此 helper，性能影响须双接口实测，不假定无代价。

## C8 实测及 C9 准入 READ 单因素候选

- C8 构建 exit 0，APP c8302741e3e5111d5f2da37e08202a13c187fef1c62ff7d805ed05aa8167e354，checker 3d7038b4eb77ddb3c43f042be8051369024fa60c8d617d191a3f28c2645157b5，库 943aa869a8f490754220413f28d945efbe5d7b3dad734121cf654664919c8d37。7 项基础加 6 项阈值/尾部/类型/操作专项正确性全部 16 PE errors=0 / exit 0，包括 C7 失败的对齐 float pipeline。完整正确性矩阵仍未验收。
- C8 固定命令、无插桩 pilot：设备 512KiB、1/2/4/8MiB 为 54.33/77.04/90.35/98.50/103.61GB/s；2/4/8MiB 单次超过目标，1MiB 未达标，不是中位数验收。设备日志 ca571247cd90638bf85e0059ca6e3b0b8b003f00baf26b0279f0d2a879500298。
- 主机 4/8/16/32/64MiB 为 28.22/43.45/59.74/77.05/87.50GB/s，本次无原 8/16MiB 低谷；SMALL 部分尺寸相对 C2 变慢，需继续检查存储等待代价，不宣布全部小消息回退门槛通过。主机日志 2d88693203ac026c41b347f93f95b9c80b6d0f2b9e01cd5cf4fc7de5f9ef9242。
- 双接口两节点连续监控均无采集错误、无外部 CU 活动，最大样本间隔约 1.0012s。c8-{onstream,device}-performance-pilot-summary.json 保存全部点、监控摘要及文件哈希，formal_acceptance=false。
- C8 设备 float 入口 gfx936 ISA 中 7 处新 RS 向量存储紧随 vmcnt(0)。初始 host ISA 提取的是 single-WG kernel，不覆盖大消息实际 multi-WG kernel，必须补提取，不能据该入口宣称所有主机优化路径已核对。两份入口元数据不变化不等于生产代码没变。
- 补充一级来源 LLVM release/17.x GCNHazardRecognizer.cpp 的 checkVALUHazardsHelper（约 791 行）：说明大于 8B 的 VMEM store 与紧邻源寄存器覆盖存在 hazard；其 wait-state 处理是 AMD 支持证据，不直接等价 Hygon ISA 保证。链接：https://github.com/llvm/llvm-project/blob/release/17.x/llvm/lib/Target/AMDGPU/GCNHazardRecognizer.cpp 。本轮暂保留实测已通过的完整 vmcnt(0)，未凭上游周期数删等待。
- C9 源码 8d0c38db96d901821603dfdd7807d57bc81cbf9ebec12d536f1071f8d365592a：以 C8 为基准，只将 root 准入投票 READ 从逐个阻塞改为每远端 PE 一个请求、独立 control 页 NIC inbox；IPC GET 仍阻塞且使用单独 received_control，随后每远端 drain/HDP/acquire 后判票。三次既有 join、输入生命周期、负票/模式不一致回退和阻塞决策广播均保留。单 WG 最多 8 个远端 8B READ，不宣称跨 WG 全局限制。
- C9 草案 actual gather helper 的 CPU 延迟完成/可见性模型完成 186 个测试：local=2/4/8，first=0/32，正/负票，每个 rank 失配，检查独立 inbox、所有请求完成/HDP 后读取、源票不被覆写。它不验证 GPU 协议；仍必须在两节点跑正确性和性能。当前已同步构建，尚无 C9 实测结论。

## C9 实测、传输错误样本与 C10

- C9 构建 exit 0，APP 6a81ac1a7e1e444ff3ac780b426143e47ca4f1047120cb7cccc24066d4d14e79，checker 881d270466d592b022587abed14d50fb5526b4c5c3b7a2982ba95d2419f580ee，库 36cccd9344a88541cc5e9cd4358c5f48f2a698c05b4d51b1692eb3e336294f87。13 项专项校验全部 16 PE errors=0 / exit 0，摘要 c9-read64-local8-votereads-13-correctness-summary.json。
- 首次主机性能 exit 134，未输出有效曲线；rank 11 首错 TRANSPORT_RETRY_EXC_ERR (15)，随后 queue_pair_mlx5.cpp 的错误处理调用 abort，HSA 输出 VMFault 分析。kernel 参数显示 nreduce=1，尚未进入 nelems>1024 的私有优化路径。不能把后续 VMFault 标题单独当硬件坏卡证据，也未证明网络物理根因。日志 3e0c55bf3f7a533246d5be1637bc3cdec80faaebf99657fc1dda05ce31e5973b，整组失败保留、不纳入性能。
- 停止新测试后检查 bw45：8 卡 use/mem 均 0；ECC ON；HCU1/2 各 1 个 reserved bad page（阈值655），缺少本轮前计数，不能推断新增；报错 rank11 所用 HCU3 无坏页。此前 --showrasinfo 未提供必需 BLOCK 参数失败，不掩盖为有效查询。无重置或驱动变更。
- 重新完整预检和 MPI smoke 后，同 C9 主机复测 exit 0：4/8/16/32/64MiB =31.93/47.33/63.16/77.48/89.07 GB/s，日志 a904ffb1efb830f07798ee5a048b36469d68d8592f197a7c2e45e64b1b57e2da。设备首轮 exit 0：512KiB、1/2/4/8MiB=54.46/78.71/93.48/98.91/103.49，日志 5732d68b2ba8be5c64db7cd15a51b878adfae1c3a54f87051e1fd302ce9b136f。两接口连续监控均无读取错误、无外部 CU 活动，最大采样间隔 1.0028s。仍为 pilot，1MiB 未达标。
- ISA 诊断发现 dccobjdump 输出在第一个 s_endpgm 截断：C8 host multi 符号起始0x211b00、size0x163c8，原输出止于0x21814c，远小于符号末尾0x227ec8。原 ISA 不足以覆盖优化路径，不再据其无存储等待作推论。容器缺少 llvm-objdump；正在用 DTK 现有 LLVM MC API 精确解码完整符号字节，诊断产物与性能二进制隔离。
- C10 单因素候选：大消息分片128→256KiB，深度1和所有完成协议不变；SMALL 最小 bank 单独保持128KiB，避免附带改变 SMALL scratch 布局。最大所需 scratch 仍受既有 runtime 容量检查。源码 07301368cb639b201f230be34cb75b9eec8fd7b7dc5308a8f68863e124b53b5c 已双节点核验，构建中。基于 C9 1MiB 实测未达标，检验减少轮次这一假设，尚不宣称收益。

## C10 正确性停滞与 ISA 完整性复核

- C10 构建 exit 0，APP c25582b62fb4c6769ff74218cc47c9affba8ce240f8bf452707c1ede27236170，checker 6cb92414c4275b4f8dcccaab2027337d89bc0ea5c052aa6fe344d6cf8b7467e1，库 547119afd0bcebbb779e12adc8da3610e28dc1c0f7f0ac3512d55b12f9545d46。前五项专项校验通过；第六项 host float sum 8388608 1 5 0 0 持续数分钟无完成输出，保存后精确终止本用例两节点进程，runner exit 1。失败日志 a32b7a8e78021ff747c76a6efe6838db71487f635e5448e091fe0b81e75e3d95，SMI 日志 973446fa6f3ce7bd3978b38ca1147872edc0f1dd0e64cb207d5c010750c087ef。末期显存26–28%、使用率约1.2%；没有全程 KFD 排他性证据，不据 SMI 单独排除外部干扰。
- 顺序对照相同用例：归档 C9 16 PE errors=0/exit0（a264fe84ae1dc15d6dbcaa6d91aae078ab3de3ba6fbf23a54f6647cf62354936），C10 repeat1 同样16 PE errors=0/exit0（0259d36fd725abdda2611001a4f9b9787ca1d5ecbb5b3a993b11c65fd3a75b97）。初次停滞未在本次复现，不把复测成功称为修复。继续剩余专项检查和随后阶段性性能，正式验收仍需稳定性与归因审查。
- 完整 ISA 使用 DTK 自带 LLVM MC API 解码归档 ELF 的真实符号字节，未改生产机器码。gfx936/gfx938 × host single/multi 四个符号共87476/91080/87576/91208字节，全部 UNDECODED=0，每个符号均有7处私有向量存储紧接vmcnt(0)，位于原 dccobjdump 截断点之后。isa-mc-v2-c8-read64-local8-storewait.json SHA a9b6c05995397a4242c729ebd413a81c398b2552b6519bf1544e8e365998e3db。初版 MC stdout/stderr 交错影响末尾一行，v2 显式 flush 后重新生成并保留初版，不把初版当完整文本。
- C9 单次与冻结基线有效曲线比较：主机没有>5%下降点；设备128/512/1024/2048B各有打印带宽下降，仍处未修改的小消息回退路径。只是非相邻单次比较且两位小数舍入明显，尚不能判定稳定回退；最终须按ABBA样本及原延迟复核，不能忽略。
- 补充正确性 fixture 沿用已有公共 API 协议/原地测试源码，仅增加512 launch_bounds并初始化attr；覆盖两stream、三轮team复用、strided子team、canary、0/1024/1025和路径边界，标准测试器保持冻结。它们尚未运行，不标通过。另备82项类型/操作/边界矩阵，尚未执行。

## C10 淘汰证据与 C11 有界 PUT 候选

- C10 剩余7项专项用例完成，13项各有16 PE成功记录；摘要显式 has_retries=true，host-float-32m 下保存初次失败和复测，不掩盖失败。
- 额外 protocol device fixture 的16-rank完整team两轮、每轮六类型均输出PASS，进入strided子team后超时，无最终RS_PROTOCOL_HARNESS_PASS。外层timeout 600只终止wrapper，旧EXIT trap误写0且MPI进程残留；因此该侧文件0不能算通过。外层控制退出124及缺失完成标记判失败，原日志 f5b19a09faf204af2416b01b07b3f8d39204b33bab05fc9c5fd73f23f11ded27保留。已按确切APP和参数清理自身残留，修正辅助runner用内部timeout --kill-after=15 600、显式TERM/INT退出码，后续不再套外层timeout。正常性能runner本来就使用内部timeout，本次未修改标准性能规则。
- 为区分框架既有问题，抽取short/SUM、strided team、n=0/8/9/1024/1025最小诊断，在split和每个case前打印并flush。同一个checker.o分别链接冻结baseline和C10归档库；当前正在运行baseline对照，未先修改回退或共享barrier。
- C10主机固定参数pilot失败，32MiB=5.04GB/s，相同C9点77.48；停在32MiB行后，300s内部timeout退出124，日志8cb3ebd200c83367241b3097b97a39a625f1c69620a00551ca13cf09bb2a88fd。4/8/16MiB已输出30.51/45.93/61.86。完整曲线缺失，不能算有效验收。两节点各306个KFD样本、无读取错误/外部CU活动；后段有CPU诊断编译，但32MiB低谷在该编译启动前已观察。两节点超时后均确认无残留C10 rank。
- C11：保留C10的256KiB归约/credit分片和深度1，但私有post_pipeline_slice_wg把其拆为≤128KiB PUT，仍同一QP、最多两个请求/credit分片。现有整片drain、read-after-write探针、ready、接收归约和credit全部保持。假设是请求粒度引发退化，尚不是NIC/驱动物理根因证明。源码140867de1050738b32cb0ffc1fd82080e36b22d9c2693c90fb31a8968a76f1b3已双节点核验，构建中。
- 实际C11 helper CPU模型覆盖14种字节长度（0、分片两侧、尾部、多分片），验证完整连续覆盖、源/目的偏移、peer不变及单次≤128KiB；旧单PUT在131073B失败，新helper通过。首版模型将2MiB数组放Windows栈导致两版本均栈溢出，改为静态测试存储后才取得有效对照；这不是生产GPU正确性结论。
- 首次DCU KB检索PUT256长尾只返回通用架构/汇编资料，未提供可支持请求尺寸物理根因的直接资料；继续窄化检索，保留全部必要完成/可见性依赖。

## C11 检查恢复与既有 strided barrier 问题

- 网络恢复后先只读检查任务状态，C11 的13项校验已完成，无残留测试进程；收集原始日志并核验哈希，13项均16 PE errors=0、exit0，has_retries=false。摘要 c11-read64-pipe256-put128-13-correctness-summary.json。APP 71b3c6bd52492c2fb829d5e66482dcb785807e89ca059d1879219451a8a430ad，库9e5a2973fb0b4771a75a72f86ae28660b97a53ff497f1be04619c1dc98190a37，checker 0dd443f495345bf87fee7ffaec1aff1c5c3a8adb4a4d4cce9825b79ec18b3535。
- 冻结baseline的strided最小诊断：512线程、stride2 team、n=8时所有8成员进入后停滞，内部600s timeout退出124，日志86f348163eba59434cc2a78de82ece5a9a80a5811cbf2e4ca433ef0d91e6997d；超时后两节点无残留。相同二进制仅诊断线程数改64，n=0/8/9/1024/1025全部通过，RS_STRIDED_HARNESS_PASS与RS_EXTRA_CORRECTNESS_COMPLETE齐全，exit0，日志cc688b14af9197e766144bf8def269ca443bc902d76588677f43e180150c9c95。正式性能线程数未改。
- 静态定位 src/gda/context_gda_device_coll.cpp 的 internal_direct_barrier_wg 两处循环初值 j=PE_start+stride+wf_id 缺少对wf_id的stride乘法；start0/stride2/8成员/8waves时向2/3/4/5/6/7/8发信号，而预期为2/4/6/8/10/12/14。单wave不触发。最小诊断与静态索引分析共同支持既有共享barrier缺陷，不能归因于C11。Ruling: 本轮不修改共享barrier — 用户明确限定RS私有优化范围 — 代价是该既有strided回退场景仍不能验收通过，须单独报告。
- C9准入CPU模型先前在Windows的long为32位，不能据其验证Linux LP64布局。新增容器内static_assert(sizeof(long)==8)的同helper模型，186项通过，源码f6ae33b0bfe3ea276530b31484ed786357389bf23ade76561659b4288681d769，APP9926cbca354a4d09f600059d678cf7a8f9f6bde777927f91e562c14cd50e137b；admission-lp64-model.log保留。仍不代替GPU协议校验。
- C11完整MC解码清单已收集，isa-mc-v3-c11-read64-pipe256-put128.json SHA4cbdbedc582ebf9ccadf4632d00c307e936267cba64d8cc68af57efb1d61d5b2；后续检查真实指令。主机固定命令pilot已启动，未作性能达标声明。

## C11 双接口 pilot 结果

- 主机32MiB仍约5.05GB/s，300s timeout退出124，未完成64MiB点。日志5df7741992116f085092d83c8c1c4af00f2b40b89c266d8bb2fe823d31eae3ad。两节点各306个连续KFD样本，读取错误0；bw45在15:43:20与15:44:09 UTC出现外部./probe活动、CU69，因此整组不具正式资源资格。32MiB行此前已观察，但无逐点精确关联外部trace，不能据此排除所有干扰或证明C11必然退化。超时后两节点无本测试残留。
- 设备完整曲线exit0，512KiB、1/2/4/8MiB=54.47/85.65/95.92/101.70/102.53GB/s。两节点各30样本、最大间隔约1.0011s、外部CU0、采集错误0。日志a4d192fc4ea4e1d7a8aec889517cb6fe92761b955fab9c2de0de16a6fd77994f。1MiB仍低于88，且主机不稳定，C11不晋升，不计中位数验收。
- 完整MC的6个符号全部UNDECODED=0，每个均7处vector store紧随vmcnt(0)。真实字节长度与manifest一致，c11-isa-storewait-summary.json保存检查摘要；这只确认生成代码，不代替运行正确性。

## C12：准入决策广播的完成等待合并

- 回到已通过双接口pilot的C9（READ64、pipeline128），只将root的逐peer阻塞决策PUT改为已有internal_putmem_nbi的RS私有适配。没有更改共享provider、QP或上层调用。源码921ad3315c16cf0202adf916afd4abb2cb5769f30176933b904725eaf1e0f590。
- 依据：阶段诊断显示准入仍是重要开销；源码barrier_wg在internal_sync_wg之前由leader执行internal_quiet，原第三次join已完成所有QP。decision_source在投票后发布一次，第三次join前不重用；接收端保留join、HDP、acquire和判定后WG同步。拒绝路径也执行同一join。不删除payload的PUT完成、probe或credit。
- C9设备1MiB=78.71GB/s为本候选的失败性能门槛证据，不能把C11不同分片的85.65当作C12对照。actual admit_wg CPU模型在C9和C12各280项通过，覆盖4/8/16成员、不同PE_start、每个rank、重复正/负决策、延迟PUT到第三次join才读取源，检查消费前已完成、源值未变化、广播目标完整。该逻辑模型显式64位字，不声称GPU内存序验证。GPU正确性及固定命令性能待执行。
- DCU KB检索到的DeepEP internode_channels2.cu约2547–2578行已读原文：payload NBI后quiet、再发布tail，与当前保留payload完成再ready的原则一致；它不证明本项目的NIC物理根因。本次决策等待合并的直接依据是本项目barrier_wg实现与源生命周期。
- 2026-12-03继续：C12构建exit0，APP29cae4a41e195668f98d5851ec774381360a7830b256cb685af96b3d4a82daa9，checker9c0d8e7c5365a1881b3d07fa09d61981cd333faa4cd518537b9b2759b07a459c，库de7b4568b48bdc4d08dd6a14a2c072afb7dce5895980481fdc274d7f2156b4a2。manifest SHA498d32984da2329b976115dc6afa9bcaa76125d2e5304582f4c42eabdce89f06。13项GPU专项检查已启动。
- 验收解析器25项单元测试重跑通过。首次沙箱测试因Windows拒绝创建硬链接而1项error；以授权的沙箱外本地执行复测25/25通过，未为迁就环境删除保护检查。
- 新增独立fullteam协议/原地fixture，只运行原fixture的前两轮完整team，明确不包含strided轮；保留原fixture及其失败证据。新增独立候选hipprof脚本，固定149/505参数不变，仅rank0/8 profiler wrapper，完成标记RS_PROFILE_COMPLETE，禁止把插桩结果作为正式性能。脚本均已两节点核验，bash -n通过，尚未运行。

## C12 双接口实测与 C13

- C12的13项GPU校验均16 PE errors=0、exit0、has_retries=false。fullteam辅助程序已构建并正在执行，未提前标通过。
- C12无插桩设备512KiB、1/2/4/8MiB=56.22/81.37/94.47/99.31/103.49GB/s，日志4b51146555eb6531254ae9ed0e6f4589957f0e17f30321fd81255e585b6b419b。主机4/8/16/32/64MiB=32.80/48.55/64.35/78.71/89.36GB/s，日志454503094f2c31f5895601a09c78fe3e1a538703a825eaa3fe7861eece74ebc5。两接口完整exit0，两节点无外部CU/采集错误、最大间隔约1.0011s。1MiB仍未达标，不能开始以达标候选名义验收。
- C13以C12为对照，增加逻辑归约/credit分片128→256KiB，但保持单WG未完成PUT数据≤128KiB：第二个PUT前由leader完成前一个，WG同步后再发；保留整片最后drain、probe、ready/HDP、接收融合与credit。SMALL最小bank显式保持128KiB。该实验把逻辑轮次与单WG在途数据解耦，不宣称跨WG全局限流，也不宣称已证明C10/C11物理根因。
- 实际post_pipeline_slice_wg模型：C11在131073B时未完成请求总量超过128KiB，符合其原两请求行为；C13在14个长度、分片两侧、尾部、多分片上覆盖连续且pending≤128KiB。是新窗口约束的RED→GREEN，不等同C11数据正确性失败，不代替真实网络完成证明。
- C13源码30656786558f3069a38e191c6db5148d3b903504aa58308d14d25c34e2c725ad，待构建与GPU验证。C12归档测试继续使用其独立静态链接产物，生产源码切换不改变已归档C12身份。

## 完整 team 原地回退缺陷定位

- C12 fullteam protocol两接口、device inplace均exit0并有最终完成标记；host inplace在int/SUM、n=524305、stream0、i=16384失败（got16/expected3），exit134，日志01ad1ed580f07d915feea9fb2cde274c1c4668de93fdfe25fe70513fe43b9434，fullteam摘要complete=false。
- 同一个inplace checker.o（137751b8636728e9ad152347d77e2c1e3abcb064a59d1a7b62b957332eb43e02）重新链接冻结baseline库，APP e36ce8622279a3dd6dced9462289a181af534c5f9d893c0291bb964a429f5265；相同命令同n/i失败（got-10/expected3），exit134，日志70c7573152c55865827afb767a241f6b68b46fa8c0419a63e21b2e423b96053a。确认既有失败，不归咎于C12准入广播。
- 源码路径：alias被私有准入拒绝，进入hybrid_reduce_scatter_wg_nopxn内部原有分层ring。Stage1只在本WG同步，未等其他local slot读完源block0，Stage2即可向alias输出写数据；尾部最后1元素特别容易被先写后读。现有每轮ring末尾barrier不能保护同轮Stage1尚未结束的读者。
- 修复草案仅在hybrid内部fallback的Stage1后、任何dest写入前调用既有ops.join；所有rank无条件参与，避免按本地alias布尔值分叉barrier。无需更改主机切分或共享barrier。当前只存tmp草案，不把静态推断当修复通过，待C13性能对照完成后独立构建与同对象回归。

## C13 双接口结果：单PUT窗口未消除低谷

- C13构建exit0，APP04729050ecd353d9636b71bdd0751f445ed554ec61c9c0b54ed5f4b0ddb225a1，checker0410a1c19e9d6f0c459ec021be6c438be00deb9fa72f403cf9057c8a2d7f4b0c，库6c90e9469de46cbab135aaa7c4dd176bd29012fd5504fceff8179c656b5d5631。13项校验通过、无重试。
- 主机完整exit0，但4/8/16/32/64MiB=31.38/46.65/62.80/5.32/10.35GB/s，日志67e62492c8685a5acef3ac43d6332b4509ccb7c891aaf00a72be756fc8697114。两节点34样本，外部CU0、错误0，最大间隔1.0053s。明确淘汰为生产候选，不能因为完整退出就当低谷已解决。
- 设备完整exit0，512KiB、1/2/4/8MiB=56.16/83.60/98.14/103.29/105.73，日志cedd4ebe768b5a367a302c22e40567034fcb34db8c3188105e28c5c9fa450e90。两节点29样本，外部CU0、错误0，最大间隔1.0011s。1MiB仍低于88，绝不套用5%折扣。
- 该对照排除了“仅通过单WG PUT窗口即可消除逻辑256KiB主机低谷”的假设；未证明具体NIC/驱动根因。下一步对归档C13采集hipprof，代码生产候选回到C12的128KiB基底，再独立验证原地回退读者同步修复。
- C13 hipprof已启动，rank0/8输出trace.db；当前最后完整行16MiB，进入32MiB后长期无下一行。独立CPU构建C14从此后启动，明确标注该诊断的后段构建重叠，不用它作干净性能对照；先前无插桩、无构建重叠的C13低谷仍是独立证据。
- C14以C12稳定128KiB实现为基底，仅在hybrid内部legacy Stage1后加入读者完成join，另校正READ64文档注释。实际源码1f32744c88f796da0e989f20fd5666807993ed800e749f95eb7fb5bf93707b30已双节点同步，构建中。先前C13基底的tmp草案不作为部署源码。

## C14 修复回归与诊断证据状态

- C14构建exit0：APP7076a143898c80dda778937ac2475f7fda46651770a3a3967e01a0dbb50d3466，checker226a9efd6370366999f93b2a927218813c8068eee9f2c26bf1ccc47a17f07cba，库7843d43a73b0bb81526f72588f415301d2812c4caa1dcd25ec2b6f6a0b1eca6a。13项专项检查全部通过。
- 同对象inplace APP dd4b4a41d002b5f1909debc188475b6157fb5b86f6ca9ae6dd244129e2aba234。主机原地两轮六类型完整通过、exit0，日志cbd572738dbc5a5a6251686307a16c4ebd3313de9d6c579ad427f4be9f6bff83，原n524305/i16384错误消失。随后设备原地round1 double/MAX、n262145、i95744失败，got1/expected1.1428571428571428，exit134，日志7e6e53c66e9d099f75db66dfc091317df1fb1e772e3340328a8d80cbf49a3e94；不能据主机成功宣布整体修复。
- 同对象baseline设备原地复测完整通过，日志5d20ddcb5a862fe6118d4d54eed527f98023e3c744bc2cc962b38dddb0f26372。C14正在复现，失败暂按未解决的新观察处理，不用一次baseline成功证明旧版从无此问题。
- C13 hipprof内部600s超时124，两节点确认无残留。只读打开原数据库因待恢复journal失败；原db/journal已哈希下载保留，在独立副本上恢复，只有空CONFIG/STR_TABLE，没有已提交kernel/API记录。因此本次trace不可用于kernel阶段结论，不把它当成功profile。原日志a6b45580d754d2f84bf6e8891d5920fa691154987eaa5ffffa610089830e339d，恢复记录c13-profile-recovery.json。
- 独立C13阶段诊断构建已完成，overlay d2ad59441585b0fc392be1da00cc8577402d591f24c6677d72f38c3b6a7dfadb，APP0ae1259a1af7c0605502dfe70b7dc052bb764bc5a871db1d946900857aedddf2，库27be27f4abf674e2bc91ca36bec9098250eaffb3efbcc1cdc9c98fa38ae61a23，专项checker38dca5b63e5a2db239a4407a34c20b334e5550d6f2d39345138822bf25f9a167。只在独立副本计时/打印14阶段，不改变生产文件或标准测试器。阶段插桩会改变寄存器/调度，仅作定位。

## 网络恢复后的 C14 复现与阶段对照

- 两节点只读确认此前阶段诊断已退出且无测试残留。C14 device inplace repeat1、repeat2 均完整 exit0，日志均为 ac1510129da3b5be659fddfc7939568d1b1867549095612573cf09aeb6db85d9；保留初次 double/MAX 错误，复测成功不等同修复，不开始正式验收。
- C13 独立阶段 checker：host int/SUM n8388608、5次，exit0、16PE errors0；2560记录=16PE×32WG×5，所有组合齐全。日志 da079538391e77f33edc07b70869bbaf094c9743da36b6a24406c8a0ccb8a339。p12（最后credit/drain及local consumed合计）占累计leader ticks 69.65%，median971642/max2454000ticks；p5/p7/p8/p9都有长尾。不得把累计多WG占比当实际墙钟占比，也不能单凭p12确定是credit还是local handshake。
- 设备侧1MiB瓶颈点 float/SUM n262144、16WG、5次阶段校验exit0；1280记录齐全，日志e6fa0c732fd4417556e88852af0d5b06adc1ffc09a02e9bdcd33741e9bec9aa5，p12累计占比3.00%、median1390/max115752ticks。类型、WG数与context生命周期不同；两者均插桩，不是正式性能。analyze-pipeline-phase.py及两个phase-summary.json保存解析。
- 当前DCU KB结果指向gfx936缓存路径与GLC/SLC区别，但未提供可直接证明本次RDMA故障根因的材料。静态发现legacy回退使用普通接收load，和已验证fast路径的uncached/acquire不同；仍为待验证假设，暂不叠加推测性生产修复。
- 新增fallback-witness隔离构建：保留C14协议，只在已失败的double/MAX、n262145诊断路径对比普通volatile load与现有uncached load并记录差异；仍使用同一个冻结inplace checker.o。插桩会改变调度/缓存，未观察差异不能排除问题，观察差异也须区分早到数据与缓存可见性。overlay25296c114bee18469cd92e94efece5890a8c8fe9edc86c325912281908d21199。
- C14完整82项类型/操作/边界矩阵已启动。诊断CPU构建可与正确性矩阵重叠，不与正式性能测试重叠。
- 对照口径更正：上述host32MiB是512MiB Volume，device1MiB是256MiB Volume，不能称同Volume对照。device1MiB用于硬目标瓶颈定位；host32MiB的匹配点应为device2MiB，尚待采集。此前进度消息的“同Volume”表述错误，以此更正。

## C15：补齐64KiB大消息分片对照

- C14仍有未闭环的偶发原地错误，保持其归档库与失败记录，不宣布修复。隔离fallback witness已构建exit0，库747b562076979725a5cff3f12d27cf8bd1e5fe104904ef722416322a04a1ce4b，尚未运行。
- 按计划补齐pipeline 64/128/256KiB单因素比较：C15以C14为父，只把pipeline分片128→64KiB、深度仍1；SMALL最小bank独立固定128KiB，READ64及所有同步、完成、probe和credit不变。无主机上层修改。预期观察更小payload是否影响长尾与每片固定开销，不预设收益或晋升。
- C14的82项矩阵继续使用归档静态链接库，源码切换不会改变正在测试的二进制。C15只在构建并通过专项检查后运行双接口pilot；当前没有C15性能结论。

## 主机低谷与端口级 CNP 的关联证据

- 补查原有连续监控（未改测试数据）：C10主机sampled interval中bw61 np_cnp_sent / bw45 rp_cnp_handled各+193；C11各+473（该组有外部CU活动，仍不具正式资格）；C13各+476。C12双接口、C11/C13设备的已采样区间中这些计数没有变化。
- C13增量集中在16:29:41–16:29:52 UTC的相邻counter快照，八条端口增量逐一成对：bw61 mlx5_2/3/4/5/6/7/8/9分别49/53/57/71/68/64/58/56；bw45 mlx5_0/1/2/3/4/5/8/9分别49/53/71/57/68/64/56/58。rdma-counter-pilot-deltas.json包含每份监控SHA、全部相邻快照和差分；analyze-rdma-deltas.py检查counter集合、读取错误、回绕/重置。
- [NVIDIA DOCA官方counter定义](https://networking-docs.nvidia.com/doca/archive/2-9-0/nvidia-doca-telemetry-service-guide)：np_cnp_sent对应接收端观测拥塞标记后发出的通知，rp_cnp_handled对应发送端处理通知以限制发送速率。DCU KB本次CNP检索仅返回非直接相关的DeepEP资料，计数语义采用NIC厂商原始文档，不冒充Hygon知识库定论。
- 结论范围：现在除kernel等待证据外，还有低谷期间RoCE拥塞控制活动的相关性证据；没有QP/进程归属、逐尺寸精确counter时间线或交换机遥测，不能认定所有CNP来自本任务，不能证明拥塞发生位置、配置缺陷或硬件故障。10s慢采样不能保证覆盖完整组的首尾，零增量只能描述已采样区间。
- WG0阶段printf会扰动调度；本次p5/p7/p8最长样本实际位于多个非WG0工作组，不能简单归咎WG0打印，但仍需无逐片打印的诊断对照后才能量化传播链。正式性能仍只取无插桩构建。
- 准入后续候选草案C16（未部署）：以C14/128KiB为基底，non-root在初始化join后向root既有独立received_votes inbox发布不可变vote；root用既有wait-until非零语义收齐再比较，保留三次join、最终决策NBI广播、HDP/acquire。无需新team字段或共享provider改动。假设是把root请求/应答式GET收票改为并发单向PUT可降低1MiB准入开销；设备阶段p0累计占比51.58%只是插桩证据，不是无插桩耗时占比。
- 实际helper并发CPU模型在C14与C16各72轮通过，覆盖4/8/16成员、非零PE起点、变化投票、延迟rank、不同模式、负票拒绝、异步队列延迟读取源、重复调用。模型验证源生命周期与join，不证明GPU缓存序或性能。C16源码草案0a7190e4f98aa0a8baae685eb0d6844bf3e639b126258aad6447feeae2cfb5dd；在C15构建完成前不切换生产源码。

## C14矩阵首错与接收见证结果

- 82项矩阵执行到第56项host long/OR时停止：前55项通过，第56项exit1，n2097155、offset1、9次，PE0 iteration2 index196610 actual63/expected127。16PE记录齐全，其中PE0 errors1；原日志e830955f4ae6322ced17ee1415be961727b1ec1c23c93610d4a09ee43e1b87f2，报告411c52e6b53eeeac18688b65a024d9736f57aaedbac599a49961da45daae92bd，complete=false。后26项尚未执行。
- 相同C14参数把迭代增至90，完整通过；日志10562e2f8d5c5ff6b8b7458f8e15fba807b272a88d3416f001fbaa4f62d65221。不把复测通过当修复。准备同一v2 checker.o链接冻结baseline做对照。此错误暂列未解决的新观察。
- fallback-witness同冻结inplace对象执行exit0，2112条见证记录覆盖16PE，ordinary vs uncached差异0，完整原地fixture通过。日志fba2f85523259d1233932f9b5915846931a960aa91d137652f5d1e85be129e00；插桩改变调度，不能据未复现排除缓存/早到数据问题。
- C15构建exit0：source ab621cc501aa752a5eaf74f546c92be0bc0c2b089ee52ba23761d48b176faeba，APP aa66213f56fb7af70ac287a8a5422804a28f43048d18b906567fb94cc3af5af3，checker f0ea4548cf59df3e827a69bc5820d60e48c4f1b903f7dd2e6fc052d9bd1da18e，lib a05833b5b774d38f9a624666fe0c1a1868d35b8ce6fa0c1837df9b0f959972c1。尚无GPU检查或性能。C16仍为草案未部署。
- 同Volume补采完成：device float/SUM 2MiB（n524288、16WG、5次）对应host32MiB的512MiB Volume；1280条完整记录、16PE errors0/exit0，日志54edd6f6eabd94038ba049468e1775b984ee32a066f0a8866280c05bb7360539。p12累计4.16%、median3732/max37672ticks，仍远低于host32MiB插桩的收尾长尾。不同类型/布局与插桩扰动限制仍适用。
- baseline v2对象对照已链接：APP ff7b7a0a43c4c265e48268c69b5c7f39ab4b0ad46c599a0f8b07b2e2c0c2d4bc，库48f80cde842097a1ac8725aeb90f73eae0d1e427edaf18bb36d455b58f0c052f，对象5ed2832f6e1421bdaad49102e0d1b14a9621d80f3cc9b5447c8f5ad324c8e182。首次runner错误引用不存在build-baseline.exit，在启动GPU前失败；已改核验真实manifest和哈希，重跑另存repeat1，原失败保留（0e9a6e69c449c824a9f8fe1e4235e5f727c120842ebdd130104f7c33bd60f887）。
- 隔离tail-witness以C14为基底，在SMALL的TX发布及局部partial发布后，对一元素READ尾部用持有中的IPC源进行uncached重算，与已写partial比较；不替换结果、不改协议，日志仅作定位。overlay19135954cba244960822c3a8c80e4e320b88eeda91a71c71169f3a86437f2b50，正在构建，未作修复声明。
- baseline long/OR 90次对照运行330.19秒仍仅有RS_CLOCK、没有任何RS_CORRECTNESS完成记录；检查两节点显存26%。按精确APP+8参数清理自身rank，bw61和bw45均REMAINING空，runner exit143。日志727279fb3b9bf343699d93fbd368930ff90a6742fe3101662b2413e7bce5a9c7，resources4254d5698bbe7237d1ab5d8ff31fb4497ed3bc932b702cc647df2546df923fd1。属于受控终止的未完成对照，不称为baseline数值错误复现，不能据此判定C14数值错误是既有问题。
- C15基础7项正确性已启动；tail-witness CPU构建可与之重叠，但不得与无插桩性能采样重叠。
- C15共13项专项检查完整通过，16PE/项、exit0、无重试；c15-read64-pipe64-inplacejoin-13-correctness-summary.json保留摘要。它不覆盖或消除C14矩阵与原地偶发失败。
- C14 host long/OR 900次变化输入压力复测16PE errors0、exit0，日志3dd138ba9f7ae9477dc21bc604596b643f45620b1ecbd19d6febd018f23e315a；仍不关闭首次错误。
- tail-witness构建与链接exit0，库6e8a45004255e1b9dc9006c76add46135221e6b904ac255ebb2e423f3200bda3，checker6d70a4eae555a903ae7f0736115b1fb3d9e4fc99fb8e57e0e5e851db330fbe60。90次host long/OR校验通过；8640条见证=阶段0/1各4320条、WG0/1/2、16PE×90次，已写partial与uncached重算无差异。日志ccb3662eb059f92638eccb5076631cfe38be5f2f210a1d46d342428844e396a4及tail-witness-host-long-or-summary.json保存。插桩未复现，不能证明根因或修复。
- 已确认没有clang/lld残留后开始C14关闭插桩双接口pilot；C15随后按同固定参数比较。明确formal_acceptance=false，不让未闭环正确性问题被性能结果覆盖。
- C14无插桩pilot：主机4/8/16/32/64MiB=32.93/48.25/64.45/79.13/88.65GB/s，日志781f3d4cc46f810eae10e81b5d8c477053030735ccd1ac7ddcc5134e2aaf2d13；设备512KiB、1/2/4/8MiB=56.11/79.10/93.01/99.99/103.40GB/s，日志7880d6f179cf469690019279f6bb296f8dfd9c21b4da086fc7710ec898fcc803。两条完整曲线exit0、无编译重叠；主机24样本/节点、设备27样本/节点，外部CU0、错误0、最大间隔1.0012s以内。仍单次pilot；设备1MiB失败79.10<88，不宣称其他点已完成中位数验收。
- C14与C12快路径源码一致但最终编译产物不同，记录实际79.10作为C16父版本本次观测，不能用C12的81.37代替C14实测。后续任何收益必须重新按同构建两接口测量。

## C15淘汰与C16准入主动投票

- C15主机4/8/16/32/64MiB=32.96/48.55/64.04/82.10/92.72GB/s，日志a1a8119faab4ef423dacc184a833ec00db3a27a39b8989b128706471c5602173；设备512KiB、1/2/4/8MiB=55.90/72.79/84.33/91.65/95.50，日志fd47fa680ccf07985b6238fac4da0976c524143cf3c64ad00be421c17b13b02a。均完整exit0，两节点主机24/设备26样本、外部CU0/读取错误0，最大间隔1.0019s。设备1/2MiB均低于88，不能用主机收益交换设备退化，淘汰生产候选。
- C16回到C14的128KiB pipeline，只改准入收票方向；源0a7190e4f98aa0a8baae685eb0d6844bf3e639b126258aad6447feeae2cfb5dd。每个non-root向root独立inbox NBI提交vote，root等待非零、HDP/acquire后比较，再沿用原NBI决策广播。三次join和所有payload/READ/PUT/probe/credit协议不变。无新增跨WG持久状态、无公共API/主机/共享provider修改。
- 并发模型扩大至C14与C16各192轮，覆盖每一个rank作为拒绝者或模式不一致者、全体负票、重复有效模式与异步源生命周期；全部通过，仅为逻辑模型，不代替GPU内存序和实测。以C14实际1MiB79.10<88作为性能问题证据，C16尚未测量或晋升。
- C14未闭环正确性错误不因C16候选切换消失；剩余26矩阵用例继续使用C14归档产物，单独报告full_matrix_accepted=false。
- 剩余矩阵又运行5项：host long/XOR及longlong SUM/PROD/MIN通过，longlong/MAX失败，n2097155、offset1、iteration6、PE0、同一index196610 actual18/expected19，exit1。日志8fbea1c2782c74deb7d551f721c42e525f3eecb413b468ca1a47abccd1fc250b；remaining报告e8b21833fefdcafbf9ce6ce0713197d61100fb88a1ae7ae0b65013e61ba9de73。累计已执行61项=59通过/2失败，另21项未执行。未将失败重试覆盖。
- 确定的共同特征是PE0、相同8字节元素尾部、SMALL最后一元素READ；按fixture生成公式计算，OR iteration2的actual63与前一轮远端partial兼容，MAX iteration6的actual18也与前一轮远端partial兼容。它支持“旧值被消费”的排查假设，但尚不能区分TX发布、RX可见性、CQ完成或输出写入，更不能仅凭数值吻合宣称根因。

## C16专项回归与主机延迟输入诊断

- C16共13项专项检查完成，全部16PE errors0/exit0，无GPU重试；原始日志及SHA保存在c16-read64-pipe128-votepush-13-correctness-summary.json。一次误在Windows执行仅供容器使用的check-large-candidate.py，在启动GPU前因Linux脚本路径错误失败；随后在既定容器执行六项全部通过，不能将此调用错误记为GPU数值失败。
- v2辅助checker的delay参数仅在device分支生效，不能据该参数声称覆盖主机延迟rank。新host-delay辅助fixture在指定rank每轮fill_host_input之前向同一stream排入250000 wall-clock ticks延迟；不修改生产on-stream路径、数据切分或标准性能测试器。
- host-delay源码70bc3276ea4f761ffa6d8b4adb51c28de6a669685441cae52dfd40659b734720及构建/运行脚本已双节点核验。构建exit0，manifest aa3a3469abb1576d1e2fe29aa0afb5a2daa79653c931ca138d6351f6d4da626c，显式链接C14归档库7843d43a73b0bb81526f72588f415301d2812c4caa1dcd25ec2b6f6a0b1eca6a。先测OR、延迟rank15，再测MAX、延迟rank11，均为诊断校验而非性能。
- 两次host尾部数值失败发生时均有CPU候选构建重叠；90/900次未复现的运行条件不同。这只是相关条件，不是数值错误的合理解释或排除依据。后续优先在无编译重叠条件下主动引入输入到达差异。
- 主机延迟rank诊断各90次均16PE errors0/exit0：OR延迟rank15日志7f919a02120521f6deab4cb88f92c09ed39c20e5302ffd662bb2bb5d73f9cab1；MAX延迟rank11日志cb10255a5f3c26aacfd5a767c0470277ecd2df0fe62634a954457b437573a6e1。未复现，不能消除此前失败。
- C16无插桩pilot：主机4/8/16/32/64MiB=34.95/50.85/66.57/79.11/89.57GB/s，日志a54028be41256f32f0b528c53183ba182ac1412faec891d7738bbb69991e309f；设备512KiB、1/2/4/8MiB=58.96/82.32/93.90/98.86/103.13，日志6de6f6f4b3a3098a0414ee579b2136bfdb2865f04dbbf6c5a0b24b476a26bf45。两节点主机24、设备26个连续样本，外部CU0/读取错误0/max interval<1.002s。完整exit0，仍为单次pilot、formal_acceptance=false；1MiB明确低于88。
- 后续C17仅为草案：接受路径逐rank等待非零决策，省去第三次准入全team join；拒绝路径保留该join，允许legacy立即复用scratch。接受路径的vote/decision源字保持不变直到try_wg最终join，payload/control使用独立区域；两次初始join及所有payload协议不变。依据是C16仍未达1MiB目标及既有准入阶段诊断，不基于测试尺寸分支。
- C16/C17实际准入helper在扩展生命周期模型各192轮通过：接受后延迟再最终join，拒绝后立即覆写源字，异步worker检查传输源直到完成保持不变。模型不验证GPU缓存序。C17草案133cb9cf808493bfc2abeb1c8b0e47143caf05a61b465ed8ba8912166a182779，尚未部署或构建；wire-tail隔离构建完成前保持canonical C16不变。
- wire-tail诊断仅在既有一元素尾部merge前保存partial/RX，在既有ACK后记录TX/partial/RX/output；不逐分片打印，不改传输和完成协议。overlay f8a0518b51492afa84bc41177dd75d91d35e827363268adef5448100d0753509。新增load和打印仍会扰动时序，只用于定位。

## READ尾部接收可见性证据

- C14矩阵82项全部已运行、原始日志全部哈希归档：79通过、3失败。新增第三错host longlong/OR，PE0 iteration0 index196610 actual31/expected63；日志06698e30fd7c1d2ae57b0fe880b10898a9a6878c504dd0538babb6462676349f。最后19项全部通过；rest报告b3079a0cf04ee5acba15fd38cd1b93a2cba0fee532d11e026deca833d6f3895d。此前设备原地double/MAX偶发错误是独立未闭环项。
- wire-tail库0ddfc75c17904d3d71f941c2c69ce58e657da6d62bd16f8672c611437114c417，冻结v2对象链接APP b5fc0e7eb603acd9f7e231ee9a6a1d896dcfb6b22cd25785d6952a6421922b56。OR90次4320条记录全部一致、exit0，日志3cc2b38df5336f73c268eae75358dc3b850a17ddcdca722f16b5d3976542d06a。
- MAX90次复现exit1，4320条完整记录中两条RX前后不一致，日志5ed244cf8a3c9033b7863f15e4c965720c66fcbb3dbd56cacfd284043e72d985：PE0/WG0/iteration40，partial=18正确、RX在drain/HDP/acquire后的merge前为12，现有ACK后变为19正确，output=18错误；同位置iteration74，RX由4变11，但local partial19遮住错误，output19正确。peer PE8同迭代TX记录与期望一致。
- 该证据将已复现问题定位到READ完成等待之后、接收缓冲稳定可见之前的消费，排除了此次输出算术本身出错及仅由期望值生成错误解释。仍需区分CQ等待过早、DMA可见性与缓存行为；不能单凭此记录宣布NIC/驱动/硬件故障。分析器analyze-wire-tail.py逐PE/WG按调用顺序重建迭代并核对全部六个阶段值。
- C17准入合并已同步133cb9cf808493bfc2abeb1c8b0e47143caf05a61b465ed8ba8912166a182779并开始构建。它不修改READ完成协议，不能视为上述问题的修复。
- C17构建exit0，APP f96fee0afdc20c1bd631dd0c83776f0f2f866addacbd9a0b0280597a9eeb8be2，checker215bf500b36e5c9ce608c5c7f979fc8234f2171fc08038a381511c616af523c6，lib f4adf3788f3d70940eba7762269c6e9c742d5c42bb35cb321290bcffbbcb20a3；manifest3974dbb646eb4bbac9a02a0f2cf0d922ba4ac7e96553e9428a98150a6f92d9a4。13项专项全部16PE通过、无重试。
- C17未插桩host longlong/MAX90次再次失败：PE0 iteration11 index196610 actual18/expected19，日志508dcd4b177808c8ff2cada3d55a5d61112b9054e85e31aa836b41b148494d15，exit1。这是相同READ问题的跨准入候选复现，不能把C17专项通过作为正确性完成。
- C17冻结inplace对象链接APP9ba500bad1a415e58d505aa637f14733abc4435ed06fd305869ca1a5490e6d6c，主机完整两轮六类型原地检查exit0，日志27dac348812e3fe22e8014dfc1e27a5dddf17d334d3f17f847f62e181fafab81。
- wire-cq诊断在wire-tail基础上只读记录READ提交及quiet返回后的SQ post/CQE counter与HDP寄存器地址，不改共享provider。overlay667eec31bcfa764ac94d06df530fdfda88a9a316d70547096ed1002433cf95b6；库e4a423b573ea8c3aca188938bae0b32c82334bfb22ae7323cb57b26f3cec9f86已构建，辅助checker待链接。新增观测会扰动时序，需保留未复现的解释边界。
- C17无插桩完整pilot：host4/8/16/32/64MiB=38.66/55.34/70.27/83.33/90.59GB/s，日志a560f1e30223c98876cfaf91c7ca794b5e5873aab8a2e64bf3546d0748691a42；device512KiB、1/2/4/8MiB=63.74/87.33/95.40/102.22/104.62，日志04fba9034796af1d2824e0d0217d49eb9df066327e7d6282c6ea30d926e686e6。两节点host25/device26连续样本，外部CU0/错误0/max interval<1.002s；无编译重叠。1MiB仍失败，不舍入为88，不作正式验收。
- C18单因素：仅删pipeline每片提交前的额外drain及其同步。依赖核对：新TX由publish_wg完成所有lane写入并join；上片PUT、probe已分别drain；上片credit原子没有TX源生命周期；收到peer credit才允许复用其RX；当前PUT后drain、probe/drain、ready/HDP/acquire、credit及最后drain/join全部保留。首次迭代可能尚有准入控制流量，但它引用独立且保持不变的vote/decision字，不依赖新TX。READ路径未动，既有尾部错误仍未修复。以C17实际1MiB87.33<88为性能失败门槛，后续按同对象双接口验证，禁止以代码推理代替实测。
- C17设备原地fullteam检查exit0，日志c7e22aca0fc4eabffcdf879229ca44db7aba68a343f69ca99a008b166d5b83e1，完整两轮六类型通过；不能据此关闭C14已有的设备原地偶发错误。
- wire-cq checker eaa44a18dc8c04980fab459372d4bb1b43626c2a710b92422edb70896c8ec8d0，MAX900次exit1，43200条完整记录。日志f71291381830cbe609c331cca5ae459ae5acdeb7236de68ff210a95bce4a3d1c；4次RX前后变化（PE0、iteration105/115/121/138），只有iteration138影响本轮MAX输出，output20/expected18。所有观测CQ均合法且完成计数覆盖提交READ，post在等待期间无变化，16PE HDP地址全部非零。不能将此故障简单归为quiet未等到READ对应CQ；已观察到CQ完成后GPU可见值仍变化。
- C19只生成草案，尚未部署：在SMALL每个READ窗口drain之后，使用已有self QP对本地RX做NIC回环读回，完成后再HDP/acquire与merge；探针结果写独立control[96]且不被消费。ComputeNicIdxForQp的两种策略均按QP row或context分配NIC，同team slot的remote/self QP属于同NIC。无新增QP/注册/持久状态、无共享provider改动。该假设仍须GPU验证；不能把NVIDIA GPUDirect一般性资料当Hygon平台保证。草案261aba9fdde8caee9864a07a5865d76c680bcde8d4bffe8ed11f86f53eee9080。

## 网络恢复续跑：C18/C19

- 已只读核对两节点进程，前次C18基础检查已结束；C19构建继续正常运行，没有重启或覆盖旧日志。恢复后完成C18额外六项并下载全部13项日志；每项16PE errors0/exit0/完成标记齐全，无重试，见c18-read64-pipe128-nopredrain-13-correctness-summary.json。它不覆盖尚未解决的READ长重复尾部错误。
- C19源码已双节点同步并复核261aba9fdde8caee9864a07a5865d76c680bcde8d4bffe8ed11f86f53eee9080。build/下mlx5库及冻结测试对象链接exit0，manifest218c386ba91044230bda61c68df9858c36d95431d97b7ca303a3d3749880c0b0；APP f137897da77a8e732e949749e4531ec6345c120edbb3eb75cec6e4491608048e、checker512b2979847a5e99799d5badc349b93563fc8390795962d3281ef113bb409147、库afe87ddbdb5218b218573c5d90719f03e3e8fcc5d558e879e377d3126cb600bf。
- C19首次非插桩host longlong/MAX n2097155、offset1、900次全部16PE errors0/exit0/完成标记齐全，日志b0480d312192608d57a5a5d71f4a88133551a9a302eb3a8d5c0603324a2b128f；资源日志4a6bae015d73df2c64568427e441343158d42d4e8a5d5575c36d8839301d9068。这是针对既有失败的首个正向结果，仍需OR、全矩阵和双接口性能，不能据单次未复现关闭错误。当前未开始正式ABBA验收。
- C19同参数OR900次也全部16PE errors0/exit0/完成标记齐全，日志60e52586fab720f0ae1f586a48569ec1292c33cec19ee3d4bfd1a31c52a41a62，资源7e16ccf5f7c3a849af45f3cb7d51bb30f7a0075096db63599f77e12b3a89bc05。基础7项随后全部通过，边界6项继续执行。
- C18无插桩完整pilot：host4/8/16/32/64MiB=38.69/54.34/70.41/82.37/90.37GB/s，日志12fe9ef51651a597807ecc61e2a3fa04a2f7dafff080337ca2d73e9a6daa29a1；device512KiB、1/2/4/8MiB=63.59/86.07/94.62/101.74/103.99，日志9866521475f81fe906bc12ff4cc6ab8f3fb13ad348bec9a47bef27560b8c875a。两节点host24/device27连续样本、外部CU0、监控错误0、max interval<1.002s，无CPU构建重叠。删除pre-drain未显示收益，1MiB仍未达标；是否保留须最终消融，不以减少语句数声称加速。
- C20仅本地草案（未部署）：以C19为父，只将root逐票HDP/acquire合并为等待全部非零vote后一次HDP/acquire再比较。queue_pair.cpp从当前GPU的hipDeviceAttributeHdpMemFlushCntl获得各QP的寄存器；不是按QP或远端GPU刷新。所有vote在最终join前不可变，等待不依赖root比较结果；保留全部通信、join、负票与模式不一致处理。192轮延迟异步传输生命周期模型通过；该模型不证明GPU缓存语义或性能。草案574e316ec6ae97ee4b87ab3664dfff7e55a8f0987c93e1f01cbd62d474e33f24。

## C19完整pilot、应力复测及C20部署

- C19全部13项专项完成且均16PE通过、无重试；两份原地fixture均两轮六类型/完成标记/exit0，设备日志c2ac650a96af9860fac126e8a05170802de8e880c49e15d7fa2840e070da203a，主机0861692a41f23c685cf3ab296377b4186d995109224b8aa80fd73a36f1c8fc33。冻结inplace对象137751b8636728e9ad152347d77e2c1e3abcb064a59d1a7b62b957332eb43e02，链接C19库得到APP eaf03a9bf8ef661aab1c19fc2774cc59a5c8ef283752eb4a97c5cddae59ea1e0。仍不据复测成功关闭C14原地偶发失败。
- C19无插桩host4/8/16/32/64MiB=38.07/54.48/70.07/82.45/90.27GB/s，日志a5b7d6874aebd567dfa4cfbb98097801aa5bc8e2934c93dc851f5554968f3a78；device512KiB、1/2/4/8MiB=60.79/86.72/96.83/101.02/103.49，日志5d6a644bb0224e2a45ae92705bbb6f9f1981f7e540a4f6b64764a4ab88948e65。host24/device26连续样本、两节点外部CU0、错误0、max interval<1.002s，无编译重叠。正式验收仍未完成，1MiB明确未达88。
- 明确标注CPU构建重叠的正确性应力对照：C19 MAX900日志8e9a085deb2d2eb7c4585d0c72bbe2fabf9fb3e5df8990ca2fea2c1c4e5c80c3；long/OR900日志aceda4a8cf011e74ba4ae3add596b34f4aa97bbf6efa9e168c72a8e6be258247。两者16PE errors0/完成标记/exit0；不是性能样本。
- C14—C18双接口已有监控的端口计数快照间无增量，见rdma-counter-c14-c18-deltas.json；不扩大为未采样首尾也无CNP，亦无进程归属保证。
- 小消息初筛：C19单次device4/16/64/256/1024/4096B的延迟较冻结单次baseline增加超过5%，主机未出现此初筛项；尚非稳定回退结论。4096B处baseline509.15us、C19 602.42us，此点nelems=1024并不进入新hybrid。后续必须用资源合格ABBA确认，不通过调整测试负载或上层入口规避。
- C19实际gfx936/gfx938共6个RS符号LLVM MC解码UNDECODED=0，均含7处flat_store_dwordx4后同asm vmcnt(0)；manifest5f5bcbb44ccca9ffc59ad427b66d499a3c6787fdc4ea3b2bdcfc3d86fb4096d1。gfx936标准device tester的VGPR128、LDS1048与baseline相同，private segment1352→1288；host int两kernel资源字段相同，不能用VGPR增长解释当前小消息初筛。元数据文件含多个YAML块，初版解析只读首块不完整；已修正全块解析并另存metadata-v2，原始notes及初版输出保留。
- C20源码574e316ec6ae97ee4b87ab3664dfff7e55a8f0987c93e1f01cbd62d474e33f24已双节点同步；build/ mlx5库和冻结对象链接exit0。manifest7fae5c94fc32c5185ec70788336a02bfa72539870dd8e6431d08889a136a04ed，APP44f14bde4d10e7e7a3682e154a618d94621646a791ddf8cf60f43e6fc1e5d305，checker8a9a598b253cdb8eb0eeff3450ef7bbbc245cd39444555b968600b3787fef1bc，库d7e572b46d5892aed30f298e50bb965863303f4d3a06c52964d63d8d8039362c。13项专项正在执行。
- C21仅本地草案，未部署：为原地回退补齐与fast pipeline一致的PUT drain→同QP读回probe→drain→ready、接收HDP/acquire及RS私有uncached merge。pWrk末尾保留独立128B并从可分配chunk容量扣除，probe读长度min(payload,8)，支持短尾；Stage1读者join和原QP选择不变。依据是此前PUT可见性见证及legacy缺少相同完成协议的静态差异，并非已证明C14原地失败的唯一根因。保留既有失败作为回归，不将新协议未复现等同充分根因证明；需同冻结inplace对象及完整矩阵验证。草案094a9dd0ecb5414d6943806f57521d1a8b6f9c6c04ce7fbc7b3143874c126693。

## C20首组ABBA与回退路径审查修复

- C20共13项专项全部16PE通过、无重试。单次device512KiB、1/2/4/8MiB=60.43/89.44/94.39/101.39/104.26GB/s，日志04d223453307356dc71819bdfbb23b9c21bf13b4f3a36a189e0ee534f4ae621d；host4/8/16/32/64MiB=38.37/54.35/70.03/82.87/89.54，日志554ebfd74c59052e44cd35803a993f75f4ce805f0414991296b0736026c3748e。两节点device26/host24连续样本，外部CU0、错误0、max interval<1.002s。单次四点超过88不足以判定目标达成。
- c20-device-abba-pilot1按时间ABBA全部exit0，无编译重叠、每节点102连续样本、外部CU0/错误0/max interval<1.002s。1MiB四次依次64.96/87.34/85.79/64.35；B中位数86.565仍低于88，不挑选先前89.44替代。B的2/4/8MiB分别96.87/101.24/104.36和97.05/102.45/103.92。四份原日志SHA及监控见该组summary.json，正式验收仍false。
- 此组有效小消息按日志打印的延迟对应吞吐比较，4/8/16/32/64/128/512/2048B的B中位数较A分别下降7.54/6.70/5.17/5.89/6.49/6.05/6.86/6.27%；4KiB以内均未进入hybrid。仍须多组确认稳定性，但不得忽略该信号。
- C21草案审查发现get_qp_index并非纯索引查询，会递增qp_counter[pe]。初稿probe错误地再次选择QP，已在任何部署前改为传入payload原signal_qp；随后发现原legacy调用由所有lane执行，每个wave lane0均会写非原子计数器。改为仅WG leader选QP，其他lane传0（internal_putmem_nbi_wg对非leader不使用此参数；IPC分支也不使用）。共享QP/provider代码未改。
- 实际selector语句的512线程调用范围模型：C20记录8次选择、返回1失败；C21记录1次、返回0成功，leader选中peer不变。只验证调用契约，不声称模拟了GPU竞争时序。最终C21源码d230bbe0e5fe16b19f661583ebd9d33d0b133abec4a180490e1530837c90150c已双节点同步并启动build/构建；此前094a...和9f04...均仅本地中间草案，未部署。
- C22仅本地候选ed2ca405336cc2947ec61cc78b085522600b3b65f391e599436cb4720ca01143：基于最终C21，只给hybrid函数定义增加__noinline__，不改任何调用者。针对小消息入口布局/调用栈开销做可证伪实验，不预设是已确定根因。基线和C19的float入口符号分别91128/93252B，二者都包含较多callee保存，VGPR未增；不能宣称已观察到寄存器压力增长。DCU KB两次检索未提供此特定问题的直接结论，最终以实际ISA和对照测量判断。
- Ruling: 新增批量正确性fixture复用既有v2数值逻辑，将同82项类型/操作/尺寸/迭代/offset/delay用例置于一次bootstrap后串行运行，每项仍新建/释放原有team和缓冲；这样补充覆盖长生命周期下重复调用，减少重复MPI启动。它不替代冻结单项checker的原失败复现，也不用于任何性能结果。源d6b90b2c82ba760f49fb54205d611bdea23cac6bad5a425a84be5737ed7254f7，独立编译后冻结同一对象；批量fixture编译/运行尚待执行。

## C21回归结果与批量矩阵

- C21 build/ mlx5库与冻结标准/v2对象链接exit0，manifest ee31f374f8ea032c34bb7bc56cf74c0b8d3484cde597321a6eddd5de239872e2；APP7569cd294ebbccbb64d41e86fd0742ab540c2af8988a20f3e08494339d3bb90d、checker3347e75525cd94f74077f28ff06cd20c54a5a60144a4e616efa63f6194fbc274、库cd79233645af743c090a03acd4dd501c638e42362e14255b9d296ebdb71896e4。13项专项全部16PE通过、无重试。
- 批量fixture构建exit0，冻结对象2da6c9edff33d74603b6d4b4d006880b04ac3acbb24013d4be85b81309022d8e、链接C21 APP3e42c48f4b3fcb95b648cbc845d7ba5484bda24800fd8b742b3749aa2940a10e。82项完整通过，1312个case/PE记录均唯一齐全、16PE最终failures0、exit0和完成标记齐全。日志83b66b3d7b4a3b74356f1def182877c43fcc94f4710e7f48a0c48c0417b3d6d5，资源048a01728bc9a7070bcaead6f0438986b3bc68b79a0088229e941226f1b3eff2，逐项解析c21-batch-matrix-correctness-summary.json。仍为正确性结果，不是正式性能验收。
- 冻结inplace对象链接C21 APP aa6af1adc0242479471005b9592b838a7033ff3d1f7d2545a580813218305b64。设备两轮六类型检查exit0、完整通过，日志468826032fc70807ce3b78e3d74be2fe8462d5c2cd0c820b2ad3ab4f0c0ea8fe；主机同对象检查继续执行。旧C14失败记录保留。
- 后续监控v2仅在原10s慢采样中增加hy-smi --showclocks/--showpower/--showtemp，1s KFD采样及测试命令不变；工具帮助已核实支持这三个只读参数。脚本26d0a8679a48a63a60fa1da34319a79a44c79cdd737f0bebc7bd5d4afe2f4218已双节点核验，旧监控脚本及证据保留。10s采样不能保证覆盖短小消息kernel的执行时段，不据单个频率快照归因。

## C21长重复复测、C22构建

- C21主机原地fullteam完整两轮六类型通过，日志7348efc9532c9c45e547534d5276c3d4b2eb1e5398c03c4bed535b0045e43462；既有C14失败继续保留。原冻结单项checker的host longlong/MAX900和long/OR900均16PE errors0、完成标记和exit0。日志分别de2b01ffd79fa449f1e6bf28907c7260d6773a388c3eb249e1db84b2c1ee123a、5bb817705c4867da6545325d3a6e484d5fdca7fc21799db2200aa134981f4e89；MAX与C22 CPU构建重叠，仅作为正确性证据。
- C21固定命令完整pilot：host4/8/16/32/64MiB=37.40/54.46/69.98/82.32/90.16，日志e65181a7fd700ec52611769eff5341710d973d5fc49d590f62dae3ef39a2b6ee；device512KiB、1/2/4/8MiB=60.89/86.01/97.32/101.61/103.91，日志bc8aa60b501a67674d083fe805b0b8d73442238a85206fd9be80bb412d38b242。host25/device26样本，两节点外部CU0/监控错误0，最大间隔host bw61 1.011s，其余<1.002s；未与编译重叠。1MiB未达88，不作正式验收。
- C22已双节点同步ed2ca405336cc2947ec61cc78b085522600b3b65f391e599436cb4720ca01143；build/ mlx5库与冻结对象链接exit0。manifest e72ce67ee31950b86fb78f2339e8c9f12d03c2ce98aeb73b4326df3656f8febf；APP7a3ad29dd878ddd13c4217bd934955beddb7f42aec7c86e4b6c11505490ed499、checker80ff6fef1a7efe9858c0688f3869a8915df59942cc2d8afddaedf928397ff364、库3062f2f74aee2343b5516931bcf10ccb918481249db1681017c91f5588535d3b。仅__noinline__单因素，正确性与性能待验证。

## C22实验结果与C23单因素

- C22全部13项专项及82项批量矩阵通过，矩阵1312个case/PE记录唯一齐全，16PE完成、exit0。批量日志5d36bce3041ca01f71992cd490d8c647f919b53b7192a82aaec0d33fd8050ad5，APP926935d811a79b20a5e2fe65ac7fcaa9452368794eff357ca350ab330f4627ae。
- 原ISA脚本假定公开ctx符号未被内联，C22该符号消失而中止；新脚本按实际ELF地址选择所有相关caller及float/int SUM hybrid克隆。首次新脚本遗漏dccobjdump工作目录，未提取到输出，断言失败；修正cwd并另存v2后2代码对象16符号全部完整解码exit0、UNDECODED0，manifest485fcbb7f1e497a16a77f8e3219885bf9d52d0b3ccaa68cc0f4a012f87f4395c。旧失败记录保留。C22 gfx936标准device tester VGPR128/SGPR108/LDS11288/private1256；C19 LDS1048/private1288，不能仅因caller变小宣称资源占用下降。
- c22-device-abba-pilot1全组无编译重叠，103样本/节点、外部CU0/错误0/max interval<1.002s。A/B/B/A设备1MiB=64.62/87.33/89.20/64.66，B中位数88.265；2MiB=94.90/96.53、4MiB=101.62/101.36、8MiB=104.40/104.52。仅首组pilot，不满足5组正式验收。B在16/32/512/1024/2048/4096B仍较A中位数下降6.00/5.24/5.06/5.78/6.36/6.70%，不能忽略。
- C22主机固定命令完整pilot4/8/16/32/64MiB=37.28/54.27/69.61/81.38/89.77，日志b3b0147c3b2f42fe2257f0dd9ee1c2dd6433e04e6dc6203115dfdd54c2b60a98；两节点24样本、外部CU0/错误0/max interval<1.002s，无编译重叠。
- C23单因素：保留C22函数边界，只删除SMALL及pipeline的初始input-ready本地握手。依据：admit_wg所有lane先publish，再全team第二次join，此后每个接受lane均acquire；输入在读者完成前不可变。保留consumed、READ ACK、PUT credit及最终全team join，未删除payload可见性操作。192轮实际准入helper并发模型通过，仅验证控制字生命周期，不证明GPU内存模型；仍须延迟输入正确性与双接口曲线。源f28e9169d834ffaa1dc7253f86dd7b85621ce87beb6d7f3125917f8bf35de06c，待远程构建验证。

- C22冻结原地fixture APP6393b0887289be19c1f911b7fccab050e01ce16d5174f84f624b6dfaa93cbd27。device/host均两轮六类型全部通过、完成标记/exit0；日志062cb2fb27fdfe581e53a12c78d5f58d1981a76ae4be7237898f746b8bcd9d8d、20156fc8d7df0e5c98f7d3a99540bc377db84b1b619d416ced64068af7314669。测试与C23 CPU构建重叠，仅为正确性证据。
- C22 ABBA慢采样两节点分别80/88个HCU频率观测均1500MHz，junction温度bw61 39–45℃、bw45 33–39℃。不能将10s慢采样代替小消息kernel内的频率/occupancy测量；无证据将回退归为温度或频率。
- DCU KB noinline/LDS检索主要返回通用LDS与occupancy权衡及其他Hygon kernel案例，没有本项目特定归因；保留dcu-kb-rs-noinline-lds.log，不据类比宣称当前回退根因。
- 编译诊断：C22构建日志bc277280fe1577bccbde79066a3933ef07a6aca1dd7fc5c8a0bbf08d76e605a3。早期build.log为增量空日志，不能作为警告基线；初版文本计数受并行stderr交错影响，c22-warning-comparison.json仅保留工具探索，不使用其“new”结论。早期独立诊断build-phase.log已包含本轮所有警告类别，包括DTK的void函数缺少return告警；新RS准入清零循环存在int对size_t的-Wsign-compare，当前范围0..511无越界，最终整理时统一其常量类型后重建。

## C23构建与矩阵结果

- C23 build/ mlx5库与冻结对象链接exit0，源码f28e9169d834ffaa1dc7253f86dd7b85621ce87beb6d7f3125917f8bf35de06c；APP208f7bd1ca91dd5c22573b58c28e26254385076a0f42861921f29504e8bb8ca5、checker6c38ce2c1e45ae177c910509efe6b95268355272a0b7c87dfd156ec3e5b9a8b8、库eaf569baf6eb40bf091b2283a162abe8339a520cd26f12da5e4e0715626aea9d。manifest8d3351c09b3db2f779bd7500bbe8c3874f77e55712d1c8463775720ff455d766。双架构16符号完整解码exit0，ISA manifest00bc8604c015f069982f0912f54f2a913777e6d1592849ecc4da06f9944b48a5。
- 13项专项全部16PE通过，无重试；82项批量矩阵1312记录齐全、全部通过、exit0。矩阵APP69880274e1de9ddf24b9f5c5d67da855b7ecce46cfbc6e50c694f879a8d8f9ef；日志2490676b8fabd8098fcaff4c0f41cc1110d4302ed1103668092b6307db2f2a26，资源daff2f67e76874614e3a0218d6c9a021b7e60f19fa1676b0bdee3c1b5930f73e。
- 主机实际输入延迟fixture复用冻结对象f35836e56604a99eee4b58b1080da7192cc6a9fc6166c03c57a2920db3171f61，链接C23 APPe40e5c5b0c8301090e8a79d6abd9ebb88d9e3ba21bc4e4ce3af021c02a7c2258；与标准v2的host delay参数区别是确实在fill之前排入delay kernel。rank15 MAX尾部90轮正在执行，每轮2500000ticks（25MHz wall clock对应100ms）。不作为性能样本。
- C23实际主机输入延迟90轮：rank15 longlong/MAX n2097155、offset1和rank11 float/SUM n8388609、offset1均16PE errors0、完成标记/exit0。每轮输入fill之前delay2500000ticks；分别覆盖SMALL尾部及流水线边界。日志662239c56ada5c1dbce41d830f0129080eb813f41255ec9a930af933f5e0e7db、ceff11b5835f399d54ebc9f6e503a0f5375aa09422a56803a7269f4f2975dfaf。
- C23 fullteam扩展四项全部通过，两轮六类型/最终完成标记齐全，全部exit0。protocol device日志3b4b937955027cee52654baff0f282adfdd90d66938ce75cccdba979c01ab95c、host9b23e34530229663a225b31578d5b2a9e14f4a7a025da79278577cf4c3ffe2f2；inplace device cd0adef0167d524e47f6b2dd8cc0cb9c17b54849e429d16664486b580cbc0948、host164293073b218f79a1e7657eb5186d8b5ec101a48bc7940b10a36a1f6794aa3a。各链接冻结对象及APP哈希见build-C23-*清单，四项摘要7f064c499ad074a4a12594934ef7a54d6b4e33981782d3b7b9d7535bd04eced3。已知strided共享barrier问题仍单列，未宣称该场景通过。

- c23-device-abba-pilot1全组ABBA exit0，无编译重叠；105连续样本/节点、外部CU0/错误0，max interval bw61 1.003s/bw45 1.002s以内。A/B/B/A的1MiB为64.42/88.83/88.20/64.75。两条B的512KiB、1/2/4/8MiB分别61.51/88.83/96.18/101.87/104.50与62.30/88.20/99.03/101.31/103.66；B日志c69ce77edd047803314139297788a75f12faba6095c8c84aa47ca18e6c7a862c、96ad353356196c7e5d6805a3041edac5d4f148dbdfc5b9194f712c4702a2a462。第一组不代替五组验收。
- C23在4/8/64/128/256/1024/2048/4096B处的B中位数吞吐较A下降5.03/5.27/7.68/5.26/5.06/5.32/5.62/6.15%；仍不得宣称小消息无回退。实际caller代码长度C22→C23仅变化100B，但私有hybrid减约1.1KiB；这些静态变化不证明运行时间归因。
- C24仅本地诊断候选a15cfed2dead328d44d3b2cda1a391c4623e588dc4db86aabeb38fb055e50a50：将函数边界位置由整个hybrid移到RS私有try_wg。两个注解作为同一个“outlined function位置”因素，协议/参数/上层源码不变，C23删除重复input-ready握手保持。依据是小消息从不调用hybrid而仍随新增代码布局回退，需验证隔离新增fast代码能否恢复公共入口的原生成形态；没有证据前不称为已修复。
- c23-host-abba-pilot1全组ABBA exit0，无编译重叠，两节点106样本、外部CU0/错误0/max interval<1.002s。B两次host4/8/16/32/64MiB=39.04/55.58/70.72/82.03/90.03和39.19/55.67/70.59/80.40/90.25；日志f59700d78f3847b230fa0ed016cbedd08f9f35b0647841a7f70dd7d7056de255、ee2565f307dcd4d2161deb7d064c2935a14107dde4992d98b0cfe850fb615aeb。A的8/16MiB=3.53/2.54及2.42/2.57，旧低谷在本组两条B未复现；不扩展为最终多组无异常结论。
- 同Volume两条B中位数对照见c23-same-volume-pilot1.json：主机8/16/32/64MiB相对设备512KiB/1/2/4MiB约89.86%/79.82%/83.21%/88.73%。类型int/SUM与float/SUM、WG布局及context生命周期不同；设备8MiB不擅自扩主机-v测对应2GiB。
- C23原冻结单项checker复测MAX900、long/OR900、longlong/OR900均16PE errors0/完成标记/exit0；日志依次acae9bcf99543c96b70aa5cd5358c462ae7ab4c8b5eda6dd66409596ab00b1cd、446499e1df561df285ac754fbc865ec027560c62f7b74c53efda1330b9b4db58、79f2bc280d5fe7f18047fb69ad79b884b1688325ecae0ca9a0f43ff7ed794f46。与C24 CPU构建重叠，均仅正确性证据。

## C24构建与生成代码

- C24源码a15cfed2dead328d44d3b2cda1a391c4623e588dc4db86aabeb38fb055e50a50已双节点同步，build/ mlx5库和冻结对象链接exit0；APPe92d222ee52d7a5063f5eab483c0d030e73ff5a6a572fb8dfb57670fef4395f4、checker4e1ac9212561a4de93cc2667ff2874819331575234ea76a1d17e5001e7f5080e、库e6f904ed17b19bdbbbbbc99c99cd57d6159f41ef8a579abe194f703bbf945068，manifest c9f70ec87bfd593a150cbf1bcd1fddf275ed6bef7c1b1efaa146e237ac7537bf。
- C24双架构16符号完整解码exit0，manifest775dcba27a6051694fc7f4a22959b3f3a155f277e111bc37bfe3e933a5fc5a85；实际独立函数为try_wg，gfx936 fast float约52352B，device caller53940B。device kernel VGPR128/SGPR106/LDS11288/private1112B；C23对应private1256B。生成形态确已改变，但静态资源变化不代替延迟实测。
- 同时提取冻结baseline真实device caller：3000B，调用91128B公开ctx函数；不能将此前只比较公开ctx大小等同于比较完整kernel布局。baseline caller完整ISA manifest7eed7fd5b41488bfa4252eb5133f157735c68481b42fe268029d9ce68de9522b。
- 当前hipprof -h只列trace/stats类选项，未列PMC/counter选项，不虚构--pmc命令。帮助输出保留hipprof-help-current.log；此前host launch/context与kernel trace证据保持有效。

- C24基础13项和82项矩阵全部通过，矩阵日志80ea522464927ff848d40c8cb61224e083e011e263d7e65c89ada5bad8428fb1，资源ad0ad9e0e8da948961dea6e1ead95ef401919c4e6d364c6e616f6942ec1e3c81，APP40970b305c6d2af2ad1d4348477f085b6c2f95245a94c6762f5f8b0fba86c683。
- c24-device-abba-pilot1资源连续107样本/节点，外部CU0/错误0/max interval<1.002s、无CPU构建重叠。两条B设备512KiB、1/2/4/8MiB=62.38/85.52/93.76/97.39/100.83与61.28/87.14/93.08/98.01/101.19；1MiB中位数86.33失败。有效4B–2KiB吞吐回退约12%–14%，4KiB回退8.86%，比C23更差；拒绝C24，不因private segment较小保留它。两条B日志a01f31597c3b6ebad7a2aa1f0158ecb7c93a21c0950b9f7e846b5348b3513862、7a83b127e8579029ee6895bd14a5b8a05b3ee053863050f20a1b5d61365aeb57。
- 已准备review-only-small-qp.patch，只将reduce_scatter_wg_das原fallback的get_qp_index限定为WG leader；C23基础草案496ef8cd61a4cb66fd7355cceec94005c6b7aaa64e7b6df8f92d739e50d0c7f9。未应用、未上传、未运行。实际语句调用范围模型旧版8次/预期1次退出1，新版1次/预期1次退出0；此模型不证明GPU时序或性能根因。由于这处超出计划中“hybrid及私有helpers”的严格边界，已向用户请求仅此处设备fallback例外，不涉及任何更上层调用或共享QP修改；批准前不部署。

- C24主机ABBA完整完成并保留：B的4/8/16/32/64MiB分别41.10/58.18/72.39/81.62/90.14及40.83/57.86/72.33/82.08/90.72。两节点102/103连续样本、外部CU0/错误0/max interval<1.002s。虽然host有改善，device1MiB与小消息退化，仍拒绝该候选。A1的64MiB63.81低于A4的85.94，保留该基线波动，不挑选剔除。
- 本地及两节点canonical源码已恢复C23 f28e9169d834ffaa1dc7253f86dd7b85621ce87beb6d7f3125917f8bf35de06c；后续性能明确执行归档C23静态链接APP208f7bd1ca91dd5c22573b58c28e26254385076a0f42861921f29504e8bb8ca5，不执行build/中的C24产物。正常build/的最终重建尚待候选确定，不能把当前canonical源码和build/旧库混称同一构建。
- 等待设备fallback单点例外确认期间，继续已授权范围的C23第二组设备ABBA，不部署review-only补丁。

## C23后续对照与C25结束同步实验

- C23第二组设备ABBA四次完成，但bw61第52次KFD采样发生ENODEV，不能证明该缺口的资源状态；整组保留且不计正式资源合格组。两条B的1MiB为86.12/87.14，不能因较慢而删除。
- 第三组设备ABBA四次exit0、两节点102个连续样本、外部CU0、采样错误0、最大间隔小于1.002s，无CPU构建重叠。两条B的512KiB、1/2/4/8MiB分别62.33/86.94/95.05/102.08/103.62及60.62/86.35/97.37/100.36/104.28；日志05a502a51414cbad572a7ee16ac1c8565ca7e0e746a5fbb2824c669eb4c0a120、dc0f26640fcc5358f38c98b2d3254f37dfbf5ecca669629e73357719875f46b8。1MiB仍未稳定达88，未正式验收。
- Ruling: C25仅将SMALL/pipeline末尾本地所有rank握手替换为原有WG publish，保留READ ACK、逐片credit、payload drain和try_wg最终全team join。后者必须等所有输入读者完成，调用者才能复用输入；两条路径均无中途覆盖用户source，原地调用被准入排除。因此本地全rank等待与最终join对输入生命周期重复。保留WG发布避免同时改变lane写入次序。风险是隐藏的复用依赖或硬件可见性差异，必须延迟输入、重复调用、全矩阵及同参数性能验证；不将逻辑证明当作GPU验证。
- C25源码c203b95762e13a9ba63b9c61ec80cc7b7ce6fa5e1d5a211b909e142c75ff76dc，仅私有helper改变；公开设备入口和hybrid函数体与C23逐字相同。此前1MiB实测低于88作为性能失败依据。设备fallback review-only补丁继续未应用，等待范围例外答复。

- DCU KB结束同步检索命中hygon-extend/DeepEP的RDMA/NVL屏障及buffer清零代码，属于类比材料，没有直接证明本项目可删除某次握手；C25依据仍是实际调用图、保留完成协议与延迟输入回归。
- 验收工具25项测试首次因Windows沙箱禁止os.link在临时目录创建硬链接而错误；未改测试，用普通权限原命令重跑25/25通过。两份日志分别acceptance-unit-current.log及acceptance-unit-unsandboxed.log保留。
- Git SSH连接恢复，远程perf/reduce-scatter-optimization仍为09421a514502d2a5f886c6037b1d98b9646c81e9。准备同步已经测试的C23阶段检查点及计划/审查/曲线记录；C25仍为独立在测实验，不把检查点称作最终性能验收。

- C23阶段提交21752cc69d459e8734556b76c407a4284887734d已普通快进推送到origin/perf/reduce-scatter-optimization。提交明确NOT performance acceptance；工作区C25实验未混入该提交。
- C25正常build/ mlx5库及冻结对象链接exit0；APP b95a64122d17d8bcdf490b221bf4784e7abbf0b33febadc74dada3cfec0fa537，checker e3c2ee751e0bb889663a3a645907b12028200290ebe847dabad94a07c374a0ef，库d58096636bd6612a362699801779aed587852f9c71d0d6563db97ae2b322d948，manifest6ee6af3d84367cd5cb87d91c43f44cfb90939509ada371bf9c40b45148be4da8。192轮控制源生命周期模型通过；GPU校验开始。

- C25基础及边界13项全部16PE errors0、exit0、完成标记齐全且无重试，见c25-read64-pipe128-exitjoin-13-correctness-summary.json；82项矩阵1312记录全部通过，日志7cb592397b5a44d6b1d9698961c7f8244f8f934cd970998db4a72118b2079e29，资源8956d2e6a2ed59c8e2c30cdd29705d89c68a107a6de5773227899ad1ae027bb6，APP f625cc01f4971774fced50ed4e719bfea40779a2e836e4a447d21137d23564ba。正确性与CPU fixture链接重叠，不作为性能证据。
- C25双架构16符号完整解码，逐份原日志哈希核验且UNDECODED=0；manifest3a7432774fbb1b2e8e27e0e3b77862bdca3802dbba0d4b1e930cb9c31c9e9ce9。gfx936 hybrid float72984→72380B，device caller仍28464B。caller原始字节不同（含地址/重定位），未据大小相同认定机器码完全相同。

- C25实际延迟host输入（before_fill=1）两项均90轮16PE errors0/exit0/完成标记：longlong/MAX n2097155 offset1延迟rank15，日志276cbec5cad305444413f1d073ab13b938becba14bd3a028fbec30b5b5cd1c11；float/SUM n8388609 offset1延迟rank11，日志b0e4d711366e20eaf6c32e3d3e2c4ed33d57bb83d56f014c44a29b15130e4ea8。fixture APP bf67e6eebc1033589971ee84a879c091fae63ef27ebc7d7f8137bc485e95dc31。
- C25两接口protocol/fullteam与inplace/fullteam四项通过，汇总b34b0631d6d50b1cc3a1f50bedb6b674e8618f01d5455eb986a530bbdaf66867；protocol APP c15eff502524f33992fc65c46c867ccbbd2058d47f48837ba5d5e9edcf9a3860，inplace APP92a7d13dd1b2990007f23ff4e58c81315dff9e2f3881f03834edecbc8b9a6a28。既有strided barrier失败未纳入这四项，也未声称修复。所有CPU链接结束后才启动C25设备ABBA。

- C25设备首组ABBA全组exit0，104连续样本/节点、外部CU0/错误0、max interval<1.002s，无CPU构建重叠。两条B的512KiB、1/2/4/8MiB分别62.64/88.31/96.38/102.45/104.41及62.64/88.39/95.63/100.45/104.96；日志971208baa4bf0d094181d84f58e2fd9c9eda0d5610ca5b04e20f90a9531b7680、83846abfdf36138107064e8b946990e8aca415b2f30cf31d85dff6aa682d632a。1MiB中位数88.35，仅一组，不能宣称稳定达标。
- 同组有效4/16/1024B吞吐中位数相对A分别回退5.457%/6.421%/5.946%，其他4B–4KiB点本组不超过5%；保留c25-small-abba-pilot1.json。小消息路径源码未改，生成代码大小未变不足以证明执行行为完全不变。继续多组确认，不按速度挑选组。

- C25主机首组ABBA：B的4/8/16/32/64MiB分别39.89/56.87/71.36/82.49/89.90及40.02/56.63/71.65/81.45/90.69。两节点102连续样本、外部CU0/错误0/max interval<1.002s；旧8/16MiB低谷在这两条B未复现，A对应2.66/2.53及2.32/2.52。B日志de343f390a3b61999c0a21cc6752d2aff3f4c118e2c30dc6117edf1632e0d84a、e3cc635242026eba550fb09d58d22f87eeed80cf39dd1c9946955de1b6bf748b。
- C25预先固定顺序补跑两接口第2至5组，不因带宽结果提前选组。所有分组使用同一归档APP，脚本run-c25-followup-groups.py；若资源采样不合格仍保留整组。第2组设备1MiB两条中位数87.38，提示首组达标不能代替多组结论。
- Ruling: 报告生成器初稿将Windows控制器和Linux监控UTC直接比较，因两者时钟约1–2秒偏移错误地判定没有覆盖；已改用原控制器的因果握手证据：两个MONITOR_READY均收到后才启动A，第四条A退出后才发送STOP，监控记录controller_stop及完成标记。该顺序由实际执行的监控/控制脚本保证，不调整曲线时间、不放宽KFD错误筛选、不将时钟差当性能根因。原始数据均不变。

## C25五组结果与正常构建整理

- 两接口预定五组ABBA均完成；每接口A/B各10条完整曲线，全部资源合格，无编译重叠。设备四点中位数1/2/4/8MiB=88.010/96.300/101.870/104.185 GB/s，按用户中位数准则四个硬性带宽门槛通过。1MiB全样本86.54–90.72，不能说每次都超过88。
- 主机8/16/32/64MiB中位数56.630/71.635/82.065/90.785。十条曲线未复现原8/16MiB异常低谷；完整曲线、min–max、逐组资源资格及原日志哈希见2026-12-02-reduce-scatter-c25-measurements.md和c25-multigroup-analysis.json。
- 整体验收仍失败：设备16B五组相对A吞吐分别回退6.421%/6.532%/5.345%/6.730%/5.226%，合并中位数回退6.214%，属稳定>5%回退。4B、512B合并回退5.154%、5.114%；4KiB第四组回退20.223%也保留，不作速度剔除。该路径仍未进入hybrid，原设备fallback静态QP并发风险尚未获得范围例外许可，未部署review-only补丁；不声称已证明该风险是性能根因。
- Ruling: C26仅显式写出准入清零循环比较中原本隐式发生的size_t转换，消除-Wsign-compare；不改循环索引、边界、步长、行数或比较语义。源码dad81da8c90e498aa7df03c6a850818d13340a190d616afcffaf6cd70433e6c8。正常build/全目标构建后将比较库/标准APP/配置的完整SHA256；只有二进制逐字相同才复用C25性能证据，否则必须标为新构建重新实测。

- C25原单项checker的MAX900、long/OR900、longlong/OR900三项全部16PE errors0/exit0/完成标记；日志089f7ef8a2c5db8503f4a83b56480740d9c5ceb83aff6b53d01cf7cba09a71b0、54c87f337ceccd1dca79897fe6b0e6fde62e293d4eb3e44475fa53614de799d5、db4339f3afbeb99d1ed10ec6349d455c2bac70b981470e1ae3f2fa591809b0c1。与C26正常构建重叠，仅用于正确性。
- 表述校正：小消息回退用标准日志打印的Latency(us)两位小数计算，不是取得了未舍入计时器原始值。此方法避免BusBw打印为0.00/0.01时的量化失真；约480us处0.005us舍入误差远小于已观察的5%–6%回退。原日志和计算值不变。

- 结束可见性补充审查：C25 SMALL仍保留ACK后的acquire_wg；pipeline返回前的try_wg最终ops.join进入non-PXN barrier_wg→internal_sync_wg，该函数在rendezvous后对所有lane执行__threadfence_system及__syncthreads。实际DTK amd_device_functions.h中__threadfence_system定义为__builtin_amdgcn_fence(__ATOMIC_SEQ_CST, "")，见dtk-threadfence-system-definition.json及厂商头文件SHA。因此并非仅删除最后acquire而没有替代；最终team同步同时承担输入读者join及全lane fence。共享barrier实现没有修改。

- C26正常build/全目标构建达到100%、编译/链接exit0，但完整库/APP哈希不等于C25；构建脚本最后的等价性断言失败，非编译失败。当前库44e5cbf568209b6c266667bd4b67761c24f85f8fcdcab27ea4f6f2f5e09f9240，正常标准APP d7d4abf46d02650391aaa38bec2e287a38755550cc35d32ec48fe7a3790fdf4c，CMakeCache仍9dafe4300230a58ef5bcc3e590e8e8baedb2e8c0f7514bc9b293403d39060b3a，manifest9002d9b2eee0084b99f49ea89d372ebdadbc214f8b23a79c36e492bf0817ab35。严格执行前述规则：C25五组结果继续只代表C25归档，不直接作为当前正常构建的验收成绩。归档C26并重新验证。

- C26归档build-rs-c26-read64-pipe128-signcompare-20261202T095446125Z，标准APP与正常build/相同d7d4abf46d02650391aaa38bec2e287a38755550cc35d32ec48fe7a3790fdf4c；checker17afd9c7eb19c2fae1a2c4d377b6a2b9263e14879ee79a1076d1ca2b1175804b，归档manifestd874f5d0b6cf8a84e5a9b4c3a0317db7db63050cef7e5370711851925e88ddd4。全目标构建相对C25仅tile_rma_tester.cpp.o标准测试对象哈希变化，测试源未改；生产库也不同，因此不解释为只有可执行文件时间戳差异。
- 正常构建日志SHA5e2f9365ac74dc59b66495d31a23cb1ef211b0981d920aec9c55c1f9af69c657，指定1115行sign-compare警告已消失；其他既有警告仍在，不声称整个项目零警告。validate-c26.py已双节点哈希核验并启动完整正确性复验；只有结束后才开展新性能曲线。

## C26恢复执行与独立验证

- C26全部13项专项、82项矩阵（1312条case/PE记录）、四项全team protocol/inplace、两项真实延迟输入及三项900次重复调用均完成。下载后逐份核验日志SHA、退出码、16PE数值结果和完成标记；汇总c26-correctness-verified.json。共享strided barrier既有失败仍未修复。全部fixture链接与正确性序列结束后，才启动新的C26两接口各5组ABBA。
- C25/C26选取的16个RS符号机器码逐字相同，但两架构完整GPU代码对象哈希不同；不据选定符号相同放宽完整二进制身份规则。C26全部16份ISA日志已下载校验，UNDECODED=0。首次本地检查误把正常UNDECODED=0标签当错误，已修正为精确检查其数值，未改原始日志或远程分析。

- C26设备第1组ABBA资源合格，四点中位数88.655/96.085/102.050/103.630 GB/s，仅阶段结果。主机第1组的首条冻结基线A在最后打印8MiB后停滞，300s返回124，尚未执行B；整组排除，原始日志及监控保留，失败汇总SHA 630a997ecc3efda6a24d91250ca410c7bb2e2043b870b25dd5b6bcdbb6aacfdb。两节点各306样本、外部CU0/fault0/错误0，不能归因为资源干扰，也不能称为C26回归。两节点无残留APP后才恢复后续组；原定2–5组顺序不变，末尾追加主机第6组以补足一次执行失败。不修改冻结基线，不因慢而剔除成功曲线。

- 基线主机超时组的资源补查：两节点HCU显存峰值分别28%/26%，采集到的mlx5错误/重试/超时/丢弃相关计数器无增量，见c26-host-baseline-timeout-resource-analysis.json。这些观察仍不能证明NIC或驱动无缺陷，也不能据此确定停滞根因；后续主机第2组完整ABBA通过，不改动或修补冻结基线来取得有效组。
- DCU KB追加检索dcu-kb-c26-small-layout.log命中Hygon gfx936资源元数据/occupancy分析指导，未给出本项目小消息回退的直接归因。当前16个选定符号字节相同与整体代码对象不同都已保存，继续区分静态布局证据和运行时间证据。
- 消融准备：C23与C25标准测试对象及CMakeCache哈希完全一致，源码差异只涉及末尾本地握手合并；已准备独立ABBA监控，将A精确限定为C23归档、B为C25归档。仅准备脚本，尚未执行，不将跨时段中位数差直接归因为该优化。

## 后续私有准入控制实验设计（C27草案，未部署）

- C26前三组1MiB结果不足以证明88门槛。旧独立插桩曾显示准入占1MiB时间的大部分；该证据属于旧候选，不冒充C26当前阶段分解。当前源码可直接确认16PE root fan-in/fan-out每次各8个跨节点控制PUT。拟在RS私有admit_wg内部使用按team rank构造的二项树汇总一致性，再沿同树分发决策；双8PE节点对应每方向1个跨节点PUT。此计数不等于已测性能收益，不宣称限制所有WG聚合流量。
- 保留两次初始化join、所有lane输入publish/acquire、拒绝路径join与接受路径最终join；payload READ/PUT、WG配置、上层接口、scratch布局和共享资源均不变。每个rank汇总子树后只发送一次上行投票，使用独立vote与decision_source词保存两个方向的源数据直到最终join；不会在异步传输尚读源时覆盖。树仅依赖统一team rank/size，不能依赖待投票验证的IPC拓扑，所以局部拒绝或非2次幂团队也能一致回退。
- 先用实际helper的并发延迟传输模型验证单rank否决、不同模式、全部否决、非零first、重复与拒绝后立即复用；另外先让旧实现失败于跨节点控制PUT数量上限。该CPU模型不证明GPU/NIC内存可见性；候选必须重新构建、校验和两接口测量。当前C26正式组完成前只准备本地草案，不切换生产源码或构建。

- C27本地草案45bd21803fd7237f91004239ff7f6d0ed6ab699c5641b7ba2973fbfe3b51a3f6已生成，尚未安装或远程构建。增强实际helper模型覆盖4/5/6/8/12/16 ranks、first0/32、每个rank逐一拒绝/模式不一致、全部拒绝和立即复用，共354轮。旧C26在n4观测跨域控制PUT64而上限32，测试退出1；新树模型每种2次幂团队每轮恰为2个跨域PUT，354轮通过。仍然只有CPU控制与源生命周期证据，不是GPU正确性或性能收益。

- C26主机第3组尾次A再次在最后打印8MiB后300s超时124；首条A与两条B均已完成，也整组排除，保留三条完整曲线和失败部分曲线。汇总SHA 889a0a03de9298ed18ed12a0931f711f884b9d13bc861e4c1ffc7f7df244189f。两节点无残留APP后，继续第4/5组，末尾按时间顺序补主机6/7组；这属于执行错误补样，不按带宽择优。若再次失败，先停下检查，不在运行中跳过失败A。

- 更正此前“当前hipprof帮助未列PMC”的错误记录：hipprof-help-current.log第76–84行实际明确含--pmc、--pmc-read、--pmc-write、--pmc-type、--kernel-name和--kernel-profile-mode。此前工具能力检查漏读，不是工具不支持。DCU KB hipprof-guide.md也列出这些能力，正在核对厂商手册与实际安装版本，再安排独立诊断；不得将profiler数据替代正常性能样本。
- 主机第4组首条冻结基线再次300s退出124，两节点306样本/外部CU0/fault0/错误0。累计三次同边界停滞，主机补组暂停；第5/6/7主机组尚未启动。先完成无该失败的设备第5组，然后进行针对性诊断。已完成B数据继续保留，不用失败组内成功B补足正式样本数量。

- C26设备5组全部资源合格、A/B各10条完整曲线。1/2/4/8MiB中位数87.885/96.225/101.550/104.355 GB/s，1MiB未达88，不用C25的88.010替代；C26自身未通过带宽门槛。主机当前仅第2组资源合格，其余1/3/4组因冻结基线超时排除，未满足5组要求；详见C26独立报告。准备以相同C26 APP先完成当前主机trace，再开展C27私有准入控制候选。

- 当前C26主机hipprof trace已完成exit0，rank0/8各750个RS kernel（25尺寸×10预热+20计时）。rank0在4/8/16/32/64MiB的kernel均值1567.07/2212.80/3488.66/6149.96/11108.72us，stream间隙仅0.63%/0.44%/0.29%/0.17%/0.09%；对应最大值1618.08/2255.20/3532.48/6477.77/11625.93us。rank8同量级，8MiB最大2571.20us。当前这一条诊断曲线未出现旧8/16MiB数十毫秒等待，不能扩大为所有场景无长尾。API启动中位数rank0约5us/rank8约2.4us；记录仅诊断，不加入性能验收。
- 新profile收集脚本初次调用标准验收parser被正确拒绝（只有RS_PROFILE_COMPLETE，没有RS_PERFORMANCE_COMPLETE）。已改为单独核验profile完成标记并从HIP trace解析时序，未篡改原日志或放宽标准验收工具。
- bw61/bw45当前源码、正常build/库与APP及归档逐字相同，两个APP在当前环境的动态依赖哈希相同；部署清单c26-deployment-bw61.json/c26-deployment-bw45.json。不把当前依赖相同解释为未经历史哈希证明的全程不变。

- PMC READ诊断同一C26 APP在打印rank映射后无曲线进展。运行超过300s后按独有RS_PROFILE_DIR+精确APP/参数受控停止；launcher exit143，不伪称600s自动超时或正常完成。bw61仅匹配本任务11个APP/hipprof进程，剩余0；bw45确认无残留。原trace DB被锁/存在hot journal，先前只读查询分别返回database is locked / attempt to write a readonly database，没有修改原文件。该次无有效PMC结论，工具/采集机制原因待查；普通trace成功与PMC模式停滞仅为对照证据。
- C27最终本地草案3c3f871e44841fd95505e07f76a8633114f96fbf68bd92187906a597843f573d同步清理了无调用的local_handshake_wg和两个废弃槽名，所有实际scratch数值偏移不变。354轮增强协议模型再次通过。旧45bd草案保留，尚未安装任何C27源码；C26依旧是canonical。

- C23/C25末尾握手单因素ABBA两接口各一组资源合格。设备512KiB/1/2/4/8MiB中位数变化-0.330/+0.410/-0.072/+0.434/+0.255%；主机4/8/16/32/64MiB变化+2.248/+1.772/+0.835/-0.190/+0.644%。设备1MiB两条B87.29/86.41仍低于88，不将微小变化认定为稳定收益；主机小中消息方向有利。完整消融及身份见endjoin-ablation.md/evidence.json，其他保留优化的最终消融尚未完成。
- PMC原DB/journal/config六文件下载校验，副本SQLite恢复后只有空CONFIG/STR_TABLE。原文件哈希保持不变；回滚未提交事务后无可用记录，不据此断言原运行从未采集任何事件。正在有界验证RS kernel过滤；若仍失败不伪造PMC指标。

## C26检查点与C27实施

- C26检查点22ee6c0fc1e45b35d5c7d8ad59fa4ed4d6e73191已推送origin/perf/reduce-scatter-optimization并独立ls-remote核对；25项验收工具测试本轮再次通过。该提交明确NOT performance acceptance。
- PMC RS kernel过滤重试仍在300s退出124，两节点无残留APP/hipprof。已保留failed-summary和原日志，不虚构PMC值，也不将其等同于普通C26程序必然失败；普通trace完整成功。暂不继续相同PMC模式，使用已验证trace与实际ISA辅助调优。
- C27最终私有准入树实现已应用到本地生产文件，SHA3c3f871e44841fd95505e07f76a8633114f96fbf68bd92187906a597843f573d。按namespace前后逐字比较，RS私有namespace以外全部不变，包括hybrid成员体、公开设备入口和更上层调用。354轮模型通过；开始双节点同步及正常build/全目标构建。这里不以模型或控制PUT数预测真实带宽。

- 网络恢复后续接原 C27 构建进程，未重复启动。正常 build/ 全目标到 100%，build_exit=0；源码 3c3f871e44841fd95505e07f76a8633114f96fbf68bd92187906a597843f573d，APP fa91d4d64fd4bd26b2fb211e44de769e3566bf952f91a004b553871901ac0ed3，库 24840e4881ffc7ec43cbf7829315d5caec3d5ddd0c23fed02b8627fbc0079654，CMakeCache 与 C26 一致。开始归档和独立正确性链接；此时尚无 C27 GPU 正确性及性能结论。
- 覆盖边界复核：354 轮 CPU 模型含每个 rank 单独拒绝、不同模式和乱序交付；既有 GPU protocol/inplace fixture 覆盖正常路径和全体 alias 拒绝，不能把它描述为已经覆盖 GPU 上单 rank 拒绝。树的源生命周期证明与真实 GPU/NIC 可见性验证分开记录。
- C27完整正确性序列exit0，下载后独立复核：13专项/边界均16PE errors0，82矩阵1312唯一case/PE记录，4项双接口fullteam protocol/inplace各12条唯一类型通过，两项真实延迟输入及三项900次调用均16PE通过；c27-correctness-verified.json。旧strided barrier失败继续排除并记录，未宣称修复。
- 两节点C27部署清单及当前动态依赖逐项相同；归档与正常build/相同。16个目标符号实际ISA逐份下载核验、UNDECODED=0。gfx936设备tester资源VGPR128/SGPR108/LDS11288/private1256；冻结基线对应128/108/1048/1352。主机int多WG kernel为128/108/11288/1192，基线128/106/11288/936。这是静态资源证据，不能据此判定当前回退根因或实际occupancy。
- Ruling: 冻结基线主机在C26阶段累计三次超时，C27首轮先执行设备ABBA和主机B-only完整曲线，后者明确不计入正式ABBA验收；用于候选双接口筛选，避免未经诊断继续盲目补失败主机组。待候选测量后继续基线停滞诊断；代价是此轮不能直接形成主机五组验收结论。

- C27设备5组合格ABBA全部完成，每版10条完整曲线。1/2/4/8MiB中位数89.245/97.530/101.810/104.360 GB/s，min–max分别87.47–91.41/95.41–98.49/100.93–102.54/103.68–104.59；按约定中位数门槛四点通过。4/8/64B各组均超过5%回退，合并变化-6.275/-6.423/-6.278%，整体验收仍失败。主机B-only不计正式组数。
- 冻结基线普通HIP trace c27-baseline-host-profile-trace1完成exit0，rank0/8各750个RS kernel。rank0在4/8/16/32/64MiB平均2017.34/40188.26/102287.76/6833.96/11665.92us；8/16MiB最大103329.58/167342.05us。rank8平均40194.79/102308.96us，与rank0相应低谷一致。8/16MiB launch API中位数rank0约5.24/4.80us、rank8约2.41/2.41us，stream间隙比例rank0仅0.0315%/0.0127%。本次复现数十毫秒kernel长尾，未复现300s超时；不能把两者直接视为同一已证明机制，更不能据trace确定NIC/驱动硬件根因。分析SHA7761e5ed5af049fdd6808f32b7c4704c18dc688dfca640e47441e92b77fa8a10；诊断曲线不加入验收。
- 为准入树消融重新链接C26库与C27同一批标准测试对象（旧C26/C27正常全构建的tile_rma对象哈希不同，不能忽略该差异）。对照另名c26-tree-ablation-parent，保留实际对象字节，不覆盖旧C26、冻结基线或C27正常build。链接只在设备五组和基线trace全部结束后启动；当前尚无该消融实测。

## C27消融及C28两层准入候选

- C27检查点4eac1ab0c4880b8adfce474788da19b6a069dc9b已推送并ls-remote核对。源3c3f871e44841fd95505e07f76a8633114f96fbf68bd92187906a597843f573d对应五组设备达标与未解决的小消息回退，不代表最终验收。
- C26旧库以C27同一批标准对象链接的A APP为0ae6c0626a38a4901433382dbf925d5c365f867aaf8919240367ebf03415507c，库仍44e5cbf568209b6c266667bd4b67761c24f85f8fcdcab27ea4f6f2f5e09f9240。实际gfx936上8个选定RS符号与原C26逐字相同；gfx938部分符号重链接不同，未宣称全二进制等价。两接口各一组tree ABBA均资源合格，device1MiB约+0.507%，host4/8MiB约-5.004%/-2.599%。见tree-ablation.md/evidence.json；不将设计PUT数量减少直接归为已测收益。
- C27普通HIP trace c27-host-profile-trace1 exit0、rank0/8各750个RS kernel。rank0在8/16MiB平均2262.15/3525.38us，最大2402.72/3619.68us；rank8平均2279.32/3528.98us。与冻结基线40.19/102.29ms长尾对照，该次候选未复现；不能替代未完成的主机五组或证明所有场景无长尾。分析SHA6a363f7889d40e53b360336856ac56a7fb66cbcf589d8013f98e719b95269df4。
- Ruling: C27树对主机小中消息表现不利，下一候选C28将私有控制树限制到两层：按统一team rank分两组，各组组长汇总，root交换一次组间投票并分发决策。分组不依赖待准入IPC拓扑；奇数团队仍全员参与拒绝。保持每轮2个跨域控制PUT、两个不可变源字、全部join/fence和payload路径。该方向针对串行传播代价，尚非根因定论；若不利则拒绝候选，不扩大上层边界。
- 新增实际helper控制路径深度模型：C27在8rank最大深度3、超过2而失败；C28在4/5/6/8/12/16rank、first0/32共354轮通过，乱序交付另354轮通过，拒绝/模式不一致/立即复用仍覆盖。该深度约束是新优化属性，不把C27模型失败说成功能错误或硬件死锁。
- C28源码c9b985a097cac351d4476e617fba87bc3ab99da580f6e7203d011c866e8aec2d已应用本地并双节点校验，namespace以外字节与C27相同，正常build/全目标构建开始。首次生成的apply_patch使用了不支持的数值hunk标题而被拒绝，文件未改变；修正为工具支持格式后逐字匹配快照。不把C27实测移用为C28证据。
- C27候选trace完整监控核验补充：bw45外部CU占用峰值1，bw61为0，各30样本且无监控错误。该诊断不是资源合格对照，明确标注受干扰，不用于正式验收或干净因果比较；前述kernel时长仍是原始观察。设备五组ABBA及tree双接口消融的监控均独立核验合格，不混用资格。
- PMC可用性独立诊断：bw61 HCU0、gfx936、8个1M元素读写kernel，未带rocSHMEM/MPI；plain、普通trace、同参数pmc-read模式均exit0且逐元素正确。PMC CSV实际8条kernel且SQ_INSTS_VMEM_RD/WR均非零，CSV SHA10efc2a568d73d0eeaee46ef99bffbe5b2a20c1fa56fb9c9c7a341d13a6e5af7。证明当前工具/单卡基础计数器可用，不能再笼统说PMC不可用；先前16rank rocSHMEM停滞仍未解释。该程序8MiB分配、前后八卡显存预检通过，与C28 CPU构建重叠，仅工具诊断，不是RS性能数据。
- 双节点16进程独立HIP探针（无rocSHMEM初始化/无GPU间通信）：plain模式16rank数值校验与退出均成功；rank0/8同时无过滤PMC时90s退出124，14个非采集rank及rank0共15个rank完成，rank8未打印完成，只有一份HIP_PROF:finish。随后bw45单独运行与bw61完全相同的过滤PMC程序/参数成功。两个容器ps核对无探针残留。MPI探针无kernel filter，而两节点单卡有pmc_probe filter，故不能将差异唯一归于MPI或节点；已证明采集失败不必依赖rocSHMEM通信，尚未定位工具/环境交互根因。原错误/日志不删除、不计RS验收。
- C28正常build/全目标构建exit0：源码c9b985a097cac351d4476e617fba87bc3ab99da580f6e7203d011c866e8aec2d，APP4b9f47afe0997b20cf763903ee8924c54d916bf8c5023736a6a493307a872ab5，库3cf47de1515f9559e839c37d48598271452cd84dcf8ef114e520a2ec9cef814a，CMakeCache与C27一致。正在归档和链接独立检查器，尚无C28 GPU正确性或性能结论。

- C28续跑前核实：前三项设备正确性通过，第四项host-int-8m在bw45显存71%/70%预检被拦截，未启动数值测试；原sequence/log/exit已保留下载。资源恢复至两节点CU0、显存0–2%后，以独立resume1序列和host-int-8m-retry1标签续跑，未覆盖原失败或重复前三项。
- C28双节点部署JSON除node字段外完全相同；16份选定ISA下载校验、UNDECODED=0。与HEAD C27逐字比较，RS私有namespace以外全部不变；c28-scope-audit.json。当前仍在执行完整正确性序列，暂无C28性能结果。

- C28完整正确性最终独立核验通过：13专项/边界、82矩阵（1312条唯一case/PE记录）、4项双接口全team协议/原地、2项真实延迟输入及3项900次重复调用，全部已执行PE errors0。c28-correctness-verified.json保留前序失败关系；共享strided barrier既有失败仍未解决，不称全项目正确性全绿。
- 最后longlong/OR900首次运行在bw45显存预检55%、CU100%后出现rank9/12 hip allocation OOM并退出1，未产生数值结果。资源恢复空闲后单独retry1按原工作量通过；原log/exit/resources及两份中断sequence均保留。没有将环境失败当作算法正确性失败或有效性能样本。
- 本地收集脚本首次因82项矩阵摘要已提前生成而open(x)失败；改用重新计算全部记录并与已有摘要一致性核验，原摘要不覆盖。重跑collector通过，C28_CORRECTNESS_VERIFIED 13 82 4 5。两接口固定参数初筛现已启动，无CPU构建重叠。

- C28设备首组ABBA完整exit0，但资源不合格：bw61/bw45外部CU峰值8/70，连续样本127/123，bw45显存峰值91%。四条完整曲线全部保留并整组排除，未按带宽挑选。B2/B3在1/2/4/8MiB分别77.56/66.26/91.90/80.16与51.95/64.70/81.95/91.55 GB/s；仅受干扰观察，不判定达标或算法回退。
- 主机C28 B-only完整exit0，4/8/16/32/64MiB为37.85/43.83/51.72/78.69/90.24 GB/s；两节点各27监控样本，bw45外部CU峰值70，资源不合格，不作为跨接口差距或低谷消除结论。详见c28-measurements.md及c28-evidence.json，完整曲线、源码/二进制哈希、监控均保留。
- Ruling: 本轮已连续出现显存预检拦截、OOM及完整ABBA受外部负载污染，停止在当前资源状态下追加正式组；保留C28为正确性检查点，等待稳定窗口后按时间顺序继续，不调小heap/测试工作量或终止他人进程。代价是四点硬性目标、主机五组、消融及最终验收本轮不能完成。

## C28空闲窗口续测

- 用户确认远程恢复空闲后，实查bw61/bw45八卡CU均0，显存0–1%，无本任务GPU残留；重新运行部署核验，源/正常build/归档/依赖均与原C28完全一致。复核清单另名c28-idlewindow-deployment，两节点SHA与原清单相同。
- 原设备pilot1与主机screen1受干扰样本继续排除。新执行顺序为设备c28-device-abba-pilot2、主机c28-host-abba-pilot1，均固定ABBA；先依据实际执行/监控结果决定后续，不改变工作量或计时。主机冻结基线若再次失败，保留失败组并继续诊断，不自动用候选单曲线冒充对照。
- 空闲窗口首组两接口均资源合格且完整ABBA exit0：device pilot2两节点107连续样本，host pilot1两节点105样本，外部CU0、监控错误0。设备1/2/4/8MiB候选中位数88.910/96.665/102.020/103.530；主机8/16/32/64MiB为55.970/71.355/81.620/91.695 GB/s。两条主机基线仍在8/16MiB约2.6GB/s，而候选没有对应低谷。仅一组，不据此宣称关闭长尾。
- 设备首组合格组4/32/64/4096B吞吐回退5.721/5.103/5.467/6.088%，保留并继续多组检验。预先确定后续顺序device3→host2→device4→host3→device5→host4→device6→host5；每次仅一个GPU任务，无性能快慢筛选，遇执行/资源错误保留证据后停止重新评估。
- 后续device pilot3完整执行但资源再次变化：bw61/bw45外部CU峰值70/78，141/142连续样本，整组排除；队列按预定资源守卫退出，host pilot2尚未启动。KFD证据确认外部活动不是本任务APP：bw61 PID2143818 python3，bw45 PID2327597–2327604 /workspace/.venv-v040/bin/python；详细时段和峰值见c28-pilot3-foreign-activity.json，未终止这些进程。
- 停止GPU测试后开始仅CPU链接C27库+C28同一标准测试对象，另存c27-twolevel-ablation-parent，供两层准入单因素对照使用；不改正常build/、canonical源码或冻结基线。当前尚无此消融实测。
- 小消息计时只读核对：TeamReduceScatterTest在创建context后、完成skip轮后以wall_clock64记录start，在循环及WG同步后记录end；标准Latency来自max_end_time-min_start_time。主机launch API与context创建不直接包含在该计时区间，不能用启动开销作为小消息回退的解释。不同代码生成/等待路径影响仍待定位，未据静态资源字段直接归因。
- C27库+C28同对象消融链接完成exit0，APP SHA0ad0eca70377b40cf4803701283d698cf9ddf6fda00c2403680e239c8b27a415，原库仍24840e48...、checker仍3754f80b...；build manifest d6f6cffd6e061598d966b5a03da2b161ecd48c5963b4762ba6a116d7768b5742。ISA清单6ecf2e855388f0ad11e8cf1a4f777b34ccd8f4a0a9a53a0b92515384ef54cec0：gfx936八符号大小相同但原始字节均与旧C27不同，gfx938八符号相同。不能宣称重链接APP等同旧C27，更不能沿用旧性能；该消融尚未运行。
- 两次DCU KB检索记录small-callgraph/small-stack命中相关Hygon资源元数据与其他kernel案例，未提供本项目未执行分支导致小消息回退的直接证据；不以这些案例替代本项目生成代码或实测根因。
- 消融16份实际ISA日志下载哈希均核验，UNDECODED=0。逐条比较gfx936八符号（相同指令数）共160条差异，均为s_add_u32的十六进制立即数，其他操作码/寄存器文本相同；gfx938无差异。该观察与重链接地址变化相符，但未做完整重定位目标证明，不宣称二进制/性能等价。详细c28-ablation-relink-instruction-differences.json；此消融仍待稳定窗口实际测量。

## 用户选定C28，转入冻结验证

- 用户要求在保持C28性能数据基础上继续验证。冻结当前源c9b985...、标准APP4b9f47...、库3cf47de...，保存完整旧实测参考c28-user-selected-reference.json（SHAed4d524e56885fe1b38fd623455779158e6887d33022428e8aeaab98ad70abcf）及源码副本。不再主动更换算法；如发现必须修复的缺陷，另建候选并重新验证，原C28源/产物/原始样本保留。未将用户满意解释为豁免小消息或五组门槛。
- 当前实查双节点八卡CU0、显存0–1%，无测试残留。正常构建和归档保持冻结身份。下一预定序列device4→host2→device5→host3→device6→host4→device7→host5，旧device1/3和host screen1仍排除；不覆盖或复用旧组编号。
- 按superpowers请求一次冻结实现的独立只读全实现审查；审查与远程GPU测量互不影响。源码不因此自动修改，最终验收状态仍以实际证据为准。
- 冻结复验device pilot4的A1和B2原始曲线完成，但B2的SSH控制连接及两节点监控连接均reset/exit255，ABBA未完成；保留整组并排除，未用B2的90.41/96.11/100.85/103.70 GB/s替换已冻结合格样本。随后的上传/收集也出现连接超时。
- SSH重置后本任务两只host monitor仍在写文件，导致下载前后哈希不一致。按已核验完整argv和节点仅TERM bw61 PID1326395、bw45 PID1775695；先前下载副本另存interrupted-download并标记未通过remote hash，再收集停止后的日志。未终止其他GPU进程，也未把截断监控改造成合格记录。
- 独立审查未发现C28新增阻断性实现缺陷；完整记录2026-12-03-reduce-scatter-c28-frozen-review.md。无调用get适配器作为轻微项延后，过时索引更新；旧超大输入int偏移、strided barrier及公开fallback竞争保留边界裁定。准备的单rank原地/其余rank非原地夹具只链接冻结库，生产源码和标准APP不变。

- 独立非对称夹具构建成功，APP11212a76...、对象edc41da2...，C28源/标准APP/库不变。device和host均exit134，在short/SUM n=1025首次进入分层路径时数值失败。不同rank的dest对称偏移不一致，legacy按本地dest换算远端地址；正在用同一对象链接冻结基线对照。不能将本测试标为通过，也不先判为C28新增准入缺陷。
- 基线诊断链接首次在读取本地才有的源码快照路径时失败，尚未写构建日志/产物；改读已部署baseline.json的源码hash后重新同步运行。该失败是诊断脚本路径问题，非编译器或生产源码错误。

- 同一夹具对象链接冻结基线成功；基线设备/主机均exit134，short/SUM n=1025错误集合与C28一致。确认为既有混合dest布局兼容性问题；API注释未明确同偏移约束，不能直接宣布调用违规。该夹具没有隔离准入协议，单rank拒绝GPU验证仍有缺口。原C28正确性通过项继续独立有效，整体不能宣称全绿。
- Ruling: 保持用户选定C28与既定性能工作量，继续统一缓冲布局的性能复验；不为新增的既有混合布局诊断失败悄然改算法，代价是该兼容性缺口继续未解决。预定新顺序device5→host2→device6→host3→device7→host4→device8→host5，原失败组不覆盖。
- 一次只读远端ps/构建日志查询自动审批超时未执行；原构建会话随后正常返回exit0，因此未重复查询，也无未完成的必要审批动作。

- device pilot5四曲线exit0，两节点160连续样本、externalCU0；但bw61末样本159读取外部PID1880770出现Errno19 No such device，按既定监控零错误规则整组排除。候选1MiB89.66/81.58，组中位85.620；全部保留，不因低值改规则。该读错误不等同硬件故障，也未证明其造成1MiB波动。复查八卡CU0、bw61显存4–7%、bw45 0%，满足入场；预定续序host2→device6→host3→device7→host4→device8→host5→device9。

- host pilot2四曲线exit0，两节点122连续样本、零遥测错误；bw61外部python3 PID1907455/1920014在样本16/85的CU峰值10/18，整组排除并停止后续GPU队列，未操作外部进程。候选8/16/32/64MiB组中位55.420/70.490/73.170/90.890，仅记录观察。两接口仍各一组合格ABBA，不增加验收组数。

- 追加验证后双节点只读核验通过：canonical源、正常build/和归档标准APP/库/Cache、依赖与冻结身份一致。postfreeze部署清单SHA仍为bw61 a4ab8485...、bw45 0ccb5bdb...；C28生产未被本轮独立诊断或测试改变。
