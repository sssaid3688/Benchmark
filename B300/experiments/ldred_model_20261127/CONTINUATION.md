# Active goal checkpoint — 2026-11-28

The goal remains ACTIVE and the complete theoretical pipeline model is UNFINISHED. User most recently asked about PID 1814189; answered again this turn: it has exited, prior record identifies an unrelated UpGate→DownProj synchronization canary, never terminated by us. The GPU is currently busy with unrelated /workspace/dyy/op2/compiler_version_perf_20261128/*/op2_eq_best (parent 3890894 run_versions.py). Our sole controller is remote PID 4023156, run_tail_calibrations.py, started through exec session 29041. It waits for ten continuously idle seconds before the short calibrations, then role sensitivity. Do NOT restart while it remains alive.

## Task and boundaries

Prioritize valid B300 MXFP8 FA ld.red vs ordinary x32 load + register max ablation, then derive THEORETICAL cycles from work/throughput and actual dependency chains. Follow user's FAG model method; never invert full FA time/TFLOPS into theory and never tune parameters to make predicted performance close. Independent primitive calibration/NCU is authorized; audit compiler behavior and check outputs. User approved running when GPU is idle; never stop other users' GPU work. No subagents authorized.

Local C:/F/Project/BenchMark/B300/FA/ldred_model_20261127. Python = py -3 (python alias is broken). Remote ssh ubuntu@89.124.39.154. Worktree /workspace/oyhj/Bench/Benchmark_b300_ldred_model, branch b300-fa-ldred-model-20261127. Experiment dir B300/experiments/ldred_model_20261127. Binaries /tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/b300_fa_*. CUTLASS symlink type change is unrelated: NEVER stage cutlass. Initial base dd578affc. Last prior commits 0f35630d0,7a08d4d51; check git log for newer checkpoint. Per-command git identity may be needed: ss said user is sssaid3688, email 2783410803@qq.com. No need to push incomplete theory now.

## Completed primary deliverable

ABLATION_RESULTS.md is a finished Chinese ablation report. 36 accepted runs, 360 main-kernel samples, six shapes, 21 planned golden checks passed. 10 warmups then 10 measured invocations per run, A/B/C then C/B/A, use best of 20. GPU CUPTI start/end durations, no CPU loop/wait/launch overhead. SASS matches main A/B except load/max changes. NoMask and ResidualMask audits complete. Same-clock NCU supplement complete. Raw data performance.json/correctness.json, summaries and 239-file old text snapshot local. Relevant correctness thresholds are wide (max and mean each <0.1); report gives actual errors. Long S performance shapes are NOT claimed golden checked.

A=two LDRED32; B=two plain32+max; C=plain64+max.
H16/S8192 best A .367202ms/1497.1482TF, B .371970ms; H16/S16384 A1.371431ms/1603.4516TF B1.390663ms; H16/S170100 A136.045552ms/1742.265TF B137.710563ms; H16/S510300 A1219.929163ms/1748.6644TF B1227.090615ms; H40/S170100 A341.082352ms/1737.318TF B344.844759ms; H40/S510300 A3106.815908ms/1716.586TF B3123.675218ms. A/B gain .54266%..1.40233%. Full C results in report.

## Completed independent calibrations (all local)

INDEPENDENT_CALIBRATION_RESULTS.md is the latest Chinese evidence/limits report; read it first.

- primitive: EX2 dep~14, throughput32 lane results/SMcycle; FMAX3 dep4 and ALU64 lane ops/cycle; scalar FFMA4/128; packed FMA2/FADD2 dep4,64 packed lane ops/cycle. F2FP and max use ALU, not XU. FMA2 consumes heavy+lite halves. SASS64*ILP audited, runtime loops, live outputs.
- ready mbarrier composite72.28125cycles; subtraction of explicit SASS control yields inferred ready result latency61. SHFL26. Named barrier 24+2*warps + loop overhead. CVT feedback is composite, don't claim pure conversion latency.
- TMEM modes twoLDRED32 / twoPlain32+max / plain64+max / singleLDRED32 / singlePlain32+max. 1/4warps slopes103/160/168/82/120;8warps118/216/218/83/150. These INCLUDE address feedback, SHFL and loop. Explicit PTX module nounroll required; final audit confirms one body/backedge. Earlier direct nvcc selectively unrolled LDRED; those versions invalid.
- TMEM parameter inference FAILED held-out tests. tmem_parameter_inference.json: candidate load lat30/28/44 and inferred pair issue18/24 are NOT validated hardware parameters. dependency_model.py is experimental greedy scheduling, NOT rigorous full-system lower bound or prediction. Never promote ~854cycles from it to final theory.
- MMA mma_microbench_try3.fit.json: M256,N128,K128 SS batch cost=256*b+416, TS=256*b+385 using b4/16/64. batch1=672SS/641TS. 8/32/128 outer loop slopes R²1, all C checked. N256 gives512 service, N64SS issue overhead; use N128 for actual FA. Four target K32MMAs per timed body. Precompute source may be moved inside initial clock but outside repeated body; intercept/slope handles once-only work. Historical hang was nested elect; fixed no_elect commit. Tries0/1 foreign-invalid,try2 old-hung. Onlytry3 accepted.
- barrier_handoff_try0: producer clock before arrival to last consumer clock return, 1/4/8consumerwarps=88/94/102cycles for delays128/512/2048; delay8192=149/155/165. 738samples/config; min/median/P90same. Includes timestamp/branch overhead, not pure mbarrier. Producer bracket46 not blindly subtracted.
- NEW mma_read_feedback_try0: K32 MMA with runtime-zero XOR feedback in idesc vs independent live feedback. Both compiled arms also refresh other MMA operands so both have read barriers; NOT a pure descriptor ablation. Four kernels, one target MMA in each timed body, all outputs iterations*batch*32 checked. b4/16/64 service slope64cycles/K32 for bothSS/TS/botharms. Source+audit+fit+raw local.
- NEW utccp_microbench_try0: same 2CTA 4x32dp128bit as real scale copies. Both CTA SMEM pattern initialized, all copied four TMEM cols x256rows verified. b4/16/64: fixed desc28*b+352, dependentdesc29*b+348. Contains R2UR/address/feedback/control; not pure copy latency. batch1=380/377 includescompletion/commit. Target CP retained (2kernels). Can infer further only with audited controls, do not use1cycle difference as causal gain. Binary/source uses mma_probe names but CP-only target body.

## NCU diagnostics COMPLETE

ncu_model_q170100_raw.csv/details.csv and source.csv local. Remote report ncu_model_q170100.ncu-rep (~7MB). Base-clock~1081.77MHz, duration226.42224ms diagnostic-only. SOLcompute52.63,SMmemory48.90,XU33.10,FMA34.87,ALU29.50%,DRAM~.12%. CPI7.25: longscoreboard3.30,wait.76,notselected.71,dispatch.34,shortSB.31,maththrottle.29. Do NOT use this duration to derive theory.

Source CSV line1 kernelname,line2 columns Address,Source,stall_barrier,stall_long_sb,stall_short_sb,stall_wait. Addressbase0x7abb9b5b0d00; subtract to match SASS.
LongSB hotspots:7c90 correction statswait672817;9b90 softmaxQKwait296287;132c0 epilogue-once wait199321 (not steady Owait!);ad30 g0 Cproducer43216;7d50correctionOwait29535. MMA waits2f70Oempty10209,2fb0P2849,2880K2779,2e20V2401. Different roles warp counts: cannot rank bottleneck from rawcounts.
ShortSB:9c10 max consumingLDTM77867;ac00 Ppublish23743;a3b0 packedFADD16574;MMA idescrefresh3480=1096,3440=1068,3500=942. Confirms operandsread barriers exist, not evidence they are dominant. StaticLDL mostlyTMArole, not softmax spills. Never claim generic longSB equalsHBM bottleneck.

## New conditional controller theory

controller_bound.py computes704cycles using no FA timing inputs. Residual steadyMMA PC2820..3520, exclude2fd0..2ff0 firstPV-onlyPscale copies.206instructions,encodedissue470cycles. Four independent readycheck61 add59+57+59+59=234. Unknownqueue/memory/read-barrier costszero. Conditional on SASS stall interpretation, predicate-off issue behavior, and transferability of ready61, controllerperiod>=704. Fraction of sameclockdensepeak<=512/704=72.73%; max2032MHz ceiling3.583PF; nominal4.5PF normalizedceiling3.273PF. This is a LOOSE conditional bound, NOT fullpipelineperiod and does NOT prove near-ceiling. JSON saved.

Actual MMAloop QK4 at2be0/2c70/2d40/2de0; PV4 at33f0/3430/3470/34c0. QK SF UTCCP29a0/29b0,waitBSYNC29d0;V SF2f10/2f20,waitBSYNC2f40. PV reusesUR12/13;readbar1 waits at3410,3440,3480,3500. Existingexperimental scheduler with defaults gives714 controller (assumes scalarlat4, do not call rigorous). New704 ignores all those unvalidatedlatencies.

## Actual pipeline for full theory

perSMtileF=8388608FLOP,TCdense16384FLOP/SMcycle -> QK256+PV256=512. ScoreEX2=416resourcecycles. packedFMA~412,FP8convert128ALUcycles beforeotherALUwork. 148SM,1CTA/SM,2CTAcluster,74activeclusters;512threads,179632dynSMEM,softmaxreg184 via dynamicreg,reported128physicalattr.
MMA issues QK(k), then PV(k-1),then QK(k+1). Depth2 S/P; same slot acquire both gates futureQK and ensures precedingPready. O is ONE physical buffer anddepth1; PV(k)->correction(k+1)->PV(k+1) recurrence. Correction skipsOload/rescale/store whenmaxunchanged. G0/G1 softmax4warps each; each owns64columns,loadscore+namedbarrier ensuresP doesn'tclobberotherhalf. G0 publishes laggedw_k early, G1 uses cachedw_(k-1) and readsnextw afterPpublished; g1 inlinefirstread is prologueonly. Do not includefirst-tile inlinewait9d00..9d60 in steadyg1. Exact source comments matter morethanoldstalecomments.
ClusterQ pad256,Kpad128; wavesceil(H*ceilQ/256 /74). UsefulF4*H*S²*128. LongunmaskedbodyResidual;NoMaskaligned differs and needsseparatemodel. No final numericfullrecurrenceyet.

## Next steps

1. Build full latency/recurrence graph with actual S/P depth2, Odepth1, group handoffs and controller issue. Independent composite costs not blindly assigned as pureopcode latency. Keep models failing heldoutchecks markedfailed. Do not fitFA to desiredcloseceiling.
2. Can refine controller bound from independently audited UTCCP/read-release, but current probes retain softwarecontrol; interpretcarefully. TCservicealreadyvalidated, no needrepeatfullablation.
3. Complete Chinese theoryreport with theorycycles/ceiling/densefraction and uncertainty. User hopednearactual but evidence presentlydoesnotproveit. Reporthonestlyifloose.
4. Save results locally, sync/commit experimentfiles only, neverstagecutlass. Mark goalcomplete ONLY whenfullmodel task actuallyhandled, not when ending aturn.


## Latest follow-up — 2026-11-28 01:05 China time

- Commit-frequency calibration COMPLETE, valid try0, all outputs checked. Local mma_commit_frequency_try0.fit.json/log and audit. All SS/TS, one per batch / one per tile / three per tile retain 256cycles/K128tile service. SS constants416/429/433, TS385/402/405. Not the missing factor-of-two TC throughput explanation. Report updated.
- Added issue_resource_bound.py/json. Native paths G0=284, G1=273, fast correction=23, MMA=206; leader minimum2526warp instructions, device max4instructions/SMcycle =>631.5cycles. ONLY IF static warp%4 scheduler map, critical scheduler0 has786instructions =>786cycle conditional bound. Exact mapping NOT independently established. This is a resource bound, not full model or actual bottleneck proof. NCU maxIPC/scheduler1 verified in raw.csv. NCU average issued~0.50/scheduler/cycle is diagnostic-only.
- New kernel schedule and kernel headers copied into local source/ for role map references; comments may be stale. Source gives warps0..3G0,4..7G1,8..11correction,12MMA,13load,14epilogue,15empty.
- Role-probe binary built/audited: hash9da8ff15e11a9745e2beaa2e56600bfeb1028ce94f02288a0eba6956b9a9ba25. Residual4840 vs native4936instructions, NoMask4240 vs4352. TC/TMEM/score math counts match, integer/regallocation differ. All59removed native HFMA2 are constant materialization -RZ*RZ+immediate, not score math. Require native-vs-zero-delay baseline before extrapolating probe sensitivities. Original A/B/C binaries rehashed and livecuobjdump counts unchanged. CUDA13.0.88 verified.
- prepare_role_delay.py ALREADY APPLIED; NOT IDEMPOTENT, do not rerun. Source inserts macro-guarded role1 afterKready,role2 afterQKready,role3 afterOready. CMake newtarget only. Native target compilation unchanged withoutmacro. Host runtime config envFA_DELAY_ROLE/FA_DELAY_CYCLES. Samebinary delay0/64/128/256/512. run_role_delay.py fivegoldens then28NCU runs forward/reverse,10warmup10samples,H16S170100,baseclock,onepass. None run yet at checkpoint.
- mma_ready_handoff.cu compiled: SS/TS x1/2/4/8K32commands, consumers1/4/8,2CTA512threads,producerwarp12. 128rounds x5launch/drop2/dropfirst10 gives354samples/config;24configs. AllCexpected128*commands*32. SameSM timestamps only. SASS5clocks: delay2,start,submitted,consumer. FirstMMA has setup AFTERstart; report composite or explicitly audit prefix before inference. Four-command SS first2df0,TS2aa0. Runtime correctness not yet verified.
- tmem_store_probe.cu built with module-levelPTXnounroll + auditedcubin. N2/16/64,warps1/4/8,iterations64/256/1024. STTM->wait::st->source v0++ (compiler preserved). Allvalues checked. Fitcomposite includesloopoverwrite; notpurestorelatency. Runtime notyetverified.
- run_tail_calibrations.py solely controls queued stages: mma_ready_handoff first,store second,run_role_delay third; saves tail_calibration_status.json after each successful stage. On externalinterference or error stops forinspection. Check logs before retry; neverrunGPUprobesparallel. At last check allwaiting, statusfile notyetcreated.
- Old idle run_role_delay controller PID3919580 was stopped only after proving noownedGPU/nochild; do not restart old exec18816. New controller4023156 supersedes it.
- Native controller split from static encoded+ready61 model: firstQK->firstPV=467, PV->nextQK=237, sum704. Pgate-return->firstPV=111. Potential event graph uses QK u_k,PV v_k, with v_(k-1)>=u_k+467, u_(k+1)>=v_(k-1)+237 and P_k>=u_k+QKready+softmax_toP; v_k>=P_k+P_handoff+111. Thus two-step recurrence 2T>=QKready+softmax_toP+P_handoff+111+237, plus singleOloop and issue/resource constraints. Exact edge definitions need audit; do not promote draft to completed model.
- PTX official docs says commit tracks priorMMA/cp/shift,wait tracksld/st. CUTLASS fence_view_async_tmem_store is real tcgen05.wait::st.sync.aligned. Oldmodelzero readbar/STTM fence misses possiblelatency. Ready Mma/store probes queued to resolve.
- No final full pipeline period; no declaration of proximity to theoretical ceiling. Complete inference rigorously; do not forcefit fullFA times.
