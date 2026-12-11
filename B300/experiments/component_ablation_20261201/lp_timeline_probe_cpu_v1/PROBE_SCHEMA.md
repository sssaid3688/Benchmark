# LP globaltimer probe 数据契约 v1

状态：CPU 解码器，尚无 GPU 采集结果。事件槽位已经与独立探针源码生成者对齐；本文件不虚构流水图。

## 布局与选择范围

缓冲区为连续 `int64[6,2,16,16]`，共 3072 个字（24576 字节），JSON 中按 C 顺序展开为 `probe`。索引公式：

`(((role_index * 2 + window_index) * 16 + step_in_window) * 16 + slot)`。

角色顺序固定为 `mma0, mma1, softmax0, softmax1, corr0, corr1`，数字 0/1 指双 Q stage。每个角色只有指定的一条 lane 写自己的槽位，不能用该 lane 的记录代表其余所有 warp 的时间或 correction 比例。目标为 CTA 0、logical work tile `(m_block=0, head=0, batch=0)`；persistent CTA 后续的 work tile 不得覆盖此数据。

`shape` 是 `[1,40,S,128]`；`N=ceil(S/128)`。两个窗口是半开区间 `[[8,24],[N-24,N-8]]`，每窗恰好 16 个处理步。启用采样时不允许越界或重叠；例如 S=8193 时 N=65，两个窗口都必须完整出现。

当 N<48 时，probe 模式可以显式写 `capture_expected:false`，要求全零并记录为“小 shape 未采样通过”，不能称为 off。此时仍保留上述窗口公式，允许负的窗口起点作为不活动描述；不能解释为实际取样。N>=48 不允许用此字段关闭窗口校验。

步数按倒序 KV 遍历的处理次序记录，`step_ordinal=start+step_in_window`。CSV 提供 `nominal_n_block=N-1-step_ordinal`，仅作该步的名义索引；若同一 MMA 程序步内提交了当前 PV 与下一 QK，后者对应关系必须由事件定义额外解释，不能把所有 slot 都当成这个 n_block 的实际 MMA 执行。

## 输入 JSON

必填项为 `shape`、`probe`、`events`、`windows`。可选项 `mode` 为 `probe` 或 `off`，默认 `probe`；`capture_expected` 是布尔值，默认 true；可选 `selection` 必须为 `{"cta":0,"m_block":0,"head":0,"batch":0}`。

`events` 必须恰好含六个角色，每个值为 16 项列表：

- 非空字符串：该槽位的必需时间戳事件标签。probe 模式要求为正整数。
- `null`：未使用的槽位，要求缓冲区对应值为 0。
- `corr0` 和 `corr1` 的 slot 15：必须有非空标签，固定解释为实际执行 correction 的布尔标志，值为 0 或 1，**不解释为时间戳**。标准标签为 `body_executed`。

每个角色至少定义一个时间戳事件。所有 JSON 数值必须为整数；布尔字面量、浮点或超出 signed int64 的值均不接受。全量原始 ns 值保持整数，不转成 float，也不根据名义 SM 时钟转成 cycles。

缺少 selection 元数据会给出提示：仅靠缓冲区内容无法证明实际采样 CTA/work tile。提供元数据也只是捕获方声明，仍需要源码/SASS 审计支持。

## 校验及输出

运行：

```text
python decode_probe.py capture.json --output decode_new
python decode_probe.py capture_off.json --mode off --output decode_off_new
```

输出目录必须不存在，避免覆盖旧证据。输出 `timestamps.csv` 包括所有 3072 个槽位，包含 `timestamp`、`correction_flag`、`unused` 三种 kind；`raw_value` 永远保留原值，flag 行的 `timestamp_ns` 为空。`validation.json` 保存输入/解码器 SHA、结构错误、时间戳存在性与每角色每窗口每步的顺序校验。

启用采样的 probe 模式下，所有具名时间戳都必须出现，按 slot 顺序非递减（同一 ns 可重复）。不做跨角色互斥时间相加，不把 submission 到达/返回区间称作 Tensor Core 执行时间。全零活动 probe 是失败，不能自动当作 off；显式 off 或合法的小 shape `capture_expected:false` 才接受全零。两者均要求所有字包括 flag 都为 0。

返回码 0 表示上述数据契约通过，2 表示失败。校验通过不意味着 FA 精度通过、不意味着已加载代码身份通过，也不证明采集期间无 GPU 干扰。GPU 精度、实际路径 flag、off/probe 扰动和 NCU/NSYS 证据由独立运行器负责。

## 已对齐的事件槽位

以下顺序就是 slot 顺序；其余槽位为 null。解码器内 `EVENTS` 提供相同标准标签，并检查 active/null 槽位模式。

- mma0 的 0–13：`Vwait_before`, `Vwait_after`, `P_O_wait_before`, `P_O_wait_after`, `PV_scale_done_submit_before`, `PV_submit_after`, `Kwait_before`, `Kwait_after`, `Sreuse_wait_before`, `Sreuse_wait_after`, `QK_scale_done_submit_before`, `QK_submit_after`, `QK_fullwait_before`, `QK_fullwait_after`。14–15 为 null。
- mma1 相同，但共享 V/K 等待只在 stage0 记录，因此 0、1、6、7 也为 null。
- softmax0/1 的 0–7：`S_wait_before`, `S_wait_after`, `S_load_drain_done`, `max_stats_published`, `exp_pack_done`, `P_published`, `rowsum_done_emptywait_before`, `emptywait_after`。8–15 为 null。
- corr0/1 的 0–5：`stats_wait_before`, `stats_wait_after`, `scale_ballot_done`, `conditional_body_before`, `conditional_body_after`, `release_after`。6–14 为 null；15 为 `body_executed`。

MMA 行 j=i 的 PV 是 j、QK 是 j+1；两个窗口避开首尾特例。correction 的 slot3/4 测条件 body 的包络，skip 时也写时间，实际进入 body 才把 slot15 置1。时间包络不能代替 flag。

若代码中的 slot 顺序并非程序次序，应先修订布局/标签，不能靠排序时间戳把逆序错误隐藏。运行器应在每次被保存的 launch 前清零缓冲区，并明确只导出最后一次目标 launch；多个 launch 的写入不应混在一起。
