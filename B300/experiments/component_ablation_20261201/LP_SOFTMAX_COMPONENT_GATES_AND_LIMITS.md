# LP score exp / P pack 的实际加载与解释边界

root已完成H40、S8193的6个smoke和6个NCU loaded-identity；本代理只CPU归档。全部输出有限、重复逐位一致，实际selected SASS与完整函数字节均符合预期。keep与对应旧O-policy输出逐位相同。exp68和packzero32是改变FA数学的诊断，不是精度通过的优化实现。

|诊断组件|固定O|相对同策略keep的relative L2|max abs|
|---|---|---:|---:|
|exp68|skip|0.8226793|10.30859375|
|exp68|execute|0.7627696|0.98779297|
|packzero32|skip|0.9939530|0.84832764|
|packzero32|execute|0.9999751|0.13968897|

诊断门的PASS指有限、确定及加载正确，不表示FA结果正确。特别是exp68出现较大的误差，不能用于生产；其大shape也由运行入口继续检查输出有限。

## exp68 为什么不是“去掉全部exp”

|原SASS集合|指令数|保留的stall字段分布|stall字段和/warp|
|---|---:|---|---:|
|改成NOP的score exp|68|67条×1，1条×4|71|
|仍在的score exp|60|24条×1，34条×4，2条×2|164|
|原全部score exp|128|91条×1，35条×4，2条×2|235|
|完整稳态softmax loop|380|各种算术、搬运和同步混合|714|

唯一改成NOP且stall为4的原exp在PC`0xad40`。68个指令位置每warp保留，8个softmax warp合计544个位置；这是二进制位置数，不是实际测到的scheduler issue数。NOP没有缩短程序，没有去掉原stall、consumer wait或其余scoreboard生产者。余下60条score exp多数承担显式scoreboard，acc_scale的另一条exp也保留。

因此几百分点的性能差异只能说明：在原排程和固定O策略下，移走这68条exp的功能工作带来多少变化。不能据此断言全部exp隐藏，或把吞吐理论的544周期需求下降等同整核时延下降。要回答更大的上限，需要另行编译整段softmax简化版本，并审计其MMA/搬运未被DCE。

packzero32还改变Tensor Core输入的切换活动和功耗，可能改变实际频率。配套普通counter必须确认MMA数量、TMEM载荷、实际平均频率和归一TC活跃周期，再解释毫秒变化。

原始门证据归档 `lp_softmax_component_gates_v1.tar.gz`：132文件，解压10162263字节，压缩1959356字节；SHA256 `8b94cb9b6961b75771afcb12c0c3c6f57d50f5d542e4f4c9ed3b982cf74df412`。本地`lp_softmax_component_gates_local_v1/verification.json`确认每个member大小和SHA通过。性能12组与普通counter将独立归档，门证据不覆盖或改写。
