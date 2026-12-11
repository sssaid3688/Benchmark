# 组合流水图运行与解读

状态：运行器/分析器 CPU 准备完成，最终实际 policy manifest 的 schema 对接核验通过；本子任务没有启动 GPU，运行结果仍 pending。本运行器实现的是确认独占时钟条件后的完整 clean 系列。用户后来允许利用调频任务空档，root 会另行安排短批；这个授权不能被写成整组独占已确认，本脚本没有隐式放宽自己的完整系列门槛。

`run_combo_timeline.py` 默认只打印计划，不调用 GPU、NCU 或编译器。实际输入为 `combo_timeline_policy_build/policy_manifest.json`：两个 parent（native_publication_control、softmax_oneadd）×两种 O 策略（skip、execute）×三种 view（off、early、late），共12个 variant。最终状态为 `STATIC_PASS_RUNTIME_PENDING`，每臂21个完整 device function 摘要、两个目标字节改动；4个 off 策略的完整设备码匹配门均为 true。运行器已读取实际最终 manifest 的本地内容副本，通过字段和静态不变量检查，并拒绝人为置 false 的 off 身份门。这个副本曾由 collector 重排 JSON，不能把其文件 SHA 冒称远端原始 manifest SHA；实际运行会直接对远端原始文件及所有 executable 重新计算 SHA。

运行前核对已完成九臂矩阵的 smoke/identity 与 base uniform-P oracle，读取完整函数文本及 SHA；每个 off 策略的函数字码必须匹配对应已验证矩阵。随后用 CPU cuobjdump 核验这次 12 个 executable 的全部 device function 摘要。**不会用 NCU 对 timer probe 做模块检查**，也不把静态字码核对称为运行时完整模块身份验证。

## 有限运行计划

- smoke：q129 的所有 12 臂（采样窗口均不活跃），q8193 的 off/early 8 臂，q18433 的 off/late 8 臂，合计 28 次。
- 每一组先跑同 parent/同策略的 off，再要求开启探针的 O/LSE 摘要逐位一致。q129/8193 的 off 还必须匹配旧矩阵的已验证摘要。
- native + execute 必须通过正常 FA golden。其他数学已改变的探针必须 candidate/reference 均有限，保留完整误差和 golden 状态；不能把它们称为正确 attention。
- oneadd 的独立 uniform-P oracle 由旧运行门建立，再由准确代码身份和相同输出摘要连接到本次 off。q18433 和 q170100 不声称额外做了独立 uniform-P CPU reference。
- early 8–23 在 q8193 活跃；late 128–143 在 q18433 活跃。所有采样角色与 slot 必须完整，softmax 不含原专用 exp slots 3/4。
- 每个有效 correction flag 必须与**实际强制策略**一致：skip=0、execute=1；conditional body 的 slots6/7 必须与 flag 对应。每次以最后一个 launch 的覆盖 flag 过滤旧记录。
- perf：q170100、H16；4 个组合 × 2 个窗口，每组独立 off/on/on/off，合计 32 个进程。每进程预热10次，正式10次，只取 NSYS 主核 GPU duration。每个窗口两臂各20样本；不跨窗口混用 baseline。

数据分为 smoke/perf 两阶段，独立 started/partial/complete/stopped 文件；新系列禁止覆盖旧证据，阶段不能盲重试。外部进程立即拒绝，利用率残留最多等待3秒；超时、foreign GPU 或遥测异常仅终止新建的自有进程组。每次检查时钟/功耗配置，配置变化隔离整组。配置查询不能证明所有 clock lock 的独占性，因此 root 的整组窗口确认仍必要。

## 命令

这些是之后的调度入口，本次没有执行 `--run`：

```bash
python3 run_combo_timeline.py --phase smoke
python3 analyze_combo_timeline.py

# 仅在整组调频结束，前置矩阵/oracle完成，最终policy manifest通过后：
python3 run_combo_timeline.py --phase smoke --run --exclusive-clock-window-confirmed \
  --clock-window-note '填写实际确认的独占条件'
python3 run_combo_timeline.py --phase perf --run --exclusive-clock-window-confirmed \
  --clock-window-note '填写实际确认的独占条件'

# 检查完整perf遥测后，使用有Matplotlib的CPU Python：
python3 analyze_combo_timeline.py --write --clock-telemetry-reviewed
```

默认输出 `combo_timeline_runs` / `combo_timeline_analysis`。分析器拒绝任何 stopped 系列、不完整阶段、错误数量、错误强制 flag、跨阶段不同 manifest/binary/gate。未加 `--clock-telemetry-reviewed` 可生成带待审核标签的图，但不能引用为正式探针扰动估计。

## 图与百分数

输出每组合/窗口独立流水图，共8幅 PNG/SVG；另有 early/late 各一幅4组合的 per-role coverage 图，以及完整 JSON、Markdown 数值表。蓝色 QK/PV 条始终称提交侧程序区间，**不是异步 MMA 执行时间**。oneadd 路径称 constant-P publication，不能标成 exp。

每个角色的百分数分母为首个采样 tile 的 slot0 到最后一个采样 tile 的 slot0，包含15个完整观察周期、排除末尾不完整周期。所有阶段按真实时间区间裁剪，不假设数值 slot 编号等于执行先后（例如 V wait 可以早于同编号 O acquire）。同一角色的已命名区间若重叠，分析器拒绝相加；未覆盖的间隙明确保留。

