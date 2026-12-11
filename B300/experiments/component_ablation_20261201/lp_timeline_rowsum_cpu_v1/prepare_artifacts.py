"""CPU-only exact row-sum NOP variants of existing v2 off/probe exports."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
P=HERE.parent
sys.path.insert(0,str(P))
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,encode,sha,controls,opcode
from audit_probe_rowsum import audit_v2_rowsum

CTRL_MASK=((1<<17)-1)<<41

def save(path,value): path.write_text(json.dumps(value,indent=2)+'\n')
def source_path(p,sequence,variant):
    if sequence==8193:return p/'lp_timeline_probe_cpu_v2/smoke_v1'/f's{sequence}_{variant}.o'
    index=0 if variant=='off' else 1
    return p/f'lp_timeline_h40_s{sequence}_abba_v2'/f'{index}_{variant}/worker'/f's{sequence}_{variant}.o'

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--experiment-root',type=Path,default=P)
    ap.add_argument('--out-dir',type=Path,default=HERE/'artifacts_v1')
    ap.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    ap.add_argument('--write',action='store_true')
    a=ap.parse_args()
    if not a.write:
        print(json.dumps(dict(status='PLAN_CPU_ONLY',GPU_launches=0,sequences=[8193,170100,510300],
                             variants=['off','probe'],sum_modes=['keep','freeze'])));return
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    v2=a.experiment_root/'lp_timeline_probe_cpu_v2'
    gate=v2/'smoke_v1/result.json'
    gate_record=json.loads(gate.read_text());assert gate_record['status']=='PASS'
    assert {r['sequence'] for r in gate_record['rows'] if r['pass']}=={127,129,257,8193}
    assert sha((v2/'run_probe.py').read_bytes())==gate_record['identity']['driver_sha256']
    result=dict(status='PREPARING_CPU_ONLY',GPU_launches=0,variants=[],
                patcher_sha256=sha(Path(__file__).read_bytes()),
                dfa_sha256=sha((HERE/'audit_probe_rowsum.py').read_bytes()),
                original_v2_gate=dict(path=str(gate),sha256=sha(gate.read_bytes()),identity=gate_record['identity']),
                original_v2_driver_sha256=sha((v2/'run_probe.py').read_bytes()),
                original_v2_decoder_sha256=sha((v2/'decode_probe.py').read_bytes()),
                diagnostic_freeze_not_correct_FA=True)
    save(a.out_dir/'manifest.json',result)
    for sequence in [8193,170100,510300]:
        for variant in ['off','probe']:
            source=source_path(a.experiment_root,sequence,variant)
            host=source.read_bytes();raw,evidence=extract(host)
            stem=f's{sequence}_{variant}';cubin=a.out_dir/(stem+'_original.cubin');cubin.write_bytes(raw)
            sass=subprocess.check_output([a.cuobjdump,'--dump-sass',str(cubin)],text=True)
            (a.out_dir/(stem+'_original.sass')).write_text(sass)
            functions=parse_sections(sass);assert len(functions)==1
            name,xs=next(iter(functions.items()));checked=audit_v2_rowsum(xs)
            save(a.out_dir/(stem+'_dfa.json'),checked)
            targets={x['pc'] for x in checked['selected']};assert len(targets)==66
            donor=next(x for x in xs if x['asm']=='NOP' and controls(x)['rdbar']==controls(x)['wrbar']==7 and controls(x)['wait_mask']==0)
            words=encode(xs);assert raw.count(words)==1;at=raw.index(words)
            resources=subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(cubin)])
            for mode in ['keep','freeze']:
                body=[dict(x) for x in xs]
                for x in body:
                    if mode=='freeze' and x['pc'] in targets:
                        old=next(y for y in xs if y['pc']==x['pc'])
                        x.update(lo=donor['lo'],hi=(donor['hi']&~CTRL_MASK)|(x['hi']&CTRL_MASK),asm='NOP')
                        assert controls(x)==controls(old)
                newwords=encode(body);modified=raw[:at]+newwords+raw[at+len(words):]
                changed=[i for i,(x,y) in enumerate(zip(raw,modified)) if x!=y]
                assert len(raw)==len(modified)
                assert {((i-at)//16)*16 for i in changed}==(targets if mode=='freeze' else set())
                assert all(at<=i<at+len(words) for i in changed)
                arm=f'{stem}_{mode}';file=a.out_dir/(arm+'.cubin');file.write_bytes(modified)
                actual_sass=subprocess.check_output([a.cuobjdump,'--dump-sass',str(file)],text=True)
                (a.out_dir/(arm+'.sass')).write_text(actual_sass)
                actual=parse_sections(actual_sass);assert actual=={name:body}
                actual_resources=subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(file)])
                assert actual_resources==resources
                (a.out_dir/(arm+'.resources')).write_bytes(actual_resources)
                delta=Counter(opcode(x) for x in body);before=Counter(opcode(x) for x in xs)
                delta={k:delta[k]-before[k] for k in set(delta)|set(before) if delta[k]!=before[k]}
                assert delta==({'FADD2':-64,'FMUL':-1,'FADD':-1,'NOP':66} if mode=='freeze' else {})
                assert host.count(raw)==1;start=host.index(raw)
                newhost=host[:start]+modified+host[start+len(raw):]
                destination=a.out_dir/(arm+'.o');destination.write_bytes(newhost)
                assert [i for i,(x,y) in enumerate(zip(host,newhost)) if x!=y]==[start+i for i in changed]
                result['variants'].append(dict(sequence=sequence,variant=variant,sum_mode=mode,
                    source_object=str(source),source_object_sha256=sha(host),original_cubin_sha256=sha(raw),
                    cubin=file.name,cubin_sha256=sha(modified),object=destination.name,object_sha256=sha(newhost),
                    original_function_sha256=sha(words),function_sha256=sha(newwords),loaded_function=name,
                    changed_cubin_bytes=changed,target_pcs=sorted(targets),opcode_delta=delta,
                    unchanged_control_fields=True,resources_identical=True,unchanged_other_bytes=True,
                    resource_usage=resources.decode(),dfa=stem+'_dfa.json'))
                save(a.out_dir/'manifest.json',result)
    result['status']='PASS_CPU_EXACT_V2_ROWSUM_ARTIFACTS_RUNTIME_PENDING'
    save(a.out_dir/'manifest.json',result)
    print(json.dumps(dict(status=result['status'],variants=len(result['variants']),GPU_launches=0)))

if __name__=='__main__':main()
