# SF 二维地图的读取量校准

父实验 lp_1cta_tma_cpu_v1 的逻辑每组TMA载荷16896B，NCU读取量却为17408B。这里仅改变host端SF的tensor-map，保持完整GPU kernel源码不变：由16B×32行改为32B×16行；每个tile的SF host存储间隔从512B改为1024B，使kernel原来的纵向tile坐标乘32仍成立。实际每tile加载及SMEM布局仍为512B，mbarrier expect_tx、全部MMA和producer/consumer代码均保持。

这是输入地图/源存储布局对照，改变分配间隔，不伪称完整内存地址相同。新数组每tile后512B padding不参与TMA载荷；source_bytes报告分配量，逻辑载荷仍按16896B/组。编译后必须核对六个完整kernel机器字节与父实验完全相同，再做同样的变化输入smoke、矩阵及实际NCU读取量比较。暂不预设差异一定来自某个硬件sector规则。
