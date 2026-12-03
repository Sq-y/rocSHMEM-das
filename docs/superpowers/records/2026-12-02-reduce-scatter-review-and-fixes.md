# Reduce-scatter 审查与修复索引

本轮计划：../plans/2026-12-02-reduce-scatter-performance-tuning.md。
实验、源码/二进制 SHA256、失败样本和实测值的完整记录：2026-12-02-reduce-scatter-performance-tuning.md。
状态：执行中；当前实测候选C25，C26为显式类型转换整理（正常构建成功，产物不同，独立复验中）。本文件不是最终验收报告，历史候选条目保留当时状态。

当前已验证：C25的13项专项、82项矩阵、双接口全team protocol和原地、两种实际延迟主机输入，以及MAX/OR原单项各900次。两接口各5组资源合格ABBA完成，四个大消息中位数88.010/96.300/101.870/104.185 GB/s，硬性带宽门槛通过；整体验收仍未通过，16B五组均稳定回退超过5%。此前READ及原地错误的原始失败不删除。完整曲线及全部样本见[实测报告](2026-12-02-reduce-scatter-c25-measurements.md)和[证据清单](2026-12-02-reduce-scatter-c25-evidence.json)。

## Kernel 语法、同步及可见性

| 发现 | 处理 | 验证与限制 |
|---|---|---|
| 固定8路局部归约暴露内联16B store源VGPR过早复用；对齐float结果部分写0 | C8在RS私有store_system的同一asm内加入vmcnt(0)，覆盖gfx936/gfx938，保留glc/slc | 独立无NIC/IPC leaf复现旧版失败、新版四路径通过；13项GPU校验通过。完整LLVM MC解码确认等待实际存在；gfx938仅编译/ISA，实测硬件为gfx936 |
| 批量READ/PUT需要明确目标槽位、源生命周期、完成与可见性的不同职责 | READ使用独立NIC inbox，SMALL各窗口独立RX范围；准入保留初始化前后两次join，接受路径等待非零决策并在最终join前保持源字不变，拒绝路径另join；payload保留drain/probe/ready/HDP/credit | CPU延迟完成模型仅证明控制流程假设；GPU专项检查与最终矩阵另行记录，不能仅凭fence视为RDMA完成 |
| 单WG窗口不能约束所有WG共享QP的聚合压力 | 只声称局部READ窗口/单credit分片；未新增跨WG全局状态 | 主机与设备WG及context生命周期不同，逐接口实测，不按测试编号选择算法 |

DCU KB支持资料与实际代码证据分别标明在执行记录中。LLVM上游hazard规则是辅助来源，不当作Hygon供应商故障公告。

## C++ 语法与潜在问题

- 向量读取先检查16B对齐，使用memcpy/bit_cast建立实际对象；不通过Pack指针对T数组作违规类型解引用。
- RS私有store helper为put_asm构造其实际读取的整型对象；向量内联asm的异步寄存器使用另由C8修复处理。
- 源/目标完整heap范围、乘法上限、非重叠、scratch容量均在映射前判断；不同PE的本地准入结果必须经过集体投票，不能单PE提前进入fallback。
- CPU模型的Windows long宽度不能代表Linux LP64，已补Linux sizeof(long)==8运行；显式记录这一验证范围修正。
- 现有编译警告需与冻结基线区分；不把编译exit0等同于无警告，不改变全项目警告策略。

## 架构、维护性和定义位置

- 运行时修改限于src/gda/collectives/reduce_device.hpp内RS私有namespace及hybrid_reduce_scatter_wg_nopxn适配层。主机分片、WG/kernel参数、公共API、共享provider/QP和全局资源管理保持冻结。
- helpers分别负责scratch布局、IPC映射、向量/尾部局部归约、准入、SMALL窗口、pipeline和完成协议。入口只作准入与路径选择，命中提前返回。
- NativeOps保留成员作用域中的私有context访问。每个适配器注明leader或全WG调用契约，禁止将leader-only操作混入需要全WG参与的函数。
- State是单次调用状态，没有新增GDATeam持久字段；源指针保留完整nreduce步长，输出偏移遵循elem_offset/elem_count。
- 临时候选与诊断放tmp/scripts，原始证据放tmp/logs；标准测试器未修改。C14已校正READ64注释；最终保留候选仍须核对pipeline分片注释与实际配置。

