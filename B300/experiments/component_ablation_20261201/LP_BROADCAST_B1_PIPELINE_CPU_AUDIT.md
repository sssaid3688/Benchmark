# LP-FA4 broadcast_b1：握手与低扰动流水采样审计

本文件是源码分析和插桩设计，未运行 GPU、未修改 upstream。分析对象为本地 `lp_fa4_comparison/source_snapshot/lp_fa4/src/lp_fa4/cute/`。所有行号以下列原始文件为准；实际编译前必须重新核对 SHA。

| 文件 | SHA256 |
|---|---|
| flash_fwd_sm100.py | 13a0d60b47a5a21743f3a536d9cfb9d4c5afa01ac7b99cb0b65efce9822565ed |
| blackwell_helpers.py | a4e14e0135fdae17240b693b8e1f60a14b71104b724cecbb934aef5d5e49f909 |
| interface.py | 5c9cee62ebded611151dc1315e13144c64cd20e628e2c117bc34e7e14372b3ef |
| mxfp8.py | 1716eba8743bbda4407eb28b2a64a4a1392570bf1c06ca4a6efe7ee79c2d2574 |

## 实际分支

`bench_lpfa4.py:97–114` 从 BF16 `(S,H,128)` 量化真实 Q/K/V，`rceil`，Q/K orientation=`hdim`、V=`seq`；`mxfp8_broadcast_b1` 只向 `mxfp8_flash_attn_varlen_forward` 传 `broadcast_q=True`，不传新的kernel tuning。`return_lse=False`，B1、非因果、`num_splits=1`（206–209）。

**这里的双 Q 是同一个 CTA 的两组 Q，不是旧 FA 的两 SM。** `flash_fwd_sm100.py:214–216` 对 blockscaled 明确要求 `not use_2cta_instrs`，CTA group=1；`interface.py:994–995` 固定 tile M/N=128。长序列在 `interface.py:1137` 取 `q_stage=2`，因此一个 work tile 覆盖256个Q行。warp角色见 `flash_fwd_sm100.py:319–325`：softmax0=0–3，softmax1=4–7，correction=8–11，MMA=12，epilogue=13，loader=14。

两个 H40 shape 的全序列 KV tile 数 N 分别为1329、3987；Q work tile 数/头分别为665、1994，总 work tile 数分别为26600、79760。基于 `interface.py:244,327–372,1165–1187`：B1满长度填充率为1，不进入低填充 lookup；工作量足够采用 persistent scheduler；broadcast+external_mx 且 N≥16 开启 `unroll_external_mx`。`flash_fwd_sm100.py:293–304` 因而开启 `unroll_kv`。这意味着跨 work tile 的末 PV/下个首 QK 桥接路径也必须审计，不能只看稳态循环。

### 调度器名称与实际物理 CTA（后补实际源码、NCU 核验）

`broadcast_q=True` **没有把 Q 改成4D，也没有移除 Q offsets**。`mxfp8.py:426–442` 仍把 packed Q 和 `cu_seqlens_q` 交给 `_flash_attn_fwd`；`interface.py:1621` 因而仍传 `is_varlen_q=True`。`flash_fwd_sm100.py:308–309` 选中名为 `SingleTileVarlenScheduler` 的类，但不能由类名推断它只运行一个 work tile。

实际下载的 `tile_scheduler.py` SHA256 为 `a27f43d9b249ebb4cc4e559180f60bc32b0001b689dbe12d5aff4b62cf49d752`，本地保存在 `lp_fa4_comparison/cpu_source_audit_v2/tile_scheduler.py`。该类在984–985把 `args.is_persistent && scheduling_mode==STATIC` 写入参数；1077–1081计算 `grid_x=min(SM_count,logical_tile_count)`；1300–1304在每轮把 `tile_idx` 增加 `gridDim.x`。broadcast 在1113–1150用共享 Q 的已知长度直接分解 batch/head/m_block；default 分支用 offsets 与 warp prefix mapping。两种长序列非因果路径都可采用这个 persistent 实现；broadcast 额外启用 KV unroll 与上述跨 work tile 桥接。

真实 `lp_ncu_broadcast_170100_v2/capture.csv` 为 grid `(148,1,1)`、block512、SMEM190464 B。因此26600/79760是**逻辑 work tile 数**，不是物理 CTA 数；每个 CTA 连续处理多个 work tile。实际 correction SASS 的 persistent 外循环为 PC `0xc560` 至 `0xeaf0`，里面嵌套 N−1 双 Q correction 内循环；两个 guard 分别为 `0xc7b0→0xccf0`、`0xcd90→0xd2d0`。采样必须记录逻辑 work tile，不能把同一 CTA 的多个 work tile 拼为同一 softmax 行。

blockscaled 在 `flash_fwd_sm100.py:190–191` 强制 `split_P_arrive=0`。普通非blockscaled的分段P发布和 `blackwell_helpers.py` 的部分PV inline-PTX路径不是本基线的活跃分支。

## 数据与握手

