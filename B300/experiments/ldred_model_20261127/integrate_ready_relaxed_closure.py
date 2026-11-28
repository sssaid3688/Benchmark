"""Integrate the verified CPU closure without changing observations or constants."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
raw = json.loads((p/'ready_relaxed_closure_raw_manifest.json').read_text())
assert raw['all_entries_verified']
assert sha((p/raw['archive']).read_bytes()) == raw['sha256']
extension = json.loads((p/'pipeline_ready_relaxed_extension_summary.json').read_text())
audit = json.loads((p/'pipeline_ready_relaxed_fixed_point_audit.json').read_text())
assert extension['selected_operator_fixed_point'] and audit['selected_operator_fixed_point']
assert audit['maximum_excess_cycles'] == 0
assert extension['selected_graph_exact'] == audit['conditional_recurrence_exact'] == '2197/3'
assert len(extension['records']) == 2
assert [r['new_cuts'] for r in extension['records']] == [98,0]
previous = json.loads((p/'ceiling_comparison.json').read_text())
observations = ['ablation_summary.json','performance.json','fixed_clock_summary.json']
observation_hashes = {n:sha((p/n).read_bytes()) for n in observations}

def replace_exact(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old,new)

target = p/'ceiling_comparison_ready_relaxed.py'
assert sha(target.read_bytes()) == raw['files'][target.name]
code = target.read_text(encoding='utf-8')
code = replace_exact(code, "grid=json.loads((p/'mma_grid_scale_summary.json').read_text())", """extension=json.loads((p/'pipeline_ready_relaxed_extension_summary.json').read_text())
closure_audit=json.loads((p/'pipeline_ready_relaxed_fixed_point_audit.json').read_text())
assert extension['selected_operator_fixed_point'] and closure_audit['selected_operator_fixed_point']
assert not extension['full_FA_timing_used'] and not closure_audit['full_FA_timing_used']
assert not extension['new_hardware_parameter'] and not closure_audit['new_hardware_parameter']
assert closure_audit['parameters']==fresh['parameters']
assert closure_audit['maximum_excess_cycles']==0
assert closure_audit['conditional_recurrence_exact']==extension['selected_graph_exact']
assert sha((p/extension['parent_summary']['name']).read_bytes())==extension['parent_summary']['sha256']
for r in extension['records']:
    b=(p/r['file']).read_bytes();assert sha(b)==r['sha256']
    proof=json.loads(b)
    assert proof['parameters']==fresh['parameters'] and not proof['previous_resource_cuts_reused']
    assert proof['all_new_threshold_work_witnesses_verified']