“Explicit wait hooks”只包括显式打点的等待段；其余观察到的程序跨度仍可包含混合等待、调度及重排后的算术，**不是纯计算时间**。跨角色本来就会重叠，各行不能相加为整核占比。时间戳0ns表示本次采样未分辨，不表示硬件零延迟。全卡 TC 活跃度使用独立 `run_combo_counters.py` 的普通硬件计数。

每幅图使用该组合/窗口自己的 off/on 整核扰动数值。探针改变调度和时延，所以阶段宽度不能当成 native 精确组件成本；少量窗口的 correction 比例不代表全序列自然执行率。

## 已做的 CPU 检查

两个脚本 AST 和默认计划通过。以既有真实 early trace 的格式构造明确标记的 CPU fixture：删除原 exp-only slots、切换为 skip flag 并移除 conditional timestamps；检查10个角色的覆盖总和各为100%。错误 execute flag 和人为同角色重叠区间均被拒绝。实际最终 policy manifest 的12臂schema与off身份门也已核对。没有把 fixture 或这些静态检查写成新 GPU 测量/性能结果；完整runtime gate、真实flag、输出与扰动仍须实际运行。

## 新增：利用调频实验空档的独立短批

用户随后允许在 tensor_freq 不运行的空档测试。`--opportunistic` 显式分派到 `run_combo_timeline_opportunistic.py`；不改变上述严格模式，不修改已审计 kernel，也不设置时钟。该模式复用 root 已完成的标准九臂 smoke/identity、base oracle 记录，仅增加插桩版本必需的自身验证。

每个命令只处理一个 parent × O policy × window，输出目录必须不存在。默认仍是 dry-run。`--phase smoke` 共4个进程：q129 的 off/probe（窗口不活跃），再 q8193（early）或 q18433（late）的 off/probe（窗口完整活跃）。native/execute 必须通过 FA golden；其他改数学的控制记录完整 golden 误差并要求有限输出；所有 probe 都必须与同策略 off 的 O/LSE 摘要相同，q129/q8193 还须匹配标准矩阵的对应摘要。oneadd 重叠 shape 同时匹配独立 uniform-P oracle。

每个启动前检查没有 GPU 进程，最多容许3秒无进程的利用率读数消退，不排队重试。运行中记录其他进程、SM/显存实际频率、application clocks 与功耗配置。若出现外部 GPU 任务，复用已修正 watchdog，只终止本命令新建的自有进程组。配置变化不使已完成的数学结果自动失效，但对应时延被排除。遥测覆盖不足也不提供有效性能比较。记录以整个自有进程为保守观察范围，包含准备、预热与导出；不冒充精确每个 kernel 的时钟轨迹，且明确 application clock 字段不能覆盖所有 locked-clock 配置。

`--phase perf --smoke-gate .../smoke.complete.json` 在该窗口自己的完整 smoke 后，只运行两次大 shape 的 off/probe AB，均预热10、正式10，只提取 NSYS 主核 GPU 时长。也可以 `--phase smoke-perf` 串联这两个阶段。它不等同 ABBA；所有 gap 记录始终 `eligible_for_clean_best=false`。没有观察到干扰且覆盖充分时，仅提供带限制的 gap AB 观测；有干扰/配置不一致/覆盖不足时不计算成对性能变化。此后如需要正式扰动估计，仍使用严格模式的独立 ABBA。

最短使用方式（由 root 统一安排 GPU）：

```bash
# 每次选择一个组合/窗口；四组合 = 两个 parent × skip/execute。
python3 run_combo_timeline.py --opportunistic --phase smoke \
  --parent native_publication_control --policy skip --window early \
  --out-dir combo_gap_native_skip_early_v1 --run

# late 改为 --window late，并使用新的输出目录。
# 另一个 parent 为 softmax_oneadd；O policy 为 execute。

# CPU 分析不必等齐8组。至少一个完整短批即可先出图：
python3 analyze_combo_timeline_opportunistic.py --write \
  --inputs combo_gap_native_skip_early_v1 \
  --out-dir combo_gap_analysis_v1

# 之后补这个窗口的大 shape，只需两次 NSYS 进程：
python3 run_combo_timeline.py --opportunistic --phase perf \
  --parent native_publication_control --policy skip --window early \
  --smoke-gate combo_gap_native_skip_early_v1/smoke.complete.json \
  --out-dir combo_gap_native_skip_early_perf_v1 --run
```

分析器可接收多个目录；优先选同组合/窗口的完整 perf，否则直接画 smoke 活跃窗口，并明确这是正确性运行，尚未建立主核性能/插桩扰动。一个窗口收齐4个组合就生成对应的4面板 role coverage 图。输入若只完成 smoke、后续 perf 被外部任务打断，仍可使用已独立落盘的 `smoke.complete.json`；不使用残缺 performance 冒充完整 pair。同组合/窗口不允许隐式选最快重跑。所有图沿用 submit≠MMA execution、oneadd≠exp、每角色百分比不可跨角色相加的限制。

`check_combo_timeline_opportunistic_cpu.py` 已在 CPU 上通过真实最终 manifest schema、时钟变化/外部进程/遥测覆盖筛除、错误强制 flag/摘要拒绝、原始日志复读、10角色 coverage 与绘图、外部任务出现时只终止自有 PGID、启动前忙碌不创建进程等检查。图形 fixture 明确标注模拟，临时文件已自动清理；这些测试没有启动 GPU。
