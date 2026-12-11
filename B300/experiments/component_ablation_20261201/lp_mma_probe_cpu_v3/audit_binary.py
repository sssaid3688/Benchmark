"""CPU audit of actual smoke/capture exports; never treats a probe as native timing."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from run_worker import HERE,P,ARMS,sha,save
sys.path.insert(0,str(P))
from prepare_recompiled_corr_policy import parse_sections,encode,opcode

def read(path):
    sections=parse_sections(path.read_text());assert len(sections)==1
    body=next(iter(sections.values()))
    return body,Counter(opcode(x) for x in body)

def integer_rcps(body):
    result=[]
    for i,x in enumerate(body):
        m=re.fullmatch(r'MUFU.RCP (R\d+), (R\d+)',x['asm'])
        if not m:continue
        before=body[max(0,i-16):i];after=body[i+1:i+25]
        converts=[y for y in before if re.fullmatch(r'I2F.RP '+m[2]+r', (?:UR|R)\d+',y['asm'])]
        adjusted={m[1]}
        for y in after:
            add=re.fullmatch(r'VIADD (R\d+), '+m[1]+r', 0xffffffe',y['asm']) or re.fullmatch(r'IADD3 (R\d+), PT, PT, '+m[1]+r', 0xffffffe, RZ',y['asm'])
            if add:adjusted.add(add[1])
        truncs=[y for y in after if any(re.fullmatch(r'F2I.FTZ.U32.TRUNC.NTZ R\d+, '+reg,y['asm']) for reg in adjusted)]
        if converts and truncs:
            result.append(dict(rcp_pc=hex(x['pc']),input_integer_conversion=converts[-1],output_integer_conversion=truncs[0]))
    return result

def timer_sites(body,arm):
    ts=[i for i,x in enumerate(body) if 'SR_GLOBALTIMER' in x['asm']]
    assert len(ts)==6
    spans=[body[ts[i]:ts[i+1]] for i in range(5)]
    def wait(xs,offset):return [x for x in xs if opcode(x)=='SYNCS.PHASECHK.TRANS64.TRYWAIT' and re.search(r'\[UR\d+\+'+offset+r'\]',x['asm'])]
    shift=arm.endswith('defer_qk0_wait')
    assert len(wait(spans[0],'0x70'))==(0 if shift else 1)
    assert len(wait(spans[1],'0x88'))==1
    assert len(wait(spans[2],'0x70'))==(1 if shift else 0)
    assert sum(opcode(x)=='UTCQMMA' for x in spans[2])==4
    assert sum(opcode(x)=='UTCCP.T.S.4x32dp128bit' for x in spans[2])==2
    assert sum(opcode(x)=='UTCBAR' for x in spans[2])==1
    assert [x['asm'] for x in spans[3] if opcode(x).startswith('BAR.SYNC')]==['BAR.SYNC.DEFER_BLOCKING 0xb, 0xa0']
    assert len(wait(spans[4],'0x78'))==1
    assert sum(opcode(x)=='UTCQMMA' for x in spans[4])==4
    assert sum(opcode(x)=='UTCCP.T.S.4x32dp128bit' for x in spans[4])==2
    assert sum(opcode(x)=='UTCBAR' for x in spans[4])==1
    before=body[max(0,ts[0]-24):ts[0]];commits=[i for i,x in enumerate(before) if opcode(x)=='UTCBAR'];assert commits
    assert not any(opcode(x)=='UTCQMMA' for x in before[commits[-1]+1:])
    return dict(status='PASS_SIX_READ_SITES_BRACKET_EXPECTED_SYNC_AND_MMA',timer_pcs=[hex(body[i]['pc']) for i in ts],
                QK0_wait_span='C_D' if shift else 'A_B',PV1_MMA_span='C_D',QK1_MMA_span='E_F',
                P1O1_wait_span='B_C',p0_named_wait_span='D_E',note='Stores and scheduling add perturbation; this does not prove zero overhead.')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('job',type=Path);a=ap.parse_args()
    worker=a.job/'worker';r=json.loads((worker/'result.json').read_text());arm=r['identity']['arm'];assert arm in ARMS
    kind,parentarm=arm.split('_',1);directory='lp_native_wait_cpu_v1' if kind=='native' else 'lp_mma_wait_cpu_v1'
    parent=P/directory/f'perf_{parentarm}_170100_v1/worker'
    parent_record=json.loads((parent/'run.json').read_text())
    pbody,pcounts=read(parent/'selected.sass')
    assert sha(parent/'selected.cubin')==parent_record['selected_cubin_sha256']
    protected_prefix=('UTC','UTMA','LDTM','STTM','SYNCS','BAR','FENCE','FMUL','FFMA','FADD','FSETP','MUFU','F2FP','FMNMX','SHFL')
    out=dict(status='REVIEW_REQUIRED',worker_sha256=sha(worker/'result.json'),arm=arm,shape=r['shape'],
             parent_cubin_sha256=sha(parent/'selected.cubin'),binaries={})
    for variant in ('off','probe'):
        path=worker/(variant+'.sass')
        if not path.exists():continue
        body,counts=read(path)
        diff={k:[pcounts[k],counts[k]] for k in sorted(set(counts)|set(pcounts)) if counts[k]!=pcounts[k]}
        protected={k:v for k,v in diff.items() if k.startswith(protected_prefix)}
        resources=(worker/(variant+'.resources')).read_text()
        timers=[i for i,x in enumerate(body) if 'SR_GLOBALTIMER' in x['asm']]
        neighborhoods=[body[max(0,i-12):i+15] for i in timers]
        save(worker/(variant+'_timer_neighborhoods.json'),neighborhoods)
        exact=encode(body)==encode(pbody)
        entry=dict(function_sha256=hashlib.sha256(encode(body)).hexdigest(),parent_text_equal=exact,
                   instructions=len(body),parent_instructions=len(pbody),instruction_increase_percent=100*(len(body)/len(pbody)-1),
                   opcode_diff=diff,protected_opcode_diff=protected,resources=resources,globaltimer_instructions=len(timers),
                   globaltimer_pcs=[hex(body[i]['pc']) for i in timers],no_local_memory=not counts['LDL'] and not counts['STL'])
        out['binaries'][variant]=entry
        if r['shape'][2]>=8193:
            unexpected = {k:v for k,v in protected.items() if not (variant=='probe' and k=='MUFU.RCP' and v[1]-v[0]==2)}
            entry['extra_index_RCP_requires_site_review']=bool(protected.get('MUFU.RCP'))
            save(a.job/'binary_audit.json',out)
            assert not unexpected, unexpected
            assert entry['no_local_memory'] and 'REG:128' in resources and 'STACK:0' in resources and 'LOCAL:0' in resources
            assert exact if variant=='off' else len(timers)==6
            if variant=='probe':
                pi,ci=integer_rcps(pbody),integer_rcps(body)
                entry['integer_rcp_sites']=ci;entry['parent_integer_rcp_sites']=pi
                assert len(ci)-len(pi)==counts['MUFU.RCP']-pcounts['MUFU.RCP']==2
                entry['extra_index_RCP_requires_site_review']=False
                entry['timer_site_review']=timer_sites(body,arm)
    if r['shape'][2]>=8193:
        out['status']='PASS_PARENT_TEXT_PROTECTED_COUNTS_AND_TIMER_SITES'
    else:out['status']='SMALL_SHAPE_EXPORT_ONLY_NOT_SAME_PARENT_SPECIALIZATION'
    save(a.job/'binary_audit.json',out)
    print(json.dumps({k:out[k] for k in ('status','arm','shape')}))

if __name__=='__main__':main()
