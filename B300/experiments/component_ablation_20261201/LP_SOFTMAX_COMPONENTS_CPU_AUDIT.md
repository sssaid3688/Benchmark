# LP-FA4 score exp 与 P pack 精确消融

截至制备时为 CPU PASS、运行门待 root 调度。原仓库和旧 guard driver 均未改动。所有性能必须测 `(1,40,170100,128)` 和 `(1,40,510300,128)`，预热10，NSYS单主核计时；不能将消融版本当作正确 FA。

独立入口为 `run_lp_softmax_component.py`，manifest为 `lp_softmax_components_cpu_v1/manifest.json`。三种组件设置各配 native/skip/execute O策略，共9个文件。重点是固定skip和固定execute的成对比较，避免 O自然跳过率干扰。

|设置|稳态改动|明确保留|
|---|---|---|
|keep|与对应O策略parent完全相同|全部|
|exp68|128条score MUFU.EX2中68条改NOP，即53.125%|另60条score exp、acc_scale exp、首KV、FFMA缩放、max、row_sum、P转换、加载/存储/握手|
|packzero32|64条F2FP改为32条MOV零和32条NOP，使四次STTM.x8输出稳态P零|首KV、score exp、max、row_sum、acc_scale、P的32个寄存器字写入量和全部同步|

exp68仅选原地 `Rn→Rn` 且没有read/write scoreboard的68条。每条都验证本轮KV中最近写入来自原FFMA2，因此NOP后是已定义的缩放logit，不能误称全exp消融。余下60条含scoreboard或跨寄存器写；没有擅自清除其barrier字段。原0xa6d0的acc_scale指数也不改。

packzero32按四次STTM消费者逆向找每个R4..R11的最后F2FP写入，32个最终写入替成MOV零，其余32个中间打包写入NOP。转换跨store边界交错，不能粗暴按连续16条分组。dataflow证明变化只被P的STTM消费，row_sum和控制路径不读变化值。原F2FP附带的wait mask都保留，避免提前覆盖尚被MUFU读取的源寄存器。MOV到STTM仍保留至少4个issue-stall周期；这只说明原排程间距，不是测出的MOV延迟。

所有变体保持文件长度、各非目标指令的全部字节、目标的stall/yield/readbar/writebar/wait字段、其他函数、寄存器和SMEM资源。远端cuobjdump重新反汇编与预期逐指令一致；静态48条UTCQMMA和42条LDTM保留。CPU数据流覆盖3轮循环并核对固定点、两条out-of-line wait，以及persistent下一工作块的scratch重置。最终动态MMA/TMA/TMEM计数仍需运行核查。

exp68的行和将混合指数和缩放logit，可能出现近零分母，必须要求小shape重复确定且有限，并在两个大shape的计时前后再次检查有限。若不能通过，需另建保持初始正row_sum的配对控制，再在相同行和/O策略下比较，不能混用原keep。

运行顺序：每个component/policy先`--phase smoke`，再`--phase identity`，最后两shape的`--phase perf --sequence S`。默认各门目录为`lp_softmax_component_smoke_COMPONENT_POLICY_v1`和`lp_softmax_component_identity_COMPONENT_POLICY_v1`。所有命令默认不启动GPU，需root显式`--run`。驱动每个进程重新导出本shape的host.o，检查完整原cubin仅出现一次，再只替换已核验payload；NCU identity选中kernel的SASS及完整函数字节都须一致。

## 理论预算的含义

每个双Q-KV步骤为256行×128列，即32768个score exp。若采用FA4论文给出的B300每SM每周期32个标量exp吞吐假设，score exp理想需求为1024 SM周期，另外256个acc_scale exp约8周期。exp68去掉17408个score exp，对应544周期理论需求，剩余480周期；不代表整体省544周期。

root的普通计数器给出同一步TC活跃预算约1024周期，而总归一elapsed约1762/1728周期。因此exp和TC理想服务需求相当，可能互相重叠；二者不能相加，也不能仅看exp理论吞吐翻倍就期待FA翻倍。这个部分消融用于检验降低exp压力后瓶颈是否仍暴露。理论吞吐来自[FA4论文](https://arxiv.org/html/2603.05451v1)，并非本机exp微基准。
