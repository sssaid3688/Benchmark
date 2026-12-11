# 单 CTA 的 TMA / 驻留操作数配对

状态：实现草案，尚未编译或运行，不是结果。

M128/N128/K128、cta_group1，SS 的 A/B 为 SMEM，TS 的 A 为 TMEM、B 为 SMEM。每组四条 K32 MMA、两条 SF UTCCP，所有 MMA 贡献到最终输出。block512、动态 SMEM190464。producer warp13、MMA warp12；各自 elected lane。1/2/4 个 stage 分别检查串行和重叠。每个 SS/TS+stage 内 resident/TMA 通过运行时参数选择同一个函数，不重新编译 consumer。

TMA 使用真实二维 tensor-map：B 为 128×128 个 FP8 byte、128B swizzle；SFB 为16×32个scale byte、无swizzle。A及SFA常驻。CUTLASS布局为 Sw<3,4,3>，B各stage基址和步长均1024B对齐。二维维度/步长/box与swizzle约束按 [CUDA Driver API](https://docs.nvidia.com/cuda/cuda-driver-api/group__CUDA__TENSOR__MEMORY.html) 设置；实际CUDA13头文件及运行时编码成功仍需验证。

producer等待该stage上次MMA完成的empty barrier后，arrive.expect_tx(16896)，发出B和SFB的两次TMA；consumer观察full后提交SF复制及MMA，再commit到empty。resident控制保留相同full/empty协议，expect_tx为0、不发TMA；因此测量包括供给的完成机制，不能把差值称为纯指令延迟。consumer最后等待最终commit后才停止clock64。SF复制与读取由同warp排序，跨warp和SMEM复用由显式barrier保护，依据 [PTX tcgen05同步模型](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#tcgen05-memory-consistency-model)。

输入池1/8/64/256个tile，每CTA独立地址。性能输入在不同tile地址处内容相同，均为逐行/逐K非均匀的1/2值，以保持resident/TMA数学工作相同；仅改变地址工作集。正确性模式让数据和scale随tile变化、19组跨stage回绕，独立host golden验证，能够发现读旧stage。resident正确性模式按自身驻留stage序列建golden，不冒称此时两臂数值一致。

每次预热10次、正式2次。内部clock64从consumer主循环前至最终MMA完成，含循环/供给等待和提交，不含初始化、输出读回或host开销；producer可能在计时起点前提前少量准备，拟合group斜率时应保留固定项并披露。每个launch取最慢CTA，再取两个launch最小值。实际MMA/TMA/UTCCP计数、完整计时控制流、寄存器/溢出和输出门通过之前，不进入正式矩阵。使用实际L2/DRAM计数确认来源，不根据输入池容量直接断言缓存命中。

这是供给微基准，不直接冒充两个完整FA shape的性能；后续候选仍需回到两种H40长序列验证。