`pipeline_s_p_o` 不是普通单生产者单消费者数据流（1258–1269）：MMA提交S完成信号，softmax等待S；随后 softmax 的P写完与correction的O修正完成共同作为consumer release，MMA必须等双方到齐才提交PV。该barrier的参与者数量包含4个softmax warp和4个correction warp，不可改成单warp参与。

| 边 | 发送侧 / 数据发布 | 接收侧 / 保护对象 |
|---|---|---|
| Q、SFQ GMEM→SMEM | `load_Q` 4116 acquire空槽；4118 Q TMA；4120–4124 SFQ TMA使用同一个full barrier | MMA prologue 2294 wait Q；跨work桥2751–2753 wait下一Q；Q最后在2613–2614 release |
| K/V、SFK/SFV GMEM→SMEM | `load_KV` 4180–4186 acquire并计完整tx bytes；4202 data TMA，4204–4208 scale TMA同barrier | MMA 2297/2427/2516 wait；V在双Q都用完后2507–2509 release，K在2605–2607 release；不能提前释放给loader覆盖 |
| QK→S TMEM | prologue 2408、steady 2596 `pipeline_s_p_o.producer_commit_w_index(stage)` | softmax 3353 `consumer_wait_w_index_phase`，随后3354–3375读S（无mask的SM103 blockscaled可用LD.RED） |
| S尾部已被softmax读完→对侧QK scale允许写入 | softmax stage0/1：3382–3392 TMEM load fence，再 named barrier arrive MmaP0/MmaP1 | MMA stage0在2543–2547等MmaP1，stage1在2548–2552等MmaP0；随后2553–2563复制SFQ/SFK→TMEM并store fence |
| acc_scale→correction | 3421–3426 scale写TMEM并store fence；3433 每warp stats named barrier arrive | 3606 每warp配对 arrive_and_wait；3608–3614读scale、TMEM load fence；3617 warp ballot决定是否rescale |
| P→PV | 3458–3459写完整P到TMEM，3467 store fence，3473 `s_p_o.consumer_release(stage)` | MMA 2436等待 **P与O两方共同完成**；2452–2462 SFP/SFV SMEM→TMEM+store fence；2484–2492提交PV |
| O rescale→PV | 3623–3624真实条件体；3847 TMEM load、3849–3850 packed multiply、3853 store、3854 store fence；3626 release | 同上2436 acquire；即使跳过rescale也必须执行3626 release |
| stats slot可复用→softmax下一轮 | correction 3627释放 `q_stage-1-stage` 的stats empty槽；初始3595、尾部3631有特殊release | softmax 3476 acquire；unroll基线3475先更新row_sum，再等待；不要把反向stage release“简化”为同stage |
| 最后PV→最终O | 2746/2854 `pipeline_o_acc.producer_commit(stage)`；普通非unroll分支在2690 | correction 3679等末O，然后归一化、TMEM读、写SMEM O；3932 shared fence；3701通知epilogue；3703再释放s_p_o允许新work tile复用O |
| SMEM O→GMEM O | epilogue 4042等O_epi，4044 TMA store、4045 commit | 4048 bulk wait(read=True)后4049释放SMEM槽，不能在异步store读完前复用 |

TMEM布局见362–381、2134–2156：S0=0、S1=128；O0=256、O1=384；P0=32、P1=160（FP32列单位）。MXFP8 P占32列，PV scale base=64/192，QK scale base反用对侧已排空S尾部=224/96；第一对QK暂借O1/O0放scale。所有512列均被复用。**它是带真实数据生命周期的地址重用，不能删除对侧S-drained named barrier。**

MMA steady顺序（2424–2609）为 `PV0(i) → QK0(i+1) → PV1(i) → QK1(i+1)`。QK之后的 `s_p_o` full wait（2597–2601）在 external_mx 分支保证QK使用的scale已经安全结束，避免下一PV覆盖相邻/复用scale。跨persistent work tile桥2695–2816重复末PV、O_full提交、下一work QK、S_full完成等待；首轮 `is_first_persistent` 在3380跳过stage0 named arrive也是协议的一部分。

稳态没有每轮独立O_full等待：2501–2505、3620–3622明确说明，下一S完成和stats到达已保证前一PV结束。不能为画“漂亮的MMA执行段”添加额外wait，这会改变原流水。

## 最小 globaltimer 采样建议

仅在独立copy/overlay编译 timer-on。timer-off必须维持原二进制或至少所有device函数机器码逐字相同；新路径不修改upstream。不增加任何硬件barrier、fence、全warp同步、printf或kernel内等待循环。

以 `(launch, CTA, work_tile(m_block,head,batch), q_stage, KV执行序号, role, slot)` 为键，采样一个CTA的一次有效work tile，优先head0/batch0/m_block0、每role固定warp/lane0。MMA和loader的 `elect_one` 不能被额外线程进入；时间戳应放在原调用前后，并在最终SASS中确认它相对现有wait/commit的位置。独立固定大小全局buffer、每次launch有效标志复位，主机只读最后一次launch，避免旧条件体时间戳混入。

