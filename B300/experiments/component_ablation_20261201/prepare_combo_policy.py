"""Dedicated CPU audit and exact predicate patch for instrumented O policies."""
from collections import Counter
import json,re,subprocess,struct
from pathlib import Path
import prepare_recompiled_corr_policy as old
import prepare_allhw_exp as c
P=Path(__file__).resolve().parent

def last_write(xs, reg):
    hits=[x for x in xs if re.match(r'(?:MOV|HFMA2|IMAD.MOV.U32) '+reg+r',',re.sub(r'^@!?P\d+ ','',x['asm']))]
    assert hits;return hits[-1]

def integer_constant(x):
    a=re.sub(r'^@!?P\d+ ','',x['asm'])
    if re.fullmatch(r'MOV R\d+, 0x[0-9a-f]+',a):return int(a.split()[-1],16)
    m=re.fullmatch(r'HFMA2 R\d+, -RZ, RZ, 0, ([0-9.e+-]+)',a)
    assert m,('Unreviewed flag value',a)
    return int.from_bytes(struct.pack('<e',float(m[1])),'little')

def instrumented_guard(xs):
    candidates=[]
    for x in xs:
        m=old.GUARD.fullmatch(x['asm'])
        if not m:continue
        end=int(m[2],16);body=xs[x['pc']//16+1:end//16]
        count=Counter(old.opcode(z) for z in body)
        if (count['FMUL2'],count['LDTM.x16'],count['STTM.x16'])!=(64,8,8):continue
        assert count['MUFU.EX2']==count['FENCE.VIEW.ASYNC.T']==1
        assert xs[end//16]['asm'].startswith('SYNCS.ARRIVE.TRANS64.RED')
        assert not any(old.opcode(z).startswith(('UTC','UTMA','SYNCS','BAR.SYNC','CALL','EXIT','RET')) for z in body)
        pre=xs[max(0,x['pc']//16-160):x['pc']//16]
        votes=[z for z in pre if z['asm']==f'VOTE.ANY {m[1]}, {m[1]}'];assert len(votes)==1
        vote=votes[0]
        comps=[z for z in pre if z['pc']<vote['pc'] and re.match(r'FSETP.NEU(?:\.\w+)* '+m[1]+r', PT, R\d+, R\d+, PT',z['asm'])]
        assert len(comps)==1;comp=comps[0]
        rr=re.findall(r'R\d+',comp['asm']);assert int(rr[1][1:])==int(rr[0][1:])+1
        loads=[z for z in pre if z['pc']<comp['pc'] and z['asm'].startswith('LDTM.x2 '+rr[0]+',')];assert len(loads)==1
        for z in pre:
            if vote['pc']<z['pc']:assert not re.match(r'(?:FSETP|ISETP|PSETP|PLOP3|VOTE)(?:\.\w+)* '+m[1]+r'[, ]',z['asm'])
        waits=[z for z in pre if vote['pc']<z['pc'] and z['asm'].startswith('SYNCS.PHASECHK.TRANS64.TRYWAIT')];assert len(waits)==1
        wait=waits[0];wi=wait['pc']//16;fail=xs[wi+1];fm=old.GUARD.fullmatch(fail['asm']);assert fm
        slow_pc=int(fm[2],16);slow=[]
        for z in xs[slow_pc//16:slow_pc//16+64]:
            slow.append(z)
            assert not old.opcode(z).startswith(('LDTM','STTM','UTMA','UTC','FMUL','CALL','EXIT','RET'))
            if z['asm'].startswith('BRA '):
                assert int(z['asm'].split()[-1],16)==fail['pc']+16;break
        else:raise AssertionError('Slow wait does not return to post-wait instrumentation')
        # Both volatile flags use exactly the same address expression. Their
        # selection predicates come from the same lane/CTA/tile tests; no
        # guard predicate is used to select the reset.
        flag_re=re.compile(r'@(!?P\d+) STG.E.STRONG.SYS (.+), (R\d+)$')
        resets=[(z,flag_re.fullmatch(z['asm'])) for z in pre if loads[0]['pc']<z['pc']<wait['pc']]
        resets=[(z,a) for z,a in resets if a];assert len(resets)==1
        sets=[(z,flag_re.fullmatch(z['asm'])) for z in body];sets=[(z,a) for z,a in sets if a];assert len(sets)==1
        reset,rm=resets[0];flag,sm=sets[0];assert rm[2]==sm[2]
        assert integer_constant(last_write(pre[:pre.index(reset)],rm[3]))==1
        assert integer_constant(last_write(body[:body.index(flag)],sm[3]))==2
        # Check the actual selection and address construction, not merely the
        # printed STG operands. Both stores must use the same tile and base.
        reset_block=xs[reset['pc']//16-8:reset['pc']//16+1]
        set_block=xs[flag['pc']//16-8:flag['pc']//16+1]
        def flag_signature(block):
            sig=[z['asm'] for z in block]
            assert re.fullmatch(r'@!?P\d+ BRA 0x[0-9a-f]+',sig[0])
            sig[0]=sig[0].rsplit(' ',1)[0]
            sig[2]='ACTUAL_PATH_CONSTANT'
            return sig
        if rm[1]==sm[1]:
            signature=flag_signature(reset_block)
            assert signature==flag_signature(set_block)
            address=reset_block[-2]['asm'];assert 'IMAD.WIDE.U32' in address
            inputs=set(re.findall(r'(?<![A-Z0-9])(UR\d+|UP\d+|R\d+|P\d+)\b',' '.join(signature)))
            scratch=set()
            for z in reset_block[1:]:
                a=re.sub(r'^@!?P\d+ ','',z['asm'])
                if a.startswith('STG'):continue
                first=a.split(' ',1)[1].split(',')[0]
                scratch.add(first)
                if 'IMAD.WIDE' in a and re.fullmatch(r'R\d+',first):scratch.add('R'+str(int(first[1:])+1))
            inputs-=scratch
            invariant_slice=xs[reset['pc']//16+1:flag['pc']//16-8]
        else:
            # Reviewed late-window compiler form: reset selection is !P1 =
            # P3 && (UR8==128) && UP2; set is control-dependent on P3 and
            # predicated on P0=(UR8==128)&&UP2. The flag address is reused.
            assert rm[1]=='!P1' and sm[1]=='P0'
            needed=['UISETP.NE.OR UP0, UPT, UR8, 0x80, !UP2',
                    'PLOP3.LUT P1, PT, P3, PT, UP0, 0xae, 0xea']
            defs=[next(z for z in pre if z['asm']==a) for a in needed]
            assert defs[0]['pc']<defs[1]['pc']<reset['pc']
            body_filter=[z['asm'] for z in body if z['pc']<flag['pc']]
            assert len(body_filter)==5 and re.fullmatch(r'@!P3 BRA 0x[0-9a-f]+',body_filter[1])
            assert body_filter[2]=='UISETP.EQ.AND UP0, UPT, UR8, 0x80, UP2'
            assert body_filter[4]=='PLOP3.LUT P0, PT, PT, PT, UP0, 0x80, 0x8'
            for lane in (0,1):
                for equal in (0,1):
                    for cta in (0,1):
                        bad=int(not equal or not cta)
                        reset_selected=not ((0xae >> (lane*4+2+bad))&1)
                        set_selected=bool(lane and equal and cta)
                        assert reset_selected==set_selected
            addr_regs=re.findall(r'UR\d+|R\d+',rm[2]);assert len(addr_regs)==2
            inputs=set(addr_regs+['R'+str(int(addr_regs[-1][1:])+1),'UR8','UP2','P3'])
            invariant_slice=xs[reset['pc']//16+1:flag['pc']//16]
            signature=dict(kind='late_CSE_address_and_equivalent_predicates',reset_definitions=defs,
                set_filter=body_filter,predicate_truth_table_all_eight_cases=True)
            # These selection inputs also cannot change after the reset predicate
            # definition; P1 itself must remain live until the reset store.
            for z in xs[defs[0]['pc']//16+1:reset['pc']//16]:
                a=re.sub(r'^@!?P\d+ ','',z['asm']); dest=a.split(' ',1)[-1].split(',')[0]
                assert dest not in {'UR8','UP2','P3'}
                if z['pc']>defs[1]['pc']:assert dest!='P1'
        for z in invariant_slice:
            a=re.sub(r'^@!?P\d+ ','',z['asm'])
            if a.startswith(('ST','BRA','BSSY','BSYNC','SYNCS')):continue
            if ' ' not in a:continue
            dest=a.split(' ',1)[1].split(',')[0]
            assert dest not in inputs,('Flag input changes before set',dest,z)
        read0=min(z['pc'] for z in body if old.opcode(z)=='LDTM.x16')
        finish=max(z['pc'] for z in body if old.opcode(z)=='FENCE.VIEW.ASYNC.T')
        assert x['pc']<flag['pc']<read0
        for z in body:
            bm=re.fullmatch(r'@!?P\d+ BRA (0x[0-9a-f]+)',z['asm'])
            if bm:
                dest=int(bm[1],16)
                assert z['pc']<dest<end
                assert dest<=read0 or z['pc']>finish, 'Timer branch could bypass correction work'
            elif old.opcode(z).startswith('BRA'):raise AssertionError('Unreviewed body branch')
        assert (x['lo']>>12)&15==8+int(m[1][1:])
        assert old.controls(x)['wrbar']==old.controls(x)['rdbar']==7
        candidates.append(dict(status='STRUCTURAL_GUARD_PASS',guard_audit=dict(guard=x,target=xs[end//16],predicate=m[1],body_opcode_counts=dict(count),
            compare=comp,vote=vote,stats_load=loads[0],o_wait=wait,slow_path=slow,reset_flag=reset,set_flag=flag,
            flag_selection_address_signature=signature,flag_invariant_inputs=sorted(inputs),
            body_first_load=read0,body_store_fence=finish,actual_path_flag=True,
            limitation='Timer-on loader unroll and scheduling differ; only runtime output/perturbation gates establish usable observations')))
    assert len(candidates)==1,('Instrumented guard not unique',len(candidates))
    return candidates[0]

def main():
    build=P/'combo_timeline_build_resumed_v2/build_manifest.json';m=json.loads(build.read_text())
    assert m['status']=='COMPILED_TIMER_OFF_WORDS_IDENTICAL_INSTRUMENTED_GUARD_AUDIT_PENDING'
    previous=json.loads((P/'recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json').read_text())
    out=P/'combo_timeline_policy_build'
    failed_hash=None
    if out.exists():
        partial=(out/'policy_manifest.json').read_bytes();prior_partial=json.loads(partial)
        assert prior_partial['status']=='PREPARING_CPU_ONLY'
        assert [(v['source_arm'],v['policy']) for v in prior_partial['variants']]==[
            ('native_publication_control_off','skip'),('native_publication_control_off','execute'),
            ('native_publication_control_early','skip'),('native_publication_control_early','execute')]
        assert not (out/'failed_late_flag_gate_manifest.json').exists()
        for v in prior_partial['variants']:assert c.sha(Path(v['executable']).read_bytes())==v['sha256']
        (out/'failed_late_flag_gate_manifest.json').write_bytes(partial);failed_hash=c.sha(partial)
    else:out.mkdir()
    report=dict(status='PREPARING_CPU_ONLY',GPU_launches=0,build_manifest=str(build),build_manifest_sha256=c.sha(build.read_bytes()),schema=m['schema'],variants=[])
    if failed_hash:report['preserved_failed_flag_gate_manifest_sha256']=failed_hash
    def save():c.write_json(out/'policy_manifest.json',report)
    save()
    dump=lambda mode,exe:subprocess.check_output(['/usr/local/cuda/bin/cuobjdump',mode,str(exe)])
    for arm in m['arms']:
        src=Path(arm['executable']);raw=src.read_bytes();assert c.sha(raw)==arm['sha256']
        fs=old.parse_sections(dump('--dump-sass',src).decode())
        assert {n:c.function_summary(v) for n,v in fs.items()}==arm['functions']
        selected={n:v for n,v in fs.items() if 'Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8' in n and 'VariableLength' not in n and ('NoMask' in n or 'ResidualMask' in n)};assert len(selected)==2
        audits={n:instrumented_guard(v) if arm['timer_enabled'] else old.discover(v) for n,v in selected.items()}
        assert all(a['status']=='STRUCTURAL_GUARD_PASS' for a in audits.values())
        offsets={}
        for n,v in selected.items():
            word=old.encode(v);assert raw.count(word)==1;offsets[n]=raw.index(word)
        for policy in ('skip','execute'):
            expect,changes=old.patched_functions(fs,audits,policy);patched=bytearray(raw)
            for n,offset in offsets.items():patched[offset:offset+len(old.encode(expect[n]))]=old.encode(expect[n])
            patched=bytes(patched);changed=[i for i,(a,b) in enumerate(zip(raw,patched)) if a!=b]
            assert set(changed)=={offsets[z['function']]+z['pc']+1 for z in changes}
            key=arm['arm']+'_'+policy;exe=out/key
            if exe.exists():assert exe.read_bytes()==patched
            else:exe.write_bytes(patched);exe.chmod(0o755)
            sass=dump('--dump-sass',exe).decode();actual=old.parse_sections(sass);assert actual==expect
            assert dump('--dump-resource-usage',src)==dump('--dump-resource-usage',exe)
            assert dump('--dump-ptx',src)==dump('--dump-ptx',exe)
            identical=False
            if not arm['timer_enabled']:
                prior=next(z for z in previous['variants'] if z['parent_arm']==arm['parent_arm'] and z['policy']==policy)
                oldfs=old.parse_sections(dump('--dump-sass',prior['executable']).decode())
                identical=set(oldfs)==set(actual) and all(old.encode(oldfs[n])==old.encode(actual[n]) for n in actual)
                assert identical,'Timer-off policy changed device words relative to existing matrix'
            selected_sass='\n'.join('Function :'+z for z in sass.split('Function :')[1:] if z.splitlines()[0].strip() in selected)
            sass_path=out/(key+'.selected.sass')
            if sass_path.exists():assert sass_path.read_text()==selected_sass
            else:sass_path.write_text(selected_sass)
            report['variants'].append(dict(parent_arm=arm['parent_arm'],source_arm=arm['arm'],view=arm['view'],policy=policy,
                first_tile=arm['first_tile'],tile_count=arm['tile_count'],timer_enabled=arm['timer_enabled'],executable=str(exe),sha256=c.sha(patched),
                functions={n:c.function_summary(v) for n,v in actual.items()},off_policy_device_words_match_existing=identical,
                guard_audit=audits,changes=changes,changed_bytes=changed,all_other_executable_bytes_identical=True,resources_identical=True,ptx_identical=True))
            save()
    assert len(report['variants'])==12
    report['status']='STATIC_PASS_RUNTIME_PENDING';save();print('COMBO_POLICY_12_VARIANTS_STATIC_PASS_NO_GPU',flush=True)
if __name__=='__main__':main()
