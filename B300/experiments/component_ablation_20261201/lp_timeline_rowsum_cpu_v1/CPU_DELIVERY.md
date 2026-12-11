# CPU交付记录

2026-12-02：所有本子任务操作为CPU，只读既有GPU导出物、静态DFA、机器码替换/反汇编、归档/传输；未调用GPU编译、launch或profile。

- 独立审计`audit_probe_rowsum.py`对10份实际S8193/H40两长shape的off/probe SASS全部PASS；probe按P1真/假路径、wait回边、跨KV谓词切换、下一persistent work清除，验证timer地址/数据不受sum值修改污染。off走原baseline的完整SHA绑定审计。
- `prepare_artifacts.py --write`完成12个独立artifact：3个S × 2个timer variant × keep/freeze。freeze每份恰64 FADD2 + FMUL + FADD变NOP；全部控制字段/其余字节/资源相同；keep逐字相同。原始v2源码与gate未改。
- 远端`run_rowsum_probe.py --check-only`PASS，`GPU_launches=0`；worker/wrapper本地py_compile、默认plan入口PASS，无torch/CUDA导入。
- manifest SHA256：`b8c62bc02d8fc40b535f41af1da725d2dea2ca10482194ea08de814a4e82642d`。
- worker SHA256：`7abdaecdefdb45936fd42863e6b1d836327fb7a5817de8092f8faef2c7768d94`。
- DFA SHA256：`8093d4a0bb980de478605ea4b69d0883fb0daab8ac62f09d155e9959edd92551`。
- 完整CPU归档：`lp_rowsum_probe_cpu_artifacts_20261202_v1.tar.gz`，2485728B，SHA256 `f4545f9d6c7eb583d06ad2be3b2e99e914e46d9121678c99ce2e37f4b081a0fd`；已下载本地并验证，解出`artifacts_v1/`和`independent_audit_v1/`。

GPU状态由主任务记录。此记录不表示新的四臂smoke或长shape采样已完成；其结果必须独立读取`smoke_v1/worker/result.json`及后续capture目录。freeze是故意错误的最终归一化，不作为FA精度优化版本。两个softmax角色同时freeze、计时点仅softmax0的因果限制详见README。
