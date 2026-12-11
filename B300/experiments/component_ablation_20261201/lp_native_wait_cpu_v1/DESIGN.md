# 完整LP-FA4的QK0完成等待后移

与constant-P诊断分开，使用此前正确LD.RED实验的完整hw32源代码作为控制版。控制版完整cubin必须仍为1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145。完整row_max、exp、row_sum、P量化、动态O correction、输入MXFP8量化及输出格式都保留。

仅在dense、external-MX、blockscaled、q_stage=2的稳态MMA路径，把QK0的S-full等待移到独立PV1提交之后、QK1准备之前。所有named通知、两个full wait、所有commit/phase、TMA consumer release和首尾/persistent路径保留。源代码除mma函数以外逐项相同，除目标full.wait/编译期条件外调用AST多重集相同。依赖与异步顺序依据沿用lp_mma_wait_cpu_v1/DESIGN.md；仍须重新检查本版SASS与输出，不能沿用诊断版的数值门。

用H40非对齐长度127/129/257/8065/8193、seed0/1/13，两臂各20次重复，验证有限、重复逐位一致、同量化输入原生control逐位一致。每个小shape再计算原BF16输入的分块FP32参考，记录cosine、SQNR、相对L2、max_abs、RMSE，并应用原LP-FA4质量门；它不是严格max-absolute-error容差。

两个大shape(1,40,170100,128)、(1,40,510300,128)均重新编译，要求完整cubin与对应q8193审计版本一致，并直接对照同输入控制AOT输出，不运行超大二次复杂度golden。预热10次、NSYS仅两次主kernel设备时长，普通NCU核对实际机器码、MMA工作量、TMEM读写与周期。只在已观察到的GPU空闲窗口启动，不改变clock/power，也不操作外部进程。

目标是回答：在诊断版中暴露的MMA提交气泡，在完整softmax下是否仍暴露。即使正确输出通过，是否有稳定性能收益仍由双shape实际计数与时延决定。
