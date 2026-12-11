# stats-empty 跨阶段依赖：源码模型，不是实测时间轴

适用范围：本次B300 LP-FA4 broadcast B1 H40 D128、external MX、双Q、dense/noncausal、unroll KV。j表示KV执行次序，0为首块；不是倒序存储的n_block。只解释当前协议，不修改任何barrier。

## 稳态token的准确配对

correction是同一组4个warp依次处理stage0、stage1。源码 `flash_fwd_sm100.py:3601–3627` 的顺序为：

`corr0(j) → corr1(j) → corr0(j+1) → corr1(j+1)`。

每stage先等对应stats named barrier，再读scalar scale、完成TMEM load fence，决定是否做O rescale，然后分别发布P+O consumer release与**反向stage**的stats-empty release：

| 等待方 | 其当前工作 | 实际释放者（稳态） | 为什么不是“同stage body完成” |
|---|---|---|---|
| softmax0在j末尾acquire empty0 | P0(j)已发布，row_sum0(j)已更新 | corr1(j)最后的release(0) | 必须等correction推进到stage1(j) |
| softmax1在j末尾acquire empty1 | P1(j)已发布，row_sum1(j)已更新 | corr0(j+1)最后的release(1) | corr0(j)的release(1)已对应前一步j−1 |

这是结合源码循环顺序和每stage交替phase得到的配对。不能仅看到`1-stage`就把两个等待都标成“同一步另一stage”；stage1有一个处理步的错位。

```mermaid
flowchart LR
  q0[QK0 j 完成 S0] --> sm0[softmax0 j<br/>读S / max / 发布stats0]
  q1[QK1 j 完成 S1] --> sm1[softmax1 j<br/>读S / max / 发布stats1]
  sm0 --> c0[corr0 j<br/>等stats0 / 读scale0 / 可选O0修正]
  sm1 --> c1[corr1 j<br/>等stats1 / 读scale1 / 可选O1修正]
  c0 -->|同correction组按序| c1
  c1 -->|同correction组按序| c0next[corr0 j+1]
  sm0 --> p0[P0 j发布 / row_sum0 j]
  sm1 --> p1[P1 j发布 / row_sum1 j]
  p0 --> e0[softmax0 j末尾<br/>empty0 acquire]
  p1 --> e1[softmax1 j末尾<br/>empty1 acquire]
  c1 -->|release empty0| e0
  c0next -->|release empty1| e1
  e0 --> next0[softmax0 j+1<br/>另需S0 j+1 ready]
  e1 --> next1[softmax1 j+1<br/>另需S1 j+1 ready]
  p0 --> gate0[P0与O0均ready]
  c0 -->|O0 release| gate0
  gate0 --> pv0[PV0 j] --> q0next[QK0 j+1] --> pv1[PV1 j] --> q1next[QK1 j+1]
  p1 --> gate1[P1与O1均ready]
  c1 -->|O1 release| gate1
  gate1 --> pv1
  q0next --> next0
  q1next --> next1
```

图为事件依赖，边长/位置不表示时延；异步MMA节点仅表示提交及由既有同步观察的完成关系，不是实测Tensor Core执行条。

## 观测到的empty等待还包含什么

softmax0(j)在row_sum之后才开始等待，所以其局部跨度近似为：

`max(0, corr1(j)发布empty0时刻 − softmax0(j)row_sum完成时刻) + 检查/探针开销`。

corr1(j)必须先等corr0(j)处理结束，再等softmax1(j)的stats到达；而stats1(j)又依赖QK1(j)完成、score load、max及scale发布。该链还可能受到MMA的P+O acquire、K/V可用性和score-drain/scale复用约束影响。**可选O1 rescale只是链中的一段。**

因此自然O body总体工作量只有约3.769%/1.497%，仍可出现softmax0 early empty等待692/732ns；这些不同范围的数字并不矛盾。全grid counter比例无法说明本地early 8步是哪条依赖在等待。v2本身没测softmax1、correction flag或MMA完成，不能把early→late等待下降单因归于O body。

## TMEM读写hazard与各自的保护机制

`tmem_vec_offset=tmem_s_offset`（381）：scale不在独立缓冲区，而是复用S区域首列。128列单位下的主要地址：

