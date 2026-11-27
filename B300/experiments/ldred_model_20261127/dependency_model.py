#!/usr/bin/env python3
"""Experimental SASS dependency model. No full-FA timings are inputs.

This is an optimistic dependency model, not a validated full GPU simulator.
Hardware parameters come only from independent primitive probes. Explicitly
missing queue/read-barrier/memory parameters are zero, never fitted to FA.
"""
import json
from pathlib import Path
import re
from sass_schedule import read

REG=re.compile(r'(?<![A-Z0-9_])(?:UR\d+|R\d+|UP\d+|P\d+)(?![A-Z0-9_])')

def registers(operand):
    result=set(REG.findall(operand))
    for m in re.finditer(r'\b(R\d+)\.F32x2',operand):
        result.add('R'+str(int(m[1][1:])+1))
    return result

def describe(i,params):
    s=i['asm'];pred=''
    if s.startswith('@'):pred,s=s.split(None,1)
    fields=s.split(None,1);op=fields[0];args=fields[1].split(',') if len(fields)>1 else []
    args=[a.strip() for a in args]
    writes=set();reads=registers(s)|registers(pred)
    result_latency=4.0;port='other';interval=1.0
    if op.startswith(('BRA','BAR.','FENCE.','NOP','SYNCS.ARRIVE','ST')):
        result_latency=0.0
    elif op.startswith('LDTM'):
        n=int(re.search(r'\.x(\d+)',op)[1])
        r=args[1] if '.STAT.' in op else args[0]
        base=int(re.search(r'R(\d+)',r)[1]);writes|={'R'+str(base+j) for j in range(n)}
        if '.STAT.' in op:writes|=registers(args[0])
        result_latency=params['ldred32' if '.STAT.' in op else 'load'+str(n)]
        port='tmem'
        interval=params.get('tmem_interval_red32' if '.STAT.' in op else 'tmem_interval_plain'+str(n),1.0)
    elif op.startswith('SHFL'):
        writes=registers(args[1]);result_latency=params['shfl'];port='shuffle';interval=4.0
    elif args:
        writes=registers(args[0])
        if op.startswith(('FFMA2','FADD2','FMUL2')):
            writes|={'R'+str(int(r[1:])+1) for r in list(writes) if r.startswith('R')}
    if op.startswith('MUFU'):
        result_latency=params['ex2'];port='xu';interval=4.0
    elif op.startswith(('FFMA2','FADD2','FMUL2')):
        port='packed_fma';interval=2.0
    elif op.startswith(('FMNMX','F2FP','LOP3','IADD3','SHF.','LEA','PRMT')):
        port='alu';interval=2.0
    if op.startswith('R2UR'):result_latency=params['r2ur']
    if op.startswith('LDS'):result_latency=params.get('lds',0.0)
    if op.startswith('SYNCS.PHASECHK'):result_latency=params['mbarrier_ready']
    # Destination registers may also be read as later operands (accumulation).
    if writes:
        first_sources=2 if op.startswith('SHFL') or (op.startswith('LDTM') and '.STAT.' in op) else 1
        reads=set().union(*(registers(a) for a in args[first_sources:]))|registers(pred)
    if op.startswith('STTM'):
        n=int(re.search(r'\.x(\d+)',op)[1]);base=int(re.search(r'R(\d+)',args[-1])[1])
        reads|={'R'+str(base+j) for j in range(n)}
    return {'op':op,'reads':reads,'writes':writes,'latency':result_latency,'port':port,'interval':interval}

def serial_loop(ins,params,rounds=32):
    ready={};bars={};ports={};t=0.0;last=0.0;hist=[]
    for k in range(rounds):
        start=t
        for i in ins:
            d=describe(i,params)
            at=max([t,ports.get(d['port'],0.0) if d['port']=='tmem' else 0.0]+[ready.get(r,0.0) for r in d['reads']]+[bars.get(b,0.0) for b in range(6) if i['wait']&(1<<b)])
            if d['port']=='tmem':ports[d['port']]=at+d['interval']
            done=at+d['latency']
            for r in d['writes']:ready[r]=done
            if i['wrbar']<6:bars[i['wrbar']]=done
            # Read dependency barriers are deliberately optimistic until measured.
            if i['rdbar']<6:bars[i['rdbar']]=at
            extra=params.get('named_barrier',0.0) if d['op'].startswith('BAR.') else 0.0
            t=at+max(1,i['stall'],extra)
        hist.append(t-start)
    return {'period':sum(hist[-8:])/8,'last_iterations':hist[-8:]}

