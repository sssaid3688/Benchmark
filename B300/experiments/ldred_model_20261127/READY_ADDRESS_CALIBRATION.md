# Mixed/vector ready检查：失败预测与独立38-cycle验证

## 结论与控制范围

uniform ready36不能直接迁移给vector/mixed地址；两类原先36预测都失败，计时等待部分最小值和中位数都多2 cycles。条件结果校准为38，已通过新条件的前瞻验证。所有实验均独立于FA整体时间，无NCU、SourceCounters或globaltimer。

每个配对二进制只有结束clock的一个write-tag wait位不同。producer间隔和开始间隔分别控制；无PTX回退，逐条SASS与资源元数据检查。512线程、单活跃warp、CUDA报告shared总量179632 B，零spill。Mixed22寄存器，vector24寄存器；两种支架外部指令不同，因此两种地址形式之间不声称是单比特因果对照。

## 完整经过

1. `ready_mixed_source`为原来未运行编译原型的host改动，64条设备指令完全一致。host在检查前保存完整buffer，包含失败时可追溯的数据。两种barrier状态、两种parity、地址偏移0/64的64次smoke全部通过；正式条件涵盖间隔2/3、开始间隔1/7、32/128窗口、前后顺序。1344次启动全部输出正确。36预测失败，控制窗口3/4/9/10，等待窗口39/45；由此产生探索性的38候选。
2. 初次`ready_vector_source`中的恒等shuffle被编译优化，PHASECHK仍是uniform地址。仅编译，没有GPU启动；完整产物归档。第二版利用`lane L`读取`L xor L=0`的shuffle保留正确地址，机器指令为`[R15+URZ+0x2bc20]`，setup在计时外。24寄存器、零spill。原始36预测保持不改，同时在该版本首次GPU启动前新增冻结的38前瞻预测。
3. Vector-v2共1344次启动，完整输出通过。原始36预测失败；前瞻38的64个正式条件最小值/中位数通过。最大窗口尾部比38模型多9 cycles，全部保留，没有重新放宽事先1-cycle的最小值/中位数容差。
4. Mixed新留出使用地址偏移16/32、64内部窗口、开始间隔3、producer间隔2/7、两种ready parity、前后顺序。设备指令与原mixed原型完全一致，只改host运行参数及配对控制字段。672次启动全部输出通过，32个正式条件通过冻结38预测。没有拿已经看到的旧混合地址条件重新冒充留出。

合计3360次有效启动，96个前瞻正式条件。失败的是参数迁移预测，不是FA输出精度；生产FA没有修改。所有原始输出与时间戳逐字节校验，SM时钟取同一SM的差，不比较跨SM时钟原点。每配置预热10次、正式10次。

## 模型迁移及闭包

5处uniform保留36，6处vector/mixed条件采用38。原生首次wait观察距离全部至少2；探针producer间隔为2/3/7，其中一处原生producer间隔1但更晚观察，其迁移另有条件。稳定地址/phase和已完成barrier的测量不能识别晚到producer或混合资源争用。

新图以ready0原始图及其已证资源约束为基础，加原uniform边及新vector边。以前61-derived约束均未使用。加强前当前图精确环比2231/3，重新资源闭包：

|新轮次|新约束|精确环比|
|---:|---:|---|
|1|17670|2269/3|
|2|4295|2296/3|
|3|160|2296/3|
|4|0|2296/3|

独立二维后缀和检查全部35192窗口，最大额外加强为0；环及所有边的整数势函数证书均通过。综合约束`T≥786`，完整最大瓶颈仍未证明。

## 可追溯文件

`ready_mixed_summary.json`和`ready_vector_v2_summary.json`保留原36预测失败；`ready_vector_candidate38_frozen.json`记录vector运行前冻结的候选；`ready_mixed_heldout_plan.json`记录新留出。`ready_address38_validation.json`综合报告前瞻38结果。

完整源代码、二进制、原始SASS、日志、GPU监控、每次完整buffer都保存在`ready_address_raw.tar.gz`（服务器）及同内容的`ready_address_raw.tar.xz`（本地），本地逐项验证后才规范化展示文件。此前模型和本次CPU证明在`address_ready_model_raw.zip`保留。当前入口与证明为`ceiling_comparison_address_ready.py`和`pipeline_address_ready_closure_summary.json`。