## 已有框架缺陷与实验工具修复

| 项目 | 结论与处理 |
|---|---|
| strided team、多wave的共享barrier索引 | 冻结baseline也在stride2、512线程、n=8停滞；64线程控制通过。internal_direct_barrier_wg的j初值遗漏wf_id乘stride。属于既有共享代码，用户边界内不修改；不计为新RS回归，也不宣布该场景正确性通过 |
| 外层timeout终止wrapper后EXIT trap误写0、MPI子进程残留 | 原失败保留；按明确APP/参数清理自身进程。辅助runner改内部timeout --kill-after与显式TERM/INT退出码，完成标记及所有rank结果与exit共同判断 |
| dccobjdump在首个s_endpgm截断函数 | 改用DTK LLVM MC API按ELF符号真实范围解码，要求UNDECODED=0并保存对象/字节/工具哈希，不改生产机器码 |
| 无效性能样本或不足样本误判达标 | 验收解析器拒绝非完整曲线、失败退出、重复日志与hash不符；始终overall_accepted=false，资源资格、ABBA顺序和正确性独立审查。25项单元测试通过 |

最终完成仍需同一生产构建下的完整正确性记录、两接口各5组合格ABBA、四目标点中位数均≥88GB/s，以及无未解决的可复现异常突降。

## 原地及READ修复历程（各条为当时状态）

- C14在hybrid内部legacy局部归约后增加全rank读者完成join，防止alias输出覆盖其他IPC slot未读完的输入。冻结baseline和C12均失败的host int/SUM n524305/i16384，在C14完整host原地fixture通过。
- C14设备原地出现一次double/MAX n262145错误；冻结baseline一次通过、C14后续两次通过均不能消除此失败。当前列为未解决，独立fallback-witness构建对比普通与uncached receive load，尚未以猜测修改共享helper或provider。
- C15仅补齐大消息64KiB对照，继承C14回退状态，不等同正确性问题已解决。所有性能候选均不得绕过此正确性门槛。
- 扩展矩阵新增未解决项：C14 host long/OR n2097155、offset1，第3迭代尾部actual63/expected127；矩阵55通过/1失败/26未执行。C14复测90次通过；冻结baseline同对象90次对照330秒未完成后受控终止，不能把两种不同失败合并成同一根因。正在以隔离SMALL尾部见证区分局部归约、发布与接收。
- 后续又观察到相同PE0/index196610的host longlong/MAX iteration6 actual18/expected19，以及longlong/OR iteration0 actual31/expected63。后者在首轮发生，故不能将所有失败解释为前一轮数据残留。原始日志分别8fbea1c2782c74deb7d551f721c42e525f3eecb413b468ca1a47abccd1fc250b和06698e30fd7c1d2ae57b0fe880b10898a9a6878c504dd0538babb6462676349f。
- 准入主动投票候选C16通过13项专项检查，但这些检查不覆盖上述全部失败组合；设备1MiB单次pilot82.32<88，未晋升验收。C17草案仅合并接受路径第三次准入join，以非零决策等待及函数末尾既有join保证控制源生命周期；拒绝路径仍在返回前join。必须通过后续GPU校验及双接口测量才能保留，不能把CPU模型当GPU正确性证据。
- 进一步见证将SMALL尾部错误定位到READ CQ完成后、接收数据稳定可见前的消费：wire-cq的43200条记录里出现4次RX前后变化，所有对应CQ均已覆盖提交READ、HDP地址非零；其中一次造成MAX输出20/expected18，exit1。原日志f71291381830cbe609c331cca5ae459ae5acdeb7236de68ff210a95bce4a3d1c。不将此证据扩大为NIC/驱动硬件根因。
- C19候选在RS私有NativeOps中增加同NIC self QP读回，使用独立control[96]探针，再执行既有HDP/acquire/merge。没有共享provider或主机路径修改；已构建并通过原失败MAX工作量900次首次检查，后续验证未完成，修复状态仍为待验证。
- C19累计四次900轮检查（MAX、longlong/OR；构建重叠MAX、long/OR）全部16PE通过；13项专项和双接口原地fixture也通过。保留旧失败，完整矩阵与最终实现验收仍待完成。
- 新增明确C++并发缺陷：legacy get_qp_index调用原先在全WG执行，ActiveWFInfo令每个wave的lane0递增共享非原子qp_counter。C21仅WG leader选QP，内部PUT全WG契约不变；probe复用该原索引而不再次递增。调用范围模型旧代码8次/预期1次失败，新代码1次通过。没有修改共享QP实现。
- C21同时将legacy接收协议与已验证fast pipeline对齐：独立scratch probe，payload drain/readback/drain后ready，接收HDP/acquire后私有uncached merge。不会把“静态发现协议缺口”包装为已证明原地偶发错误的唯一根因；需要冻结失败fixture和新增完整矩阵实测。当前已同步构建，尚未验证。