def get_path(sass,ranges):
    return [i for i in read(sass) if any(a<=i['pc']<b for a,b in ranges)]

def two_groups(paths,params,rounds=64,initial_offset=0.0):
    # One representative warp from each 4-warp group per SMSP. The other
    # SMSPs have the same instruction streams. A named barrier receives four
    # arrivals per representative (2 cycles/warp), then releases after 24 cycles.
    states=[dict(pc=0,iteration=0,t=0.0,ready={},bars={},blocked=False,ends=[]) for _ in paths]
    states[1]['t']=initial_offset
    issue=0.0;ports={};bar_end=0.0;bar_waiting=[];last=-1
    while any(s['iteration']<rounds for s in states):
        candidates=[]
        for w,s in enumerate(states):
            if s['blocked'] or s['iteration']>=rounds:continue
            i=paths[w][s['pc']];d=describe(i,params)
            at=max([issue,s['t'],ports.get(d['port'],0.0)] +
                   [s['ready'].get(r,0.0) for r in d['reads']] +
                   [s['bars'].get(b,0.0) for b in range(6) if i['wait']&(1<<b)])
            candidates.append((at,w==last,w,i,d))
        if not candidates:raise RuntimeError('Barrier schedule deadlock')
        at,_,w,i,d=min(candidates,key=lambda x:x[:3]);s=states[w];last=w
        done=at+d['latency']
        for r in d['writes']:s['ready'][r]=done
        if i['wrbar']<6:s['bars'][i['wrbar']]=done
        if i['rdbar']<6:s['bars'][i['rdbar']]=at
        issue=at+1;ports[d['port']]=at+d['interval']
        s['t']=at+max(1,i['stall'])
        if d['op'].startswith('BAR.'):
            s['blocked']=True;bar_waiting.append(w)
            bar_end=max(bar_end,at)+8.0
            if len(bar_waiting)==2:
                release=bar_end+24.0
                for v in bar_waiting:states[v]['blocked']=False;states[v]['t']=max(states[v]['t'],release)
                bar_waiting=[]
        s['pc']+=1
        if s['pc']==len(paths[w]):
            s['ends'].append(s['t']);s['pc']=0;s['iteration']+=1
    periods=[]
    for s in states:
        periods.append([(b-a) for a,b in zip(s['ends'][-9:-1],s['ends'][-8:])])
    return {'period':max(sum(p)/len(p) for p in periods),'last_periods_by_group':periods}

if __name__=='__main__':
    root=Path(__file__).resolve().parent
    params={'ex2':14.0,'shfl':26.0,'mbarrier_ready':61.0,'r2ur':13.0,
            'ldred32':0.0,'load32':0.0,'load64':0.0,'lds':0.0,'named_barrier':40.0}
    # These are manually selected steady, unmasked paths in the ResidualMask
    # template. Aligned NoMask compilation must be audited separately.
    paths={
      'g0':[(0x9b00,0x9ce0),(0x9d70,0xac90),(0xad00,0xad60),(0xae20,0xae80)],
      'g1':[(0x9b00,0x9c40),(0x9ce0,0x9d00),(0x9d70,0xa3f0),(0xa450,0xad00),(0xad40,0xad60),(0xae20,0xae80)]}
    results={}
    for name,ranges in paths.items():
        ins=get_path(root/'ldred32.sass',ranges)
        results[name]={'instructions':len(ins),'model':serial_loop(ins,params)}
    group_paths=[get_path(root/'ldred32.sass',v) for v in paths.values()]
    print(json.dumps({'parameters':params,'single_warp_optimistic':results,
                     'two_group_issue_schedule':two_groups(group_paths,params)},indent=2))
