# 下一项：严格保留算术的 score 读取隔离

状态：已完成保留128 ADD/64 pack的score读取路径对照，两个shape、固定O skip/execute的性能、普通counter和实际函数审核均完成，见lp_score_register_common_v1/RESULTS.md与INTERPRETATION.md。绕过块还包含4条地址指令和54条路由指令，不能称为纯四条load删除；旧176寄存器驻留版因local spill拒绝用于性能比较，现场保留在lp_score_register_cpu_v1。以下为原始设计和风险记录。

现有constant-P把128条ADD与64条pack也收缩了，不能当纯score load消融。新对照必须保留这两项以及P store、全部MMA、S/C/order和O协议；分别固定O skip/execute。

已有oneadd二进制完整函数SHA为1748e4dc6faa75680b2ac3c7f4d6f093f0b171bbc7c65bbecf9629c006769e2e，稳态0xa530..0xb3d0中有四个LDTM.x32：

| PC | 目的寄存器 | wrbar | waitmask |
|---|---|---:|---:|
| 0xa5f0 | R76..R107 | 1 | 0 |
| 0xa790 | R68..R99 | 7 | 0 |
| 0xa7a0 | R36..R67 | 7 | 0 |
| 0xa7b0 | R4..R35 | 1 | 0 |

0xa600的首条ADD等待bit1；0xa7d0的BAR.ARV也等待bit1。不能给NOP保留伪异步producer的wrbar=1。候选若做二进制修改，目标槽应设置正常NOP、wrbar=7，保留其stall/yield/wait及其他所有指令字节；后续对已经没有pending producer的等待是否正常必须小shape实测，不能仅凭静态分析断言安全。

更重要的是load删去后寄存器的值。必须建立跨迭代与慢等待分支的实际定义/使用关系，排除未定义值进入地址、循环、同步或O分支。优先考虑有确定初始化的寄存器驻留对照；若采用旧寄存器值，只能在证明状态和消费者范围后做数学诊断，并单独报告有限性、重复性，不能继承正常FA精度结论。不能默默新增清零或128条MOV又宣称只删load。

运行顺序：CPU完整机器码/数据流门 → 小shape有界重复 → 实际加载函数和动态工作量 → 两个大shape的固定O配对性能。任何非法访问、挂起或未能解释的控制污染都保留现场并停止该候选；不靠增删其他等待掩盖失败。测量依旧预热10、正式2，主kernel设备时间，不控制其他进程或GPU时钟。

这项若成功测到的仍是load发射、TMEM读取及completion依赖的联合删除效果，不是普适的单条TMEM load延迟。QK1跨迭代等待后移是另外一个尚未运行的候选，不能混入本对照。
