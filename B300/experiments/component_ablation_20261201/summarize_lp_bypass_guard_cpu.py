"""CPU-only verification and normalization of the frozen constant-P experiment.

No imports of GPU runtimes, no subprocess launch, and no alteration of gates.
Works on an extracted, SHA-verified archive. Raw TMEM differential predictions
are reported with agreement flags; a mismatch is retained, never fitted away.
"""
import argparse
import collections
from fractions import Fraction
import json
import math
from pathlib import Path
import sqlite3

from prepare_lp_sw32_overlay import sha
from prepare_lp_correction_patch import parse_sections, parse_ncu, canonical, encode, audit_guards
from prepare_ordinary_counter_run import read_raw_csv
from prepare_recompiled_corr_policy import opcode
from run_combo_counters import OPS, INST, READ, WRITE, integer

P = Path(__file__).resolve().parent
REMOTE = '/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/'
PARENTS = ('oneadd_keep_loads', 'oneadd_zero_bypass_score')
TC = 'sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
TMEM = 'sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
DRIVER_SHA = '608c0da215dadd1a3e29ef834ccddcc06788d25dace91b3543b73e511aa4638e'
MANIFEST_SHA = '3107739a27a035e22ad1691812ca86e27946c06b242c547049986c914c92b790'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def number(value):
    return float(str(value).replace(',', ''))