**执行序号j不等于n_block。** loader/softmax从 `n_block_max-1` 倒序处理（1891、3197、3226）；统一 `j=(初始n_block_max-1)-n_block`。MMA steady循环的PV属于j=i，随后的QK属于j=i+1；correction的第i轮rescale属于收到的新S的j=i+1。推荐窗口j=8–23和128–143；q8193可激活early，q18433可激活late。首个残块j=0有mask且可能不用LD.RED，要单独标注。

| 采样role | 最小点位 | 只能如何解读 |
|---|---|---|
| softmax0/1（warp0/4） | 3353等待前后；3392之后S load/drain完成；3433 stats发布之后；3452 exp/convert调用之后；3473 P发布之后；3476 stats-slot acquire前后；3478之后row_sum完成 | S等待、load/drain程序段、max+stats、exp/convert程序段、P发布、slot等待；不是孤立指令周期。unroll中row_sum在3475，要在实际分支旁记录，不能误标3478 |
| MMA（warp12） | 2427 V等待前后；2436 P+O等待前后；2484/2492 PV调用前后；2516 K等待前后；2543–2552对侧S-drain等待前后；2581/2589 QK调用前后；2599 full wait前后 | 提交和显式等待侧程序跨度。PV/QK调用返回不等于异步MMA执行结束，不能把条宽标成Tensor Core忙碌时间 |
| correction（warp8） | 3606 stats等待前后；3617 ballot之后；3624条件体前后；3626 release之后 | stats等待、真实执行体和发布；每tile先置flag=0，真实body里置1。若要证明所有correction warp都skip/execute，另采warp8–11四个flag；一个warp的flag不能代表全CTA |
| loader（warp14，若分工改变需按实际load_warp_ids） | load_Q 4116、load_KV 4186 acquire前后；4118–4124/4202–4208 TMA提交前后 | 空槽等待与提交程序跨度；不能称GMEM传输完成时延 |
| epilogue（可选warp13） | 4042 wait前后、4044–4045提交前后、4048 wait前后 | 最终SMEM→GMEM提交/等待，不混进steady KV tile曲线 |

先只保留等待边界、整个P发布区间、整个correction体；细分exp/max/row_sum会增加寄存器活跃范围和存储次数，只有第一组图不能区分原因时再增加第二套独立探针。若采样单warp，需要明确其他warp进度不可由此推断。每role按自己的15个完整tile周期统计wait/program/uncovered；不同role重叠，不能相加为整核成本。

采样至少经过同shape timer-off/on输出摘要一致、baseline精度门、early/late完整范围和所有flag检查，并用相同父版本/策略自己的off-on-on-off主核时延估计扰动。空档AB只能标为观测，不能称独占或正式扰动因果估计。**绝不在globaltimer探针上运行NCU**；实际TC活跃度来自独立未插桩普通计数器。

## 证明 MMA/TMA 没有被DCE

源码中的“还有函数调用”不是证据。实际MXFP8 helper是 `blackwell_helpers.py:62–82`：按Kphase设置SFA/SFB、ACCUMULATE，再 `cute.gemm`；不是后面那些显式 `has_side_effects=True` 的普通FP8/FP16 inline-PTX helper。不能用不走的分支证明保留了本路径MMA。

1. 固定输入shape、编译参数、CuTe/CUDA版本、源SHA、cubin/SASS与所加载kernel身份。timer-off需匹配原始机器码；消融变体逐一保留原Q/K/V、SFQ/SFK/SFV TMA数据流、stage计数/phase、所有上表握手和QK/PV调用。
2. 对最终PTX/SASS按CFG和循环分析，而非仅字符串总数：分清QK（SMEM A/B）、PV（TMEM P + SMEM V）、scale copy、commit/wait；核对首轮、steady、跨work桥、尾轮所有静态副本。消融若使score值不再用于softmax，仍须证明QK对应的实际MMA和SF copy没有被编译器删掉或分支绕过。
3. 动态模型：每个有效256Q-row work tile有2N个QK tile调用和2N个PV tile调用；每tile内指令数由 `cute.size(tCrA.shape[2])` 的实际编译结果确定，不能把一个Python调用假定为一条SASS指令。B1 H40 S170100/510300分别N=1329/3987，work tiles=26600/79760。边界Q行和K残块仍执行tile，mask不等于少发MMA。
4. 另外用**未插桩**变体测普通硬件 tensor instruction/operation counters，核对各消融与baseline动态数量一致；再测可用TMA相关普通计数器并核对其计数单位和模型。单靠tensor utilization百分比不能证明工作量相同。输出精度或uniform-P oracle、同策略摘要同时通过仍不能替代机器码/动态数量检查。
5. 若通过源码把P改成常量，或移除score load，DCE风险增大。不得为了“保留MMA”随意加新的全局dummy依赖后再当作原生消融成本；优先基于已编译CFG做目标算术修改并审计全部非目标指令，或给显式依赖的版本单独命名并测自身开销。

本审计没有运行编译/计数器，尚未得到实际指令数、瓶颈百分比或MMA执行时间。这里只给出了这些结论必须具备的证据链。