## 后续编译与代码布局检查

- C22增加hybrid定义的noinline已通过双架构实际链接、13项专项、82项矩阵及双接口原地校验。实际device kernel LDS由1048B增至11288B，VGPR仍128；函数边界虽减小caller代码，不能直接认为降低硬件资源使用。首组ABBA仍有小消息>5%回退，优化待定。
- 准入清零循环的int索引与size_t常量比较触发-Wsign-compare；数值范围固定512词，当前无负数或溢出风险。记录为待统一类型的编写规范问题；不得用关闭警告替代修复。
- C23只删重复input-ready握手；审查依据是准入publish→全team join→每lane acquire已建立输入发布。保留最后读者join/ACK/credit，不扩大到共享barrier/provider。需实际延迟host输入回归证明，不以CPU控制模型替代。


## 小消息路径的独立静态发现（未修改）

`reduce_scatter_wg_das`原有fallback也在全WG范围调用`get_qp_index(pe, wf_info)`。`ActiveWFInfo(ThreadScope::wg)`对每个wave分别得到logical lane0，`get_qp_index`对同一非原子`qp_counter[pe]`递增；与C21修复的hybrid legacy调用范围问题相同。此函数体在本轮冻结baseline与当前候选逐字相同，SHA256为6ff8c4f82a743b809c595416c7c46f013f2b4b118a74f654f63d1d8d94f4f219。

这是已有并发风险，尚未证明它造成当前小消息性能差异，不将静态代码风险包装成性能根因。本轮运行时修改仍限于hybrid及私有helpers，未借此修改该fallback或共享QP实现。是否会阻碍最终小消息验收须继续以实测判断。

## C25/C26后续审查

- C25用最终team join统一承担local input reader结束握手，保留WG publish、READ ACK、逐片credit及payload drain。全team、两种实际延迟host输入、82矩阵及原单项900轮均通过。
- SMALL仍在ACK后执行acquire_wg；pipeline最终non-PXN internal_sync_wg在rendezvous后对所有lane执行系统fence及WG同步。实际DTK头文件证实__threadfence_system使用seq_cst builtin；无共享barrier修改。
- C26为清零循环索引显式写出原来的size_t转换，保持语义及源文件行数，正常全目标构建后按完整SHA256验证是否与实测产物相同；不会以源码看似等价代替该核验。
- 设备小消息fallback的静态QP并发风险及具体未应用补丁另见[单点修复审查](2026-12-02-reduce-scatter-small-fallback-review.md)。此处超出原hybrid私有边界，未擅自修改；是否造成性能回退仍未证明。

