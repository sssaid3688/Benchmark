# oneadd 实际二进制数据流审计

结论：实际导出的 oneadd 稳态循环保留了全部 score 数据依赖。每个 lane 的 128 个当前迭代 score，都恰好经过一次 `S + 1`、一次 FP8 转换，并进入最终 P 的 TMEM store。这里的 oneadd 是**每个 score 一次加法**，不是整个 softmax 仅执行一条指令。

这是 CPU 静态审计，不启动 GPU，不代表正确的 FA，也不代替实际加载身份、有限值、重复性及动态工作量检查。

## 绑定的实际产物

- 来源：`lp_oneadd_source_smoke_q8193_v1/q8193_oneadd_keep_loads/compiled.sass`。
- 原始 cubin SHA256：`bb8909ceaf8a8d629af6d08d825f2f93e3d84f637b97c8e901197fcd3494efad`。
- 完整函数机器字 SHA256：`1748e4dc6faa75680b2ac3c7f4d6f093f0b171bbc7c65bbecf9629c006769e2e`。
- 审计脚本 SHA256：`39bf728b8990129de12d5685eb0a6cbb62119cb4e45009025ae77825edcd976b`。
- 逐元素证据：同目录 `dataflow_audit.json`；其中 `lineage` 为每个 token 的 load / add / convert / store PC 与寄存器，`packed_words` 为 32 个输出 word 的完整覆盖。
- 本地与远端原始 SASS 均执行过该审计，结果一致。根目录均为 `component_ablation_20261201`，文件夹为 `lp_oneadd_binary_audit_cpu_v1`。

## 稳态循环与数据依赖

实际循环为 `0xa530..0xb3d0`。循环内部除两处等待及回边外，没有跳过数学指令的分支。128 条 FADD、64 条 F2FP 和全部 score/P TMEM load/store 均不带谓词。

| 阶段 | 实际数量 | 验证方式 |
|---|---:|---|
| score 读取 | 4 条 `LDTM.x32` | 为每个 load 位置赋予当前迭代的唯一 token |
| `S + 1` | 128 条标量 `FADD` | 每个输入必须直接来自当前迭代 score，不能来自上一次迭代或另一条加法 |
| FP8 转换 | 64 条 `F2FP...PACK_AB_MERGE_C` | 每个 A/B 输入都必须来自上述加法，恰好转换一次；C 仅合并已转换的两个元素 |
| P 写回 | 4 条 `STTM.x8` | 32 个寄存器 word，每个包含四个不同 token；128 个 token 全覆盖、无重复 |

寄存器会复用，审计按指令顺序跟踪定义，并不把“load 数量相同”当作数据依赖已保留的证据。例如第一条 load 使用 R76..R107，下一条 load 覆盖其中部分寄存器，但对应 score 已先转移到加法结果寄存器；未转换的 R100..R107 则没有被该 load 覆盖。

两处等待分别为 `0xa560→0xf030` 和 `0xb3a0→0xf090`。审计枚举每处等待进入/绕过的全部组合，并跨连续两轮循环检查全部 16 种组合；等待内部任意重复的回边也达到固定状态。所有后续加法都只能读取**当前迭代**的 score，因此不能用残留寄存器值冒充新 load。

## 同时发生的数学变化

- 首轮仍有 128 条 `MUFU.EX2`、64 条 FP8 pack、63 条 `FADD2`。首轮 sum 在 `0xa500` 写入 R109，稳态完全不读写 R109，最后由 `0xb410` 发布。
- 稳态 row_max 更新、scale/subtract、EX2、row_sum 更新均消失。该组合不等价于只移除 exp。
- `0xa7f0` 的 `HFMA2 R115, -RZ, RZ, 1.875, 0` 构造位模式 `0x3f800000`，即 FP32 1.0；`0xa8e0` 将其作为 acc_scale 发布。
- 数学已故意改变，结果不能解释为正确 FA 的吞吐量。

## 性能解释边界

这是源码重新编译后的组合消融，排程、寄存器分配、指令总量可能同时变化，不能称为只替换一条机器指令。比较时必须使用相同的固定 O 策略，并核对实际 MMA/TMEM 计数、GPU cycles、实际频率与启动资源。source guard 的 skip/execute 仅修改其他区域的两个分支谓词字节；每个运行时变体仍需自己的实际加载身份检查。

本审计 token 是每个 lane 的 load 位置，未重建其逻辑行列坐标；不会据此额外宣称 warp 对应多少个 softmax 行。
