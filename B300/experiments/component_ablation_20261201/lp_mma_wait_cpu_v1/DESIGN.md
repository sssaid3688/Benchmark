# QK0完成等待放置实验

独立母本为constant-P + local scale=1 + Oskip，原score-drain和stats等待均保留。本轮不直接删除QK0完成等待，而把它从QK0后移到PV1提交之后、QK1准备之前。每轮两个S-full wait和全部commit/phase数量不变。此选择保留明确的本线程完成观察，不依赖仅凭named barrier推断跨线程TMEM顺序。仅修改mma函数；未改变生产FA。

原顺序：PV0 → QK0 → wait QK0 → PV1 → QK1 → wait QK1。
新顺序：PV0 → QK0 → PV1 → wait QK0 → QK1 → wait QK1。

QK0写S0列0..127，读scale224..231；PV1读P1列160..191，写O1列384..511，scale copy写192..199。四列SF布局已由host-only CuTe编译和实际UTCCP确认。PV1与尚未完成的QK0无上述TMEM冲突。QK1的scale写96..103与S1写128..255均在保留的QK0 wait之后；下一轮的S0/P0/SF复用和所有K release路径仍受原QK1 wait约束。原P1 acquire、V consumer_release均保留，后者使用TCGen05Mma commit追踪之前异步MMA完成，未改成提前CPU arrive。prologue、persistent bridge、最终PV/O和q_stage=1保持原样。

参考[NVIDIA PTX的tcgen05内存模型](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#tcgen05-memory-consistency-model)：异步指令只有规定的配对才有隐含顺序，commit通过mbarrier追踪mma/cp完成。这里不假定所有tcgen05操作天然按发射顺序完成；所有可能冲突的后续QK1操作前仍显式等待QK0。库中的MbarrierArray.wait调用cute.arch.mbarrier_wait，TCGen05Mma arrive调用cute.nvgpu.tcgen05.commit；本轮不修改其实现。

实施后仍须检查实际SASS的等待位置、所有MMA/UTCCP/P写入和TMA数量，完成五个非对齐H40长度的重复对照，再运行(1,40,170100,128)和(1,40,510300,128)。这是数学诊断版本之间的一致性验证，不是正确FA golden。
