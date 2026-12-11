# QK1跨迭代等待：只在既有QK0后移控制上增加一个变化

状态：CPU源代码与事件模型阶段，尚无本变体GPU性能。两个完整目标仍为(1,40,170100,128)和(1,40,510300,128)。完整FA与constant-P诊断分别建立控制/候选，共四份隔离源码；控制均沿用已测QK0后移版本，不能把结果差值叫成相对原生未修改版本的总收益。

原顺序为每步PV0→QK0→PV1→wait QK0→QK1→wait QK1。候选仅把wait QK1移到下一步PV0之后、QK0之前。首步没有前步待延迟QK1；后续使用当前s_full_producer_phase异或1等待前步；循环后有步骤时补最后QK1等待。零步、首步、phase回绕、多个persistent tile和尾部必须分别检查。

QK1读scale列96..103、写S1列128..255；跨过的PV0读P0列32..63、写O0列256..383，SF复制写64..71，互不重叠。下一QK0的SF写224..231与S1重叠，因此必须在延期wait之后，且原P1-drain named handshake保留。保留全部TC commit、K/V consumer_release、TMA stage状态、Q release和最终PV；不能把异步完成通知改为普通arrive。

[NVIDIA PTX tcgen05内存模型](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#tcgen05-memory-consistency-model)区分异步操作、明确的pipelined配对和完成观察。这里不假定异步操作自动按发射顺序完成。commit跟踪先前同组mma/cp；通过mbarrier观察对应phase完成，仍须核对编译后的实际路径。源代码仅mma函数改变，除目标wait/编译期条件及Int32常量外，调用AST多重集不变。

CPU事件模型核验两个初始phase、零步/一步/多步、目标shape循环数1328/3986和persistent组合共24种情况，逐项检查每个QK都有恰好一次正确phase的观察、最终pending清空以及非wait事件多重集一致。该模型不替代真实同步合法性或GPU精度验证。

下一步先编译并检查两臂完整SASS、资源和local spill；核对只变化MMA角色附近，softmax/O/TMA工作保留，再做非对齐shape的20次逐位重复。完整FA还须同量化输入控制输出逐位相同，并通过分块FP32质量门；诊断版只主张与其控制一致。只有这些门通过后才运行两个大shape的固定配对主kernel时间、动态MMA/TMEM工作和周期；预热10、正式2，不改GPU时钟，不操作其他任务。