| TMEM范围 | 写者→读者/下一写者 | 当前保护 |
|---|---|---|
| S0 0–127 / S1 128–255 | QK写S→softmax读S | S-full wait；load fence后score-drain named arrive |
| scale0列0 / scale1列128 | softmax写scale→对应correction读→下轮QK覆盖S | stats named barrier与load fence；correction的P+O release仍在读/可选O写之后，PV/QK顺序限制覆盖 |
| P0列32–63 / P1列160–191 | softmax写P→PV读→下轮QK覆盖S | TMEM store fence、P consumer release；MMA等待P+O双方；下一S完成后才再读/写该score/P区 |
| QK scale复用S对侧尾区（96–127 / 224–255） | MMA复制SF→QK读，复用另一组已读完S尾部 | 原MmaP0/P1 score-drain named barrier；不得由stats-empty替代 |
| O0列256–383 / O1列384–511 | correction读/乘/写→PV累加写 | O consumer release必须在O的TMEM store fence之后；MMA P+O acquire不得提前 |
| 最终SMEM sScale row_sum | softmax发布最终sum→correction归一化读取 | 额外final stats named barrier及对应stage empty release；与稳态scale TMEM通路不同 |

stats-empty是生产者推进许可，不等于单独某条数据read-completion事件。当前释放点同时保留了跨stage顺序与容量（每stage最多一份待消费stats）。任何解耦设计必须单独证明所有上述边和phase配对仍成立。

## 初始化、尾部和persistent工作切换不能套稳态公式

- 每个logical work初始，softmax先做一次empty acquire（3140），随后发布首S的stats；首步不需要O rescale。correction先等stats0(0)，专门release empty0（3595），再等stats1(0)。因此softmax0(0)不是由corr1(0)正常body释放。
- 最后一步softmax1(N−1)没有corr0(N)可等待；correction循环结束专门release empty1（3631）供应这个尾token。
- softmax随后将最终row_sum写SMEM并发final stats（3250–3260）；correction读取最终sum后按同stage release（3648–3659），支持下一persistent work或producer tail（3284–3285）。这不是稳态反向release。
- 最终O仍需O-full等待、归一化/epilogue与P+O release；不能因stats提前就复用O。

## 是否可提前release：当前结论是尚未证明，不能直接移动

最小待验证候选是：仅稳态反向empty release保留相同stage索引、次数、phase与全128个correction线程参与，将其与O的release分开，考察能否放到**对应scale load完成/fence之后、可选O body之前**。P+O release、O store fence、score-drain、首尾特殊token完全保持。其潜在收益只覆盖本次O body与其后的发布成本，不能消掉等待另一组stats到达的依赖。

这只是候选边界，未认定合法。即使O范围与另一stage S/P范围在地址上不相交，也还须逐路径证明：当前scale已消费、下一stats不会覆盖尚未读的数据、named-barrier不会有两次生产者arrival越过消费者、QK/SF尾区复用仍受正确barrier约束、128线程arrival计数一致，以及首尾/persistent切换phase不串线。当前没有修改或运行这种候选，不能只依据“一个warp的scale已经读完”释放全组token。

删除empty等待、把反向release改同stage、提前P+O release、或用单warp代替全组arrival，都超出这份候选的证明范围。

## 最有判别性的下一步：固定探针，单独冻结row_sum

匹配v2 keep/freeze，保持相同timer点、输入、O策略、控制字段和所有非目标机器码。比较每step：`R=t3−t2`（row_sum程序）、`W=t4−t3`（empty等待）、`T=t4−t2=R+W`。

66条目标位于两个softmax角色共用的steady代码，所以它会同时冻结softmax0和softmax1的sum，探针仍只观察softmax0。另一stage到达stats的时刻也可能改变，不能把任何W变化唯一归因于softmax0本身。这个限制随结果一起报告。

若R变短而W增加相近数量、T基本不变，支持该样本row_sum被统计槽许可等待覆盖；若T明显缩短且对应推进更早，则有暴露部分。两shape early/late均比较，不把8步结果外推为全核占比。冻结sum改变最终归一化，属于诊断，不能标FA精度通过。

现有普通baseline 66条NOP patcher绑定原函数SHA及PC，**不能直接套v2**。必须对v2实际函数重新做寄存器数据流、timer寄存器/指针隔离、控制字段和非目标字节审计；保留first-KV row_sum，只冻结steady累计。NOP仍保留slot/stall，所以即使成功也不等价于优化编译器完全删除row_sum的成本。需要独立keep roundtrip门、freeze有限性/身份门，以及自己的扰动对照。此设计当前仅CPU。