assert closure_audit['source']==dict(name=extension['records'][-1]['file'],sha256=extension['records'][-1]['sha256'])
grid=json.loads((p/'mma_grid_scale_summary.json').read_text())""")
code = replace_exact(code, "period=max(fresh['selected_graph_cycles'],", "period=max(extension['selected_graph_cycles'],")
code = replace_exact(code, "fresh_resource_window_graph_exact=fresh['selected_graph_exact'],", "fresh_resource_window_graph_exact=extension['selected_graph_exact'],")
code = replace_exact(code, "fresh_resource_window_graph_cycles=fresh['selected_graph_cycles'],", "fresh_resource_window_graph_cycles=extension['selected_graph_cycles'],")
code = replace_exact(code, "fresh_resource_window_rounds=len(fresh['rounds']),", "fresh_resource_window_rounds=len(fresh['rounds'])+len(extension['records']),")
code = replace_exact(code, "fresh_resource_window_fixed_point=fresh['selected_operator_fixed_point'],", """fresh_resource_window_fixed_point=extension['selected_operator_fixed_point'],
    fresh_resource_window_independent_audit=dict(windows=closure_audit['windows_verified'],
        resource_windows=closure_audit['resource_windows_verified'],
        maximum_excess_cycles=closure_audit['maximum_excess_cycles'],
        full_hardware_bottleneck_proven=False),""")
code = replace_exact(code, "'ready_wait_unroll_summary.json','native_register_dependency_ready_relaxed.json','issue_resource_bound.json']})", """'ready_wait_unroll_summary.json','native_register_dependency_ready_relaxed.json','issue_resource_bound.json',
                       'pipeline_ready_relaxed_extension_summary.json','pipeline_ready_relaxed_fixed_point_audit.json']})""")
target.write_text(code,encoding='utf-8',newline='\n')
subprocess.run([sys.executable,str(p/'ceiling_comparison.py')],check=True,capture_output=True,text=True)
current = json.loads((p/'ceiling_comparison.json').read_text())
assert current['main_performance_comparison'] == previous['main_performance_comparison']
assert current['base_clock_diagnostic'] == previous['base_clock_diagnostic']
for key in ['conditional_combined_bound_cycles','nominal_4_5_pflops_normalized_ceiling',
            'ceiling_at_2032_mhz_pflops','same_clock_dense_peak_fraction_at_most']:
    assert current['model'][key] == previous['model'][key]
assert current['model']['fresh_resource_window_fixed_point']
assert current['model']['fresh_resource_window_rounds'] == 4

target = p/'write_ready_corrected_report.py'
assert sha(target.read_bytes()) == raw['files'][target.name]
code = target.read_text(encoding='utf-8')
code = replace_exact(code, '| 两轮重新推导的依赖＋资源窗口图 |2197/3 = 732.333|39612条新约束的工作量和循环证书已核验；未声明闭包固定点|',
    '| 四轮重新推导的依赖＋资源窗口图 |2197/3 = 732.333|39710条新约束已核验；第四轮无新约束，独立算法确认所选131锚点、三层窗口闭包固定点|')
code = replace_exact(code, '这些项取最大值，不能相加。',
    '资源窗口闭包在第四轮达到固定点，独立算法检查全部35192个窗口后通过。这只证明所选约束生成方法已收敛，不证明实际硬件可按该周期调度；详见 [READY_RELAXED_FIXED_POINT.md](READY_RELAXED_FIXED_POINT.md)。\\n\\n这些项取最大值，不能相加。')
code = replace_exact(code, '`pipeline_ready_relaxed_round1/2.json` 和 `pipeline_ready_relaxed_summary.json`',
    '`pipeline_ready_relaxed_round1`至`round4.json`、`pipeline_ready_relaxed_summary.json`、`pipeline_ready_relaxed_extension_summary.json`及独立复核`pipeline_ready_relaxed_fixed_point_audit.json`')
target.write_text(code,encoding='utf-8',newline='\n')
subprocess.run([sys.executable,str(target)],check=True)

report = f'''# ready=0模型：资源窗口闭包复核

本次只有CPU侧计算，没有启动新的GPU实验，没有新增硬件参数，也没有修改FA或消融性能数据。

从已纠错的两轮模型继续。第三轮新增98条约束，最多加强单个窗口4 cycles；第四轮没有新增约束。两轮的精确最大环比均为2197/3，即732.333333 cycles/KV，仍低于发射工作量下界786。

独立复核没有调用原约束生成器的`strongest_corner`算法，而是用二维加权后缀直方图枚举全部release/completion阈值组合。100组随机穷举自测通过，随后检查全部{audit['windows_verified']}个窗口，资源窗口计数为`{json.dumps(audit['resource_windows_verified'],sort_keys=True)}`。最大超出量为0。最大环证书及覆盖全部边的整数势函数也通过核验。

因此，当前131个锚点、三层展开、现有资源参数下的闭包已达固定点。它不等价于所有可能窗口都已覆盖，更不代表一个可实现的完整硬件调度。不能继续重复同一闭包期待得到贴近FA实测的周期。

当前结果保持不变：下界786 cycles/KV，同频dense FP8峰值比例上限512/786=65.139949%，标称4.5 PFLOPS归一化上限2.931297710 PFLOPS。长序列实测占该标称口径上限58.56%–59.65%；不是严格同频利用率。

ready-check=61仍撤回；未知延迟放松为0不是硬件零延迟。38-cycle候选的128-check留出失败仍然保留。实际最大瓶颈尚未确认，下一步应独立分离原生单检查等待或混合调度成本；设计记录见[READY_SINGLE_CHECK_NEXT.md](READY_SINGLE_CHECK_NEXT.md)。

## 复核记录

- 扩展：`extend_ready_relaxed_closure.py`，第三、四轮证明及`pipeline_ready_relaxed_extension_summary.json`。
- 独立验证：`audit_ready_relaxed_fixed_point.py`及`pipeline_ready_relaxed_fixed_point_audit.json`。
- 原始归档：`{raw['archive']}`，SHA256 `{raw['sha256']}`；全部条目验证后才更新当前报告。
- 旧两轮证明及原始性能文件未变。当前入口`ceiling_comparison.py`在读取FA性能数据前完成理论模型构建和证明文件验证。

该结果完善了模型的数学验证，尚未完成用户要求的完整最大瓶颈识别。
'''
(p/'READY_RELAXED_FIXED_POINT.md').write_text(report,encoding='utf-8',newline='\n')
intro = f'''## Authoritative latest: ready-relaxed closure fixed point independently verified

Goal ACTIVE; actual complete FA bottleneck/tightness still unproved. Parent8939f164929fbafd9cba85992dafe41ad936f9cd verified. Its60file commit and local65entry backup followup_ready_revision_20261128.zip verified, SHA8536f1593413daf9c0592c35066b25148f26e85648c626d513c7d657810fef7e. Preserve Tcutlass. NoGPUtestsstarted this follow-up; noSourceCounters/globaltimer, noFAchanges, noFAmeasurementfitting, no subagents.

- CPU extend_ready_relaxed_closure.py session96432 TERMINAL0: freshready0 thirdround98cuts (maxstrengthening4), fourthround0, exact2197/3 both,234.413s. No61-derivedcutsused. ThirdSHA61aeaf63cf04b8b8d860153c6bb664684475e41a7a1fae9c692abb31d9b3f59e; fourthSHAaf3b34f034ea1850a2e955a27746d7230493b223a1846bc4544c4a05ec070ca1.
- Independent audit_ready_relaxed_fixed_point.py session21669 TERMINAL0:100randomexhaustivetests, all35192windows, weighted2Dsuffixalgorithm(notstrongest_corner), maximumexcess0, exactlowercycle+all-edgepotentialverified. Resourcecounts {json.dumps(audit['resource_windows_verified'],sort_keys=True)}. Current selected131anchors/3layerswindowoperatorFIXEDPOINT, notfullhardwaretimelineproof. DoNOT repeat thissameclosure.
- Combinedbound still786, graph732.333, nominal2.931297710PF,2032MHz3.209613760PF. LDRED0.54–1.40% and FAobservationsunchanged. ready61withdrawn,38candidateunaccepted. Modelnowloads extension/auditbeforeFAobservations; mainreportandREADY_RELAXED_FIXED_POINT.md updated.
- RawCPUarchive {raw['archive']} SHA{raw['sha256']} verified BEFOREintegration. Report/currententryoldbytesandparents preserved. Follow-up commit/backup record will identify resulting HEAD; do not assume theparent remainsHEAD.
- NEXT meaningful work remains directsinglePHASECHK result with auditedclockboundary anduniformaddressmatching, or independentmixedschedulingconstraint. READY_SINGLE_CHECK_NEXT.md is DESIGNONLY, notbuilt/running/numericallyfrozen. No pending GPUjob. Previous ready1690launches, failed128holdout, valid61retraction mustremainpreserved.

'''
target = p/'CONTINUATION.md'
old = target.read_text(encoding='utf-8')
assert old.startswith('# Active goal checkpoint')
first, rest = old.split('\n',1)
target.write_text(first+'\n\n'+intro+rest.lstrip('\n'),encoding='utf-8',newline='\n')
assert observation_hashes == {n:sha((p/n).read_bytes()) for n in observations}
result = dict(status='PASS', numerical_bound_unchanged=True, performance_sources_unchanged=observation_hashes,
              raw_archive=raw['archive'],raw_sha256=raw['sha256'],selected_window_fixed_point=True,
              actual_bottleneck_proven=False, full_FA_used_only_for_comparison=True)
(p/'ready_relaxed_closure_integration.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(result,indent=2))