- C26正常全目标构建exit0，指定sign-compare警告消失；两架构16个选定RS符号与C25机器码相同，但完整库/APP/GPU对象不同，已按新产物独立通过13专项、82矩阵、四项全team、两项真实延迟输入、三项900次重复调用。新的五组性能复验进行中，未沿用C25验收成绩。
- C25删除末尾握手后，local_handshake_wg模板及input_ready/consumed槽名已无运行时调用。它们不生成新增运行时工作，但属于后续候选收敛时应清理的私有遗留定义；当前只记录，不在性能组中途改变生产源码或二进制。

## C27私有准入树审查与验证

- C26后续设备五组实测已结束，1MiB中位数87.885，未达88；主机冻结基线重复超时使合格组不足。上述“复验进行中”为当时记录，不能解读为当前已通过验收。
- C27只在`reduce_scatter_nopxn`内把root逐rank汇总/广播拆成二项树汇总与决策传播；树依赖统一team rank，不依赖尚待准入的IPC拓扑。拒绝和模式不一致传播到全team，非2次幂尺寸也有一致父子关系。
- 上行vote与下行decision_source分开存储。每rank完成子树汇总后才第一次提交上行PUT；提交后不覆盖源字，直到拒绝join或最终payload join完成。保留两次初始化join、逐lane发布/获取及完成协议。
- 已清理C25遗留的无调用模板和两个槽名，实际scratch偏移不变；namespace前后字节均与C26相同。没有修改公开设备入口或任何主机侧调用。
- 实际helper的354轮CPU模型覆盖单rank拒绝、模式不一致、非零first、非2次幂、拒绝后立即复用；乱序交付模型另行通过。旧root实现失败于跨域控制PUT计数上限，新树在双等大2次幂域每轮2个跨域PUT。该计数只证明控制协议属性，不是性能收益或GPU/NIC可见性证明。
- 正常mlx5全目标构建exit0；13专项、82矩阵、双接口4项fullteam protocol/inplace、2项真实延迟输入、3项900次调用均通过并逐份核验日志。GPU用例未专门注入单rank拒绝，该覆盖目前来自CPU模型；既有strided barrier失败仍独立排除。
- 两节点源码/库/APP一致，gfx936/gfx938共16个目标符号完整解码。实际资源与性能独立记录于[C27实测报告](2026-12-02-reduce-scatter-c27-measurements.md)，最终分支审查及整体验收尚未完成。
## C28 两层准入审查与验证

- C27/C26同对象消融显示，二项树减少跨域控制PUT并未带来同量级实测收益；一组主机4/8MiB分别约-5.004%/-2.599%。C28将私有准入树限制到两层，以验证串行传播深度的影响；这仍是假设，不能直接认定性能根因。
- `AdmissionTree`与`admission_tree`均放在RS私有namespace；rank0和第二组组长各自汇总连续子节点，其他rank只向其组长发送。ranks由已有准入范围限制为4..16；奇数团队也有唯一父节点并覆盖全部rank，拒绝决定仍经统一协议传播。
- 不可变vote/decision源字、scratch布局、全部必要join/fence、payload READ/PUT/ACK/credit及最终drain均保留；namespace以外与C27逐字相同。源码SHA256为`c9b985a097cac351d4476e617fba87bc3ab99da580f6e7203d011c866e8aec2d`。
- 实际helper模型在C27的8rank深度约束上RED，在C28共354轮及乱序354轮GREEN，包含单rank拒绝、模式不一致及立即复用。此RED针对新增深度属性，不表示C27原有功能错误；CPU模型不替代GPU可见性证明。
- 正常build/编译链接成功，两节点源、APP、库及依赖清单一致；16份ISA解码完整。13专项/边界、82矩阵、4全team协议/原地、2实际延迟输入、3项900轮重复调用均通过下载后的独立核验。一次显存预检拦截和一次分配OOM已保留，恢复资源后仅重试相应项目。
- 待验证项：C28自身两接口性能、保留优化消融、小消息稳定回退及最终五组验收。共享strided barrier已有失败和公开fallback并发风险未因本次检查而关闭；尚未进行最终全分支独立审查。
