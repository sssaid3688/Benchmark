# LP 流水探针 v1：实际代码与精度审计

2026-12-02。GPU smoke/采样由主代理运行；本文分析只用已经生成的对象、JSON和SASS，没有启动GPU。完整原始文件在 `smoke_v1/`、`binary_audit_smoke_v1/`；机器可读复核为 `ACTUAL_BINARY_AUDIT.json`。

## 实际精度

H40、D128、seed0 normal，off/on共用原量化输入。四shape均逐位相等，FP32参考检查全部通过：

| S | relative L2 | cosine | off/on |
|---:|---:|---:|---|
| 127 | 0.050986611 | 0.998699665 | bitwise equal |
| 129 | 0.050950588 | 0.998701334 | bitwise equal |
| 257 | 0.051571591 | 0.998669446 | bitwise equal |
| 8193 | 0.053977194 | 0.998542488 | bitwise equal |

前三shape N<48，probe全零；8193两个16步窗口出现完整真实数据，时间顺序与flag校验通过。相对参考误差是既有MXFP8量化算法的误差，不是插桩前后差异。

## off能否代表原baseline

S8193 off的全部设备 `.text` 字节与之前从真实NCU加载代码提取并经AOT roundtrip验证的baseline完全一致，SHA256：

`53669f419badbb2cda14d2b69a4c503b7a531083a3596abd4a33af624b5b44d2`。

整体cubin不同：baseline113480B，off113512B。逐节比较仅 `.nv.constant0.*`、`.nv.info.*`、`.nv.merc.nv.info.*` 三个非text节各增加16B，与新增buffer参数/metadata一致。不能说整个cubin相同，也不能把小shape127/129/257的特化直接与8193baseline比较。

## probe扰动与资源

| S8193设备函数 | off | probe |
|---|---:|---:|
| 静态SASS指令 | 4048 | 5496（+35.7708%） |
| REG | 128 | 128 |
| STACK | 0 | 16 |
| 静态SHARED | 1024 | 1024 |
| LDL / LDL.64 | 0 / 0 | 4 / 2 |
| STL / STL.64 | 0 / 0 | 3 / 2 |
| GLOBALTIMER静态读 | 0 | 104 |
| STG.E.64 | 0 | 112 |

LOCAL字段虽报0，SASS已经出现真实线程局部stack访存；不能仅凭REG128相同就说没有spill/资源扰动。动态SMEM、实际block/grid以NSYS launch记录补充，不能用此静态SHARED字段代替。

主代理H40 ABBA已观察约25%–28%时延增加。v1足以展示局部依赖/等待顺序，但不能直接估计未插桩baseline的各组件百分比、critical path长度或瓶颈贡献。图中必须标“instrumented local sample”。

只写CTA0不等于只有CTA0承担开销。probe静态 `BSSY.RECONVERGENT/BSYNC.RECONVERGENT`各1→47，`PLOP3.LUT`5→104，`UISETP.GT.U32.AND`11→105。选择条件保护真正的timer/STG，进入同角色循环的其余CTA仍需处理新增分支、重汇合和部分地址准备。新版本因此改为单softmax0、5点、每step只算一次选择索引；不能预先保证新版本没有扰动。

## 时间戳与握手证据边界

104个静态timer读均找到随后匹配的64位STG。103处为相同指令谓词；另1处是分支保护块内的无谓词timer/store（0x50a0/0x50d0，之前0x5090的@P0分支跳过该块）。没有把104个静态点当作104个实际事件，编译器为分支和窗口生成了多个静态副本。

代表性MMA等待边界：0x43d0/0x4450早/晚窗口timer写完后，在0x44e0执行`SYNCS.PHASECHK.TRANS64.TRYWAIT`，0x44f0失败时跳转慢等待路径；返回后0x4560/0x45e0记录等待结束。这个局部顺序与源码意图一致。真实数据的各role/step时间戳也通过顺序校验。但还没有逐一证明所有104处的完整CFG及慢路径支配关系；配对检查不能替代这一点。

原源码MMA/TMA/同步调用点计数均保留；实际SASS的UTCQMMA48、UTCCP24、LD.RED4以及主要TMEM/TMA数据指令静态数一致，支持目标数据路径未被删除。然而实际lowering并非逐指令不变：PHASECHK44→45、TRYWAIT88→90、WARPSYNC1→2，控制流重组有额外代码。因此不宣称所有硬件握手指令数量、布局或动态执行都与原版一致。

异步MMA前后的timer只对应提交程序跨度；full-wait对应显式依赖等待。绝不将提交条宽标成Tensor Core实际执行时长，也不将不同角色重叠等待相加。v1当前不用NCU。

KEEP环境未得到PTX文件，host.o也不被cuobjdump自动识别为fatbin。`audit_exports.py`解析其中唯一e_machine190 ELF的有界section extent，保存完整cubin，再用cuobjdump离线取资源及SASS；这条实际路径已成功。所有dump/PTX空文件/工具stderr均保留。
