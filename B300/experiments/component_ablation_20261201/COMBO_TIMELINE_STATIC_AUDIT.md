# 四组合流水计时：CPU 编译与静态审计

2026-12-01。状态为 **STATIC_PASS_RUNTIME_PENDING**。本次只编译、反汇编、修改分支谓词和核对文件，没有启动 GPU。这里没有新的时延、带宽或流水图实测结果。

## 交付与适用范围

远端实验根目录为 `/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201`。

- 六个 parent/view 的编译清单：`combo_timeline_build_resumed_v2/build_manifest.json`。
- 十二个可运行策略的最终清单：`combo_timeline_policy_build/policy_manifest.json`。
- 本地证据：`combo_timeline_final_cpu_evidence/`，含字节完全一致的两份清单、六个 parent/view 与十二个 policy 的 regular NoMask/ResidualMask SASS、资源表及实际编译源码边界核验 `source_boundary_audit.json`。
- 运行接口：`run_combo_timeline.py`、`analyze_combo_timeline.py`，具体有限运行计划见 `combo_timeline_runtime_design.md`。

组合为 native_publication_control / softmax_oneadd × O correction skip / execute。每组合提供 off、early（KV tiles 8–23）和 late（128–143）。off 不启用计时，early/late 只采样 batch0、head0、两个 CTA peer 和每角色一个 warp。

此次强制策略只修改 regular NoMask 和 ResidualMask 两个实际测试 specialization；其他 VariableLength/Causal specialization 保持原样，不在运行范围内。

编译清单 SHA256：`99364e469a637344896763e2e559df17b66386727a255fe068795ae26f2d0ce3`。

策略清单 SHA256：`dec9c8c747d7f07d438ef77de2a95c3cd285e1293426754152f7e5e03c147fc4`。

## 静态 TMA 数量不同的原因

最初 strict gate 发现 native 的 TMA load 静态指令数量为 26，timer-on 为 10，于是停止。没有删除这个门后直接放行；随后检查了源码循环、SASS 回边、计数器和坐标步长。

`N=ceil(sequence_length/128)`。加载线程先发出六个 prologue TMA（Q/SFQ 和第0个 KV 的 K/SFK/V/SFV），其余 `N−1` 个 KV tile 每个发出四个 TMA。

| 版本 | 编译出的循环 | 每个循环体的 TMA | 动态发射数 |
|---|---|---:|---:|
| timer-off / 原 parent | 主循环4次展开，另有余数循环 | 16 和 4 | `6+16*floor((N−1)/4)+4*((N−1)%4)` |
| timer-on | 单步循环 | 4 | `6+4*(N−1)` |

两者都是 `4*N+2`。这是 elected TMA issuer 的动态指令发射次数，不是字节数，也不是每线程的发射次数。`N=1` 时跳过后续循环。

以 native NoMask 的原字码为例：四次展开主循环 `0xc140–0xd6f0`，循环计数器加4、坐标增加 `0x200`；余数循环 `0xd860–0xdcb0`，计数器加1、坐标增加 `0x80`。early probe 的循环 `0xd090–0xd700` 每次四个 TMA，计数器从 `−N` 加1直至 `−1`，坐标增加 `0x80`。manifest 的 regular NoMask/ResidualMask 审计保存了各版本实际的 prologue、循环范围、TMA 指令和回边计数器证据。

**探针让 loader 的自动四次展开变成单步，确实引入额外排程扰动。** 动态加载工作量相同不能证明计时流水与 native 排程一致。没有将其命名为“无扰动 native”，也没有为了恢复展开改动其他 pipeline。每个组合、每个窗口都必须单独做 off/on 配对，实测扰动后再决定图的解释范围。

## 强制分支与真实执行标志

所有六个 parent/view 的 O correction body 都保留 64 条 FMUL2、8 条 LDTM.x16、8 条 STTM.x16、1 条 MUFU.EX2 和末尾 store fence。guard 的跳转目标是共同 release；wait 的慢路径返回 post-wait 计时位置，不绕过 guard。计时内部的条件跳转只跨过采样代码，不跨过 correction 数据路径。

每个 executable 只修改两个字节：上述两个 specialization 各自 guard 的谓词 nibble。skip 改为 PT，execute 改为 !PT；没有修改 branch target、指令控制位或其他字节。修改后重新 cuobjdump，全21个 device function 与预期逐字核对，资源表与嵌入 PTX 未变。四个 off 策略的全部 device words 还必须与已有九臂矩阵中同 parent/同 policy 的版本一致，结果全部通过。

| view（两个 parent、两个 regular specialization 均相同） | guard → release | volatile reset | body 内 volatile set |
|---|---|---|---|
| off | `0x7d60 → 0x82f0` | 无探针 | 无探针 |
| early | `0x8b50 → 0x92a0` | `0x8940` | `0x8bf0` |
| late | `0x8a40 → 0x9080` | `0x8970` | `0x8aa0` |

源码每个被采样 tile 先写 flag=1，进入实际 correction body 后才写 flag=2。SASS 使用 `STG.E.STRONG.SYS`，已核对 set 在第一条 O TMEM load 之前。

- early：reset/set 的选择指令和地址计算完全相同；输入 P2、R74、UP1、UR11、UR46 在中间保持不变。
- late：编译器把 reset 提前到 VOTE 前，复用 R2.64 地址；其采样谓词与 body 内 set 采用不同但等价的表达式。reset 的 `!P1 = P3 && (UR8==128) && UP2`；set 先经 `!P3` 跳转过滤，再以 `P0=(UR8==128)&&UP2` 写入。审计对三个布尔输入的全部8种组合验证等价，并核对地址和选择输入没有被中途改写。reset 不依赖自然 need_rescale。

主机输出把 flag 1/2 转成 `TL2,RESCALE,...,0/1`；没有写入的0不输出。只有 flag=2 才输出 conditional slots6/7，因此之前预热留下的 body 时间戳不能伪装成本次实际执行。运行器仍须严格检查 skip=0、execute=1；静态审计不替代这个运行门。

`source_boundary_audit.json` 从六条实际编译命令指向的源目录读取文件，逐一验证上述 volatile reset/set、初始化清零、主机数值转换及 slots6/7 过滤条件，并记录 mainloop、loader、host 和 probe header 的 SHA256。六臂全部通过。

## 已保留的失败证据

原 `combo_timeline_build/` 保留最初 static TMA equality gate 失败的清单和文件。第一次恢复目录 `combo_timeline_build_resumed/` 保留在未使用 specialization 上解析器拒绝的记录；最终恢复目录为独立的 `_resumed_v2`。策略目录中 `failed_late_flag_gate_manifest.json` 保留 early 模式检查拒绝 late 编译布局时的四臂 partial 清单；已生成二进制未被覆盖，继续时先校验其字节一致。

## 尚待 GPU 验证

等待 root 确认可用测试窗口后，先做有限 smoke：q129 全12臂；q8193 off/early；q18433 off/late。要求探针与同 parent/同策略 off 的 O/LSE 摘要一致、全部值有限、flag 与强制策略一致、slot 完整。native+execute 需通过正常 FA golden；oneadd 和强制 skip 是数学消融，不能把它们写成正确 attention。

性能计划为 q170100、H16，四组合分别在 early/late 做独立 off/on/on/off；预热10次，正式10次，只取主 kernel GPU duration。结果出来前不填入性能数值，也不以静态指令数推断 ld.red 或 softmax 的收益。QK/PV 的标记覆盖的是控制线程提交侧程序区间，不代表异步 MMA 的真实执行区间。