def normalize(values, units, sequence):
    c = 40 * ((sequence + 255) // 256)
    n = (sequence + 127) // 128
    w = c * n
    assert integer(values[OPS]) == 4 * w * 256 * 128 * 128
    assert integer(values[INST]) == 16 * w
    seconds = number(values['gpu__time_duration.sum']) * {
        'ns': 1e-9, 'nsecond': 1e-9, 'us': 1e-6, 'usecond': 1e-6, 'second': 1.,
    }[units['gpu__time_duration.sum']]
    cycles = number(values['sm__cycles_elapsed.avg'])
    assert seconds > 0 and cycles > 0
    elapsed = cycles * 148 / w
    return dict(logical_double_Q_tiles=c, KV_steps=n, logical_steps_W=w,
                expected_actual_FP8_ops=4*w*256*128*128, expected_tensor_instructions=16*w,
                cycles=cycles, duration_ms=seconds*1000,
                derived_average_MHz=cycles/seconds/1e6,
                average_elapsed_cycles_per_logical_step=elapsed,
                TC_active_percent=number(values[TC]), TMEM_active_percent=number(values[TMEM]),
                normalized_tensor_active_cycles=elapsed*number(values[TC])/100,
                normalized_TMEM_active_cycles=elapsed*number(values[TMEM])/100,
                raw_tmem_reads=integer(values[READ]), raw_tmem_writes=integer(values[WRITE]))


def differential(keep, bypass, sequence):
    """Bulk-score-only prediction; scalar statistics cancel, not converted."""
    c = 40 * ((sequence + 255) // 256)
    n = (sequence + 127) // 128
    logical_removed_bytes = c * (n-1) * 256 * 128 * 4
    predicted_raw_delta = logical_removed_bytes // 256
    observed_read_delta = keep['raw_tmem_reads'] - bypass['raw_tmem_reads']
    observed_write_delta = keep['raw_tmem_writes'] - bypass['raw_tmem_writes']
    ratio = Fraction(logical_removed_bytes, observed_read_delta) if observed_read_delta else None
    return dict(sequence=sequence, policy='skip', first_KV_score_reads_retained=True,
                logical_steady_score_read_bytes_removed=logical_removed_bytes,
                predicted_raw_read_delta_bulk_hypothesis=predicted_raw_delta,
                observed_raw_read_delta=observed_read_delta,
                raw_read_delta_matches_bulk_prediction=observed_read_delta == predicted_raw_delta,
                observed_raw_write_delta=observed_write_delta,
                raw_writes_equal=observed_write_delta == 0,
                logical_removed_bytes_over_observed_raw_delta=None if ratio is None else
                    dict(numerator=ratio.numerator, denominator=ratio.denominator, decimal=float(ratio)),
                limitation='The 256 ratio is a hypothesis for the removed bulk x32 score payload and an observed differential if it matches. It is not a scalar x1 conversion or a claim about physical bytes. Common scalar statistics are canceled, not assigned this factor.')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, default=P/'lp_fa4_comparison/lp_bypass_guard_evidence_v1')
    a = ap.parse_args()
    root = a.root.resolve()

    def local(path):
        assert path.startswith(REMOTE), path
        p = (root / path[len(REMOTE):]).resolve()
        assert p.is_relative_to(root) and p.is_file(), p
        return p

    archive = read(root/'archive_manifest.json')
    for f in archive['files']:
        p = root/f['path']
        assert p.stat().st_size == f['bytes'] and sha(p.read_bytes()) == f['sha256'], p
    verification = read(root/'archive_verification.json')
    assert verification['status'] == 'PASS_EXTRACTED_FILE_SHA'
    driver = root/'run_lp_bypass_guard_policy.py'
    assert sha(driver.read_bytes()) == DRIVER_SHA
    mp = root/'lp_bypass_guard_artifacts_v1/manifest.json'
    assert sha(mp.read_bytes()) == MANIFEST_SHA
    manifest = read(mp)
    assert manifest['status'] == 'CPU_BYPASS_GUARDS_EXACT_PATCH_PASS_RUNTIME_PENDING'
    assert manifest['broader_constant_P_diagnostic'] and not manifest['strict_ADD_pack_retained'] and not manifest['correct_FA_claim']
    source_path = local(manifest['source_smoke'])
    source = read(source_path)
    assert sha(source_path.read_bytes()) == manifest['source_smoke_sha256']
    assert source['status'] == 'PASS_BYPASS_SOURCE_DIAGNOSTIC_SAME_QUANTIZED_INPUTS'
    assert source['same_inputs'] and not source['strict_static_add_pack_shape_retained']
    variants = {(v['parent_arm'], v['policy']):v for v in manifest['variants']}
    bodies, static, gates, performance, counters = {}, {}, [], [], []

    def verify_ncu(directory, result, body):
        raw = local(result['ncu_report']).read_bytes()
        assert sha(raw) == result['report_sha256'] and raw.count(encode(body)) == 1
        actual, _ = parse_ncu((directory/'kernel_sass.txt').read_text())
        assert [canonical(x['asm']) for x in actual] == [canonical(x['asm']) for x in body]
        assert not any('GLOBALTIMER' in x['asm'] for x in body)
        values, units = read_raw_csv(directory/'capture.csv')
        assert all(values[k] == v and units[k] == result['units'][k] for k,v in result['metrics'].items())
        assert 1 <= integer(values['profiler__replayer_passes']) <= 5
        return values, units

    def verify_worker(directory, result, parent, variant):
        path = directory/'worker/run.json'
        assert sha(path.read_bytes()) == result['worker_json_sha256']
        worker = read(path)
        for k in ('provenance', 'finite', 'repeat_bitwise_equal', 'bitwise_equal_to_source_baseline', 'selected_cubin_sha256'):
            assert worker[k] == result[k]
        assert all(worker[k] for k in ('finite', 'repeat_bitwise_equal', 'bitwise_equal_to_source_baseline'))
        assert worker['correct_FA_claim'] is False and worker['broader_constant_P_diagnostic']
        assert worker['strict_ADD_pack_retained'] is False
        actual = (directory/'worker/source_current_shape.cubin').read_bytes()
        assert sha(actual) == parent['sha256'] == worker['current_shape_original_cubin_sha256']
        selected = (directory/'worker/selected_current_shape.o').read_bytes()
        original_host = (directory/'worker/source_current_shape.o').read_bytes()
        assert sha(selected) == worker['selected_current_shape_object_sha256']
        assert len(original_host) == len(selected) and original_host.count(actual) == 1
        selected_cubin = local(variant['cubin']).read_bytes()
        at = original_host.index(actual)
        assert selected == original_host[:at] + selected_cubin + original_host[at+len(actual):]
        assert worker['selected_cubin_sha256'] == variant['sha256']
        assert result['provenance']['driver_sha256'] == DRIVER_SHA
        assert result['provenance']['patch_manifest_sha256'] == MANIFEST_SHA
        if result['phase'] in ('perf', 'counters'):
            assert worker['warmup'] == 10 and worker['captured_forward_calls'] == 2
            assert worker['post_capture_finite'] and worker['post_capture_same_as_setup']

    for name in PARENTS:
        parent = manifest['parents'][name]
        raw = local(parent['cubin']).read_bytes()
        assert sha(raw) == parent['sha256']
        native = variants[name, 'native']
        functions = parse_sections(local(native['cubin']).with_suffix('.sass').read_text())
        body = functions[parent['loaded_function']]
        assert sha(encode(body)) == parent['function_sha256'] and audit_guards(body) == parent['audit']
        assert raw.count(encode(body)) == 1
        static[name] = dict(cubin_sha256=sha(raw), full_instructions=len(body),
                           function_sha256=sha(encode(body)), opcode_counts=dict(collections.Counter(opcode(x) for x in body)),
                           guard_pcs=[g['guard_pc'] for g in parent['audit']['guards']])
        for policy in ('skip', 'execute'):
            variant = variants[name, policy]
            payload = local(variant['cubin']).read_bytes()
            assert sha(payload) == variant['sha256'] and len(raw) == len(payload)
            assert [i for i,(x,y) in enumerate(zip(raw,payload)) if x != y] == variant['changed_bytes']
            assert len(variant['changed_bytes']) == 2 and variant['all_non_guard_bytes_identical'] and variant['resources_identical']
            body = parse_sections(local(variant['cubin']).with_suffix('.sass').read_text())[parent['loaded_function']]
            assert payload.count(encode(body)) == 1
            assert sha(encode(body)) == variant['full_function_sha256'][parent['loaded_function']]
            bodies[name,policy] = body
            sd = root/f'lp_bypass_guard_smoke_{name}_{policy}_v1'
            idd = root/f'lp_bypass_guard_identity_{name}_{policy}_v1'
            sm, identity = read(sd/'smoke.json'), read(idd/'identity.json')
            assert sm['status'] == 'PASS_BYPASS_GUARD_POLICY_SMOKE'
            assert identity['status'] == 'PASS_BYPASS_GUARD_EXACT_LOADED_IDENTITY'
            assert sm['provenance'] == identity['provenance'] and sm['output_digest'] == identity['output_digest']
            assert sm['source_baseline_digest'] == sm['output_digest']
            verify_worker(sd, sm, parent, variant)
            verify_worker(idd, identity, parent, variant)
            verify_ncu(idd, identity, body)
            gates.append(dict(parent_arm=name, policy=policy, source_baseline_bitwise=True, correct_FA_claim=False,
                              smoke_sha256=sha((sd/'smoke.json').read_bytes()), identity_sha256=sha((idd/'identity.json').read_bytes()),
                              output_digest=sm['output_digest'], identity_report_sha256=identity['report_sha256']))
            for q in (170100,510300):
                directory = root/f'lp_bypass_guard_perf_{name}_{policy}_{q}_v1'
                result = read(directory/'result.json')
                assert result['status'] == 'RECORDED_BYPASS_GUARD_SHORT_PERFORMANCE'
                assert result['provenance'] == sm['provenance'] and result['sequence'] == q
                verify_worker(directory,result,parent,variant)
                db = local(result['sqlite'])
                assert sha(db.read_bytes()) == result['sqlite_sha256']
                with sqlite3.connect(f'file:{db.as_posix()}?mode=ro', uri=True) as con:
                    names = dict(con.execute('SELECT id,value FROM StringIds'))
                    rows = con.execute('SELECT start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,registersPerThread,staticSharedMemory,dynamicSharedMemory FROM CUPTI_ACTIVITY_KIND_KERNEL ORDER BY start').fetchall()
                assert len(rows) == 2 and [list(x) for x in rows] == result['raw_kernel_records']
                assert all('FlashAttentionForwardSm100' in names[x[2]] and list(x[3:]) == [148,1,1,512,1,1,128,0,190464] for x in rows)
                times = [(x[1]-x[0])/1e6 for x in rows]
                assert times == result['samples_ms'] and min(times) == result['observed_best_ms']
                eligible = result['eligible_for_observed_gap_comparison']
                assert result['best_ms'] == (min(times) if eligible else None)
                performance.append(dict(parent_arm=name, policy=policy, sequence=q, samples_ms=times,
                                        observed_best_ms=min(times), eligible_for_observed_gap_comparison=eligible,
                                        observed_clock_labels=result['observation']['labels'],
                                        actual_launch_attributes=list(rows[0][3:]), source=str(directory.relative_to(root))))
        for q in (170100,510300):
            directory = root/f'lp_bypass_guard_counter_{name}_skip_{q}_v1'
            result = read(directory/'result.json')
            assert result['status'] == 'RECORDED_BYPASS_GUARD_EXACT_COUNTERS' and result['sequence'] == q
            verify_worker(directory,result,parent,variants[name,'skip'])
            values,units = verify_ncu(directory,result,bodies[name,'skip'])
            normalized = normalize(values,units,q)
            assert math.isclose(normalized['derived_average_MHz'],result['average_SM_cycles_over_duration_MHz'],rel_tol=1e-12)
            counters.append(dict(parent_arm=name, policy='skip', sequence=q, metrics=result['metrics'], units=result['units'],
                                 eligible_for_observed_gap_comparison=result['eligible_for_observed_gap_comparison'],
                                 observation=result['observation'], source=str(directory.relative_to(root)), **normalized))
    for name in PARENTS:
        pair = [x for x in gates if x['parent_arm'] == name]
        assert pair[0]['output_digest'] == pair[1]['output_digest']

    cpu_path = root/'lp_bypass_score_cpu_v1/actual_v1_audit.json'
    cpu = read(cpu_path)
    assert cpu['status'] == 'PASS_CPU_ACTUAL_WIDE_CONSTANT_P_AUDIT' and cpu['strict_score_load_only'] is False
    assert (cpu['steady_score_loads'],cpu['steady_scalar_ADD'],cpu['steady_FP8_pack']) == (0,0,1)
    for row in cpu['rows']:
        assert row['function_sha256'] == static[row['arm']]['function_sha256']
        assert row['full_instruction_count'] == static[row['arm']]['full_instructions']
    assert all(x['sequence_instruction_bytes_equal'] for x in cpu['static_producer_sequences'])
    comparisons = []
    for q in (170100,510300):
        for policy in ('skip','execute'):
            pair = {x['parent_arm']:x for x in performance if x['sequence'] == q and x['policy'] == policy}
            keep,bypass = pair[PARENTS[0]],pair[PARENTS[1]]
            eligible = all(x['eligible_for_observed_gap_comparison'] for x in pair.values())
            comparisons.append(dict(sequence=q,policy=policy,eligible=eligible,
                                    observed_duration_reduction_percent=100*(1-bypass['observed_best_ms']/keep['observed_best_ms']) if eligible else None))
        pair = {x['parent_arm']:x for x in counters if x['sequence'] == q}
        keep,bypass = pair[PARENTS[0]],pair[PARENTS[1]]
        assert all(keep['metrics'][key] == bypass['metrics'][key] for key in (OPS,INST))
        comparisons.append(dict(**differential(keep,bypass,q), dynamic_QK_PV_work_retention_proven=True,
                                NCU_cycles_reduction_percent=100*(1-bypass['cycles']/keep['cycles']),
                                NCU_diagnostic_duration_reduction_percent=100*(1-bypass['duration_ms']/keep['duration_ms']),
                                both_counter_captures_eligible=all(x['eligible_for_observed_gap_comparison'] for x in pair.values())))
    output = dict(status='CPU_BYPASS_CONSTANT_P_RESULTS_VERIFIED',GPU_launches=0,correct_FA_claim=False,strict_score_load_only=False,
                  static=static,gates=gates,performance=performance,counters=counters,comparisons=comparisons,
                  actual_binary_audit_sha256=sha(cpu_path.read_bytes()),archive_verification=verification,
                  interpretation='Constant-P is a wider math-changing diagnostic: steady score loads, 128 scalar adds and 63 of 64 pack instructions disappear. Activity can overlap; no exclusive service-cycle model or hard 84% ceiling follows. NCU captures and NSYS timings are independent batches.')
    (root/'SUMMARY.json').write_text(json.dumps(output,indent=2)+'\n',encoding='utf-8')
    lines = ['# LP-FA4：constant-P 残余流水诊断','',
             '两臂都不是正确 FA。keep 保留真实稳态 score 读取和逐元素 S+1；bypass 把稳态输入置零，编译后成为常量 P。首 KV 保持原路径。bypass 同时删除读取、128 条加法和 63/64 条 pack，不能解释为纯 TMEM load 消融。', '',
             '## 两个 H40 shape 的主核时长','',
             '每个独立进程预热 10 次、正式 2 次；仅取 NSYS 主 kernel 的设备时长。所测最小值仅描述该批次。', '',
             '| S | arm | O | 两次 ms | 所测最小 ms | 空档样本合格 |','|---:|---|---|---|---:|---|']
    for q in (170100,510300):
        for row in (x for x in performance if x['sequence'] == q):
            lines.append(f"| {q} | {row['parent_arm']} | {row['policy']} | {row['samples_ms'][0]:.6f}, {row['samples_ms'][1]:.6f} | {row['observed_best_ms']:.6f} | {row['eligible_for_observed_gap_comparison']} |")
    lines += ['','相同 O 策略下，keep → bypass 的所测最小时延减少：','']
    for row in comparisons:
        if 'observed_duration_reduction_percent' in row:
            value=row['observed_duration_reduction_percent']
            lines.append(f"- S={row['sequence']}，{row['policy']}：{value:.3f}%。" if value is not None else f"- S={row['sequence']}，{row['policy']}：监控不合格，不给最优性能比较。")
    lines += ['','## 固定 O skip 的普通计数器','',
              '| S | arm | NCU ms | 推导 MHz | elapsed cycles/W | TC active cycles/W | TMEM active cycles/W | TC% | TMEM% |',
              '|---:|---|---:|---:|---:|---:|---:|---:|---:|']
    for q in (170100,510300):
        for row in (x for x in counters if x['sequence'] == q):
            lines.append(f"| {q} | {row['parent_arm']} | {row['duration_ms']:.6f} | {row['derived_average_MHz']:.3f} | {row['average_elapsed_cycles_per_logical_step']:.3f} | {row['normalized_tensor_active_cycles']:.3f} | {row['normalized_TMEM_active_cycles']:.3f} | {row['TC_active_percent']:.2f} | {row['TMEM_active_percent']:.2f} |")
    lines += ['', 'C=40×ceil(S/256)，N=ceil(S/128)，W=C×N。elapsed 归一值为平均 SM cycles×148/W；TC/TMEM 数值再乘对应活动百分比。它们是可重叠的活动观察，不能相加为互斥占比，也不是独占端口服务下界。此前 1024/1222≈83.8% 不构成硬件上限。NCU 捕获与 NSYS 性能批次分开，不能跨批次拼接频率因果。', '',
              '两个 shape 的实际 FP8 ops=4W×256×128×128、tensor 指令数=16W，keep/bypass 精确相同。这给出了 QK/PV 动态工作量保留证据；原 CPU 静态审计中的 pending 字段保留历史原值。', '',
              '## TMEM 差分：只对被移除的 bulk score 作预测','',
              '| S | keep raw LDT | bypass raw LDT | 观测差分 | 预测 512C(N−1) | 完全匹配 | raw STT 差分 |',
              '|---:|---:|---:|---:|---:|---|---:|']
    for row in comparisons:
        if 'observed_raw_read_delta' not in row:continue
        q=row['sequence'];pair={x['parent_arm']:x for x in counters if x['sequence']==q}
        lines.append(f"| {q} | {pair[PARENTS[0]]['raw_tmem_reads']} | {pair[PARENTS[1]]['raw_tmem_reads']} | {row['observed_raw_read_delta']} | {row['predicted_raw_read_delta_bulk_hypothesis']} | {row['raw_read_delta_matches_bulk_prediction']} | {row['observed_raw_write_delta']} |")
    lines += ['', '逻辑删除量为 131072C(N−1) B：每逻辑双 Q tile 的 256×128 个 FP32 score，首 KV 未删除。表中 512C(N−1) 是将此前 bulk 差分的 256 比值用于这组 x32 score 的待检验预测；脚本保留不匹配值而不拟合。若精确匹配，只验证了这一 bulk 差分关系，不能把 raw metric 乘 256 一概称为物理字节，更不能套到 scalar x1 stats。共同 stats 在差分中抵消。', '',
              '## 身份、功能边界与可复查证据','',
              '四策略 smoke 与实际加载 identity 均重新验证。每个大 shape 重新编译的完整 cubin 与各自审计母本一致；替换只改两个 O guard 谓词字节。每个策略都有限、可重复，并与自己的源码 baseline 逐位相同；这只验证补丁和诊断的一致性，不是 FA golden 精度通过。', '',
              '实际稳态指令数为 235→63（包含回边），LDTMx32 4→0、scalar ADD 128→0、FP8 pack 64→1；4 个 P stores、两处 TRYWAIT、3 个 BAR.ARV、两处 fence 和 P arrive 保留。48 个静态 MMA 与 TMA/UTCCP/UTCBAR 生产者序列逐条机器码相同，动态 MMA 另由上述计数核验。两臂 REG128、STACK0；正式 launch 均为 grid148/block512/动态 SMEM190464/静态 SMEM0。', '',
              '观察到没有其他 GPU 进程且配置稳定，只说明采样的整个进程窗口；不等于逐 kernel 恒频或证明独占。所有样本、原始单位、实际加载 SASS/函数字节、worker 对象和门的 SHA 均保留。', '',
              f"本地归档 SHA256：`{verification['archive_sha256']}`；逐文件核验 {verification['verified_files']} 项，另 {verification['excluded_remotely_retained_files']} 个大输出或 NSYS 原报告留在远端并记录 SHA。"]
    (root/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(dict(status=output['status'],gates=len(gates),performance=len(performance),counters=len(counters),comparisons=comparisons),indent=2))


if __name__ == '__main__':
    main()
