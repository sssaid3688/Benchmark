# 首次smoke阻断：没有启动worker或GPU

`smoke_v1`只有顶层status与monitor文件，`runs=[]`、`run.log`为空、`process_events=[]`，没有arm输出目录、AOT或内核结果。错误是`No observed GPU gap before finite deadline; nothing launched`。

入口使用旧`run_own_h40_opportunistic.monitored`，启动条件为`not state['apps'] and util<=5`。PID561704 `VLLM::EngineCore`在全部434条gap记录中存在，因此即使GPU利用率为0也无法通过；它没有使用可允许空闲常驻context的新pmon门。

60.001362秒记录中423条GPUutil=0，另外11条含3/18/23/29/37/63/68%，所以不能说VLLM整个窗口完全没有活动。此日志未采每PID利用率，不能将每个全局非零样本精确归因给该PID，也不把context占用本身等同GPU正在计算。

原文件和失败证据保留，未修改冻结runner。主任务观察到该PID退出后另开`smoke_v2`并完成诊断；没有覆盖本次失败目录。完整失败记录本地存于`smoke_v1_gap_failure_cpu_archive/`。
