# constant-P / local-scale / Oskip：实际内存流量

两个shape均为(1,40,S,128)。主核与内部等待实验的control完全相同，完整cubin SHA256为e3a855c31af095b9e9e23e448b8dbce6e166392ea2c9fe35e29eb22b3650a1e2。这里没有新的kernel修改，没有插入时间戳。所有臂仍是故意改变FA数学的诊断。

每次10次预热、worker发射2次正式调用，NCU选1次主kernel；traffic 3 passes、smem 4 passes。以下速率只除以同一次NCU设备时长，不拿NSYS最优时延代替分母。

## HBM、L2和TMA

| S | NCU诊断ms | HBM合计GB | HBM平均GB/s | L2合计TB | L2命中率 | TMA读取TB |
|---:|---:|---:|---:|---:|---:|---:|
| 170100 | 210.971712 | 11.398306 | 54.028 | 1.207577 | 98.02% | 1.195493 |
| 510300 | 2203.525792 | 2958.875741 | 1342.792 | 13.608041 | 62.68% | 10.748657 |

两shape的TMA输入读取都精确匹配Q/K/V payload加每32个数据一个scale的模型：`payload=C×256×128+C×2×N×128×128`，`TMA read=payload×33/32`。TMA指令/请求和历史原生、oneadd对应值相同。修改softmax数据路径没有删掉输入TMA工作，但HBM实际流量和L2命中仍可能随调度与缓存状态变化。

TMA raw store仍为3483648000/10450944000 B，等于逻辑BF16 O的2倍。该计数差异尚未解释，保留原值，不把它重新定义成逻辑输出或认定重复写O。

## 经过SMEM的工作

| S | LSU read wavefront | LSU write wavefront | UTCCP | MMA A | MMA B 1CTA | elapsed cycles/逻辑步 |
|---:|---:|---:|---:|---:|---:|---:|
| 170100 | 668362 | 22064027 | 1131244800 | 9049958400 | 18099916800 | 1530.695 |
| 510300 | 2422079 | 65800246 | 10176099840 | 81408798720 | 162817597440 | 1528.733 |

两shape每逻辑双Q/KV步均为UTCCP 32、MMA A 256、MMA B 512个raw wavefront，与之前未删softmax的对应工作量相同。独立布局模型给出每步SMEM读取：Q作A 32768 B、K/V作B 65536 B、scale 4096 B，共102400 B；KV与scale的TMA填充为33792 B/步，另有Q一次性填充和epilogue/LSU摊销。

沿用此前明确标注的128 B/cycle模型假设，读侧等效800 cycles，TMA填充为264个128B份额。它不是本机B300独立测得的读写峰值；读写端口是否共享、是否与MMA重叠尚无此轮实证，不能直接把800+264当成实际SMEM耗时，更不能把wavefront计数当作逐段互斥cycles。

本轮作用是补齐constant-P版本自身的内存证据：MMA/scale所需SMEM工作和TMA输入工作确实保留。它还不足以单独断定SMEM、TMEM或HBM中的哪一个造成剩余约三分之一非TC时间。此前跳过内部stats-empty没有周期收益；下一层候选是具有源码完成链依据的score-drain通知消融，见NEXT_SCORE_DRAIN_DESIGN.md，仅为设计。

## 采集与排除记录

| 批次 | eligible | 原始监测标签 |
|---|---|---|
| smem_170100_gap1 | False | FOREIGN_GPU_ACTIVITY_OBSERVED_EXCLUDE_PERFORMANCE, PROCESS_ACTIVITY_OBSERVATION_UNKNOWN |
| smem_170100_gap2 | False | PROCESS_ACTIVITY_OBSERVATION_UNKNOWN |
| smem_170100_gap3 | False | PROCESS_ACTIVITY_OBSERVATION_UNKNOWN |
| smem_510300_gap1 | True | NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES |
| traffic_170100_gap1 | True | NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES |
| traffic_510300_gap1 | False | PROCESS_ACTIVITY_OBSERVATION_UNKNOWN |
| traffic_510300_gap2 | True | NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES |

最初no-resident启动策略等待120秒未找到空档，未发射GPU worker，失败记录保留。之后采用已有pmon采样机制：连续两个全局利用率为0且没有外部active/unknown的样本后才启动；允许已确认空闲的常驻进程。全过程没有暂停外部任务、修改clock/power或获取其他实验锁。

采样无法证明绝对独占。短SMEM首批观察到tensor_freq活动，另一些批次遇到无表头的pmon空行。采用的短SMEM为gap3：原eligible=false和UNKNOWN不变，补充审查证明唯一缺表头查询开始于最终CAPTURE_COMPLETE结果记录之后至少1.678秒，晚于保守完成上界再加1秒padding；采集前至全部GPU工作完成的监测无外部活动。采用状态与原标签分列保存，见postcapture_review.json。其余被排除批次仍保留。只补测受影响的组，未修改原标签。SUMMARY.json记录具体批次、原始计数、单位和哈希。
