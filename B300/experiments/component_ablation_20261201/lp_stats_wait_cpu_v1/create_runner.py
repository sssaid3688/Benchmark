"""Adapt the frozen stats-value runner into an independent wait experiment."""
import ast
import hashlib
from pathlib import Path

HERE=Path(__file__).resolve().parent
P=HERE.parent

def main():
    old=P/'lp_stats_value_cpu_v1/run.py'
    assert hashlib.sha256(old.read_bytes()).hexdigest()=='fe132323852fdf9a27a80c85d9f8ffa5e49626dff6056a2158bb96fdc701ad1d'
    s=old.read_text()
    start=s.index('def provenance(a):');end=s.index('\ndef smoke_gate',start)
    s=s[:start]+'''def provenance(a):
    manifest=validate(a.overlay)
    assert sha(OLD_MANIFEST.read_bytes())==OLD_SHA
    gate=json.loads(OLD_MANIFEST.read_text())
    assert gate['status']=='PASS_STATS_VALUE_ALL_SHAPES_AND_STATIC_GATE'
    assert gate['provenance']['driver_sha256']==sha((P/'lp_stats_value_cpu_v1/run.py').read_bytes())
    row=next(r for r in gate['workers'] if '/local_scale_8193/' in r['path'])
    wp=Path(row['path']);assert sha(wp.read_bytes())==row['sha256']
    prior=json.loads(wp.read_text());assert prior['finite'] and prior['repeat_bitwise_equal'] and prior['control_bitwise_equal']
    raw=(wp.parent/'compiled.cubin').read_bytes()
    assert sha(raw)==prior['compiled_cubin_sha256']=='e3a855c31af095b9e9e23e448b8dbce6e166392ea2c9fe35e29eb22b3650a1e2'
    parent=dict(cubin=str(wp.parent/'compiled.cubin'),sha256=sha(raw),worker_json=str(wp))
    selected=dict(parent,changed_bytes=[])
    prov=dict(driver_sha256=sha(Path(__file__).read_bytes()),overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),
              prepare_sha256=sha((HERE/'prepare.py').read_bytes()),old_manifest_sha256=OLD_SHA,
              helpers={n:sha((P/n).read_bytes()) for n in ('run_lp_sw32_runtime.py','run_own_h40_opportunistic.py','extract_lp_ncu_cubin.py')})
    return manifest,parent,selected,prov
''' + s[end:]
    replacements={
      "OLD_MANIFEST=P/'lp_bypass_guard_artifacts_v1/manifest.json'":"OLD_MANIFEST=P/'lp_stats_value_cpu_v1/smoke_v3/gate.json'",
      "OLD_SHA='3107739a27a035e22ad1691812ca86e27946c06b242c547049986c914c92b790'":"OLD_SHA='d6128ec7e0506137944dc568d100390b0ffa773fc828d97151825e4f1ad9f9b8'",
      "opts=argparse.Namespace(repo=a.repo,heads=40,seed=0,distribution='normal')":"opts=argparse.Namespace(repo=a.repo,heads=40,seed=a.seed,distribution='normal')",
      "metadata=bench.metadata(opts),correct_FA_claim=False,clock_changes=False,globaltimer=False)":"metadata=bench.metadata(opts),seed=a.seed,correct_FA_claim=False,clock_changes=False,globaltimer=False)",
      "prior=json.loads(Path(parent['worker_json']).read_text());assert rec['metadata']==prior['metadata']":"prior=json.loads(Path(parent['worker_json']).read_text());expected_metadata=json.loads(json.dumps(prior['metadata']));expected_metadata['input']['seed']=a.seed;assert rec['metadata']==expected_metadata",
      "if a.arm=='control' and a.sequence==8193:assert rec['output_digest']==prior['output']":"if a.arm=='control' and a.sequence==8193 and a.seed==0:assert rec['output_digest']==prior['output_digest']",
      "output=fn().clone();torch.cuda.synchronize();repeat=fn().clone();torch.cuda.synchronize()":"output=fn().clone();torch.cuda.synchronize();repeat=fn().clone();torch.cuda.synchronize()\n        if a.phase=='smoke':\n            for _ in range(19):\n                repeat=fn().clone();torch.cuda.synchronize();assert bool(torch.equal(output,repeat)), 'Repeated output changed'\n            rec['repeat_stress_calls']=20",
      "'--arm',arm,'--sequence',str(q),":"'--arm',arm,'--sequence',str(q),'--seed',str(a.seed),",
      "ap.add_argument('--smoke-gate',type=Path,default=HERE/'smoke_v3/gate.json');ap.add_argument('--control-object',type=Path)":"ap.add_argument('--smoke-gate',type=Path,default=HERE/'smoke_v1/gate.json');ap.add_argument('--control-object',type=Path)\n    ap.add_argument('--seed',type=int,choices=(0,1,13),default=0)",
      "assert sys.platform.startswith('linux')":"assert sys.platform.startswith('linux')\n    assert a.phase=='smoke' or a.seed==0",
      "f'control_{a.sequence}/worker/selected.o'":"f'control_{a.sequence}_seed0/worker/selected.o'",
      "if a.arm=='local_scale'":"if a.arm=='skip_interior_wait'",
      "a.arm=='local_scale'":"a.arm=='skip_interior_wait'",
    }
    for old,new in replacements.items():
        if old not in s:
            # The second arm-name spelling may already be handled by the first.
            assert old=="a.arm=='local_scale'"
            continue
        s=s.replace(old,new)
    start=s.index('        for q in SHAPES:',s.index("if a.phase=='smoke':",s.index('def main')))
    end=s.index("        save(a.out_dir/'gate.json'",start)
    s=s[:start]+'''        for seed in (0,1,13):
            a.seed=seed
            for q in SHAPES:
                ctrl=a.out_dir/f'control_{q}_seed{seed}/worker/selected.o'
                for arm in ARMS:
                    out=a.out_dir/f'{arm}_{q}_seed{seed}';r=execute_one(a,arm,q,out,ctrl if arm!='control' else None);runs.append((out,r))
        compiled={};rows=[]
        for seed in (0,1,13):
            for q in SHAPES:
                pair=[r for _,r in runs if r['shape'][2]==q and r['seed']==seed];assert len(pair)==2
                assert pair[0]['inputs']==pair[1]['inputs'] and pair[0]['output_digest']==pair[1]['output_digest']
                for arm in ARMS:
                    r=next(r for r in pair if r['arm']==arm)
                    assert r['repeat_stress_calls']==20
                    if arm not in compiled:compiled[arm]={}
                    if str(q) in compiled[arm]:assert compiled[arm][str(q)]==r['compiled_cubin_sha256']
                    compiled[arm][str(q)]=r['compiled_cubin_sha256']
                baseline,treatment=[next(r for r in pair if r['arm']==arm) for arm in ARMS]
                for op in ('UTCQMMA','UTCCP.T.S.4x32dp128bit','UTMALDG.3D','UTMASTG.4D','UTCBAR','STTM.x8'):
                    assert baseline['opcode_counts'].get(op)==treatment['opcode_counts'].get(op),(q,op)
                assert treatment['opcode_counts'].get('LDTM',0)==0 and treatment['opcode_counts'].get('STTM',0)==0
                rows.append(dict(sequence=q,seed=seed,bitwise_equal=True,same_inputs=True,repeat_stress_calls=20))
        g=dict(status='PASS_STATS_WAIT_ALL_SHAPES_AND_STATIC_GATE',provenance=prov,rows=rows,compiled_cubin_sha256=compiled,
               workers=[dict(path=str(out/'worker/run.json'),sha256=sha((out/'worker/run.json').read_bytes())) for out,_ in runs],
               caveat='Only interior stats-empty acquire is conditional; first/last/releases/phase preserved. Source recompilation changes scheduling. This is a dependency ablation, not an instruction latency.')
''' + s[end:]
    # Status strings are namespaced so no old evidence can be mistaken for this gate.
    s=s.replace('PASS_STATS_VALUE','PASS_STATS_WAIT')
    # The parent source gate is intentionally the earlier stats-value result.
    s=s.replace("assert gate['status']=='PASS_STATS_WAIT_ALL_SHAPES_AND_STATIC_GATE'", "assert gate['status']=='PASS_STATS_VALUE_ALL_SHAPES_AND_STATIC_GATE'")
    s=s.replace('Independent stats-value source experiment','Independent interior-wait source experiment')
    ast.parse(s)
    out=HERE/'run.py';assert not out.exists();out.write_text(s)
    print(hashlib.sha256(out.read_bytes()).hexdigest())

if __name__=='__main__':main()
