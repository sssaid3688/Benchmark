"""CPU-only exact continuation after the recorded TMA static-count mismatch."""
import json,re,shutil,subprocess
from pathlib import Path
import prepare_combo_timeline as b
import prepare_allhw_exp as c
from prepare_softmax_bypass import role_counts
P=Path(__file__).resolve().parent

def loader_audit(xs):
    loads=[x for x in xs if x['asm'].startswith('UTMALDG')]
    loops=[]
    for x in xs:
        m=re.fullmatch(r'BRA.U (UP\d+), (0x[0-9a-f]+)',x['asm'])
        if not m:continue
        first=int(m[2],16)
        if first>=x['pc']:continue
        body=xs[first//16:x['pc']//16+1]
        ls=[z for z in body if z['asm'].startswith('UTMALDG')]
        if not ls:continue
        assert len(ls) in (4,16)
        assert sum('.MULTICAST.' in z['asm'] for z in ls)==len(ls)//2
        assert all('.4D.' in z['asm'] for z in ls)
        tail=body[-20:]
        increment=4 if len(ls)==16 else 1
        assert any(re.fullmatch(r'UIADD3 (UR\d+), UPT, UPT, \1, 0x'+str(increment)+r', URZ',z['asm']) for z in tail)
        assert any(z['asm'].startswith('UISETP.NE.AND '+m[1]) and (', URZ, UPT' in z['asm'] or ', -0x1, UPT' in z['asm']) for z in tail)
        loops.append(dict(first=first,last=x['pc'],copies=increment,loads=ls,counter_tail=tail))
    assert sorted(len(x['loads']) for x in loops) in ([4],[4,16])
    covered={z['pc'] for x in loops for z in x['loads']}
    pro=[x for x in loads if x['pc'] not in covered]
    assert len(pro)==6 and max(x['pc'] for x in pro)<min(x['first'] for x in loops)
    assert sum('.5D.' in x['asm'] for x in pro)==1
    assert sum('.MULTICAST.' in x['asm'] for x in pro)==2
    return dict(static_loads=len(loads),loop_copies=[x['copies'] for x in loops],loops=loops,prologue=pro,
        dynamic_load_model='6 + 4*(N-1) = 4*N+2; original source starts k_index=1 and reaches N',
        interpretation='Timer instrumentation prevents original 4-way automatic loop unrolling; not a native scheduling replica')

def main():
    oldout=P/'combo_timeline_build';work=Path('/tmp/b300_fa_combo_timeline_20261201');out=P/'combo_timeline_build_resumed_v2'
    assert not out.exists();out.mkdir()
    failed=json.loads((oldout/'build_manifest.json').read_text())
    assert failed['status']=='COMPILING_CPU_ONLY'
    assert [x['arm'] for x in failed['arms']]==['native_publication_control_off','native_publication_control_early']
    prior_path=P/'softmax_bypass_build/build_manifest.json';prior=json.loads(prior_path.read_text())
    assert c.sha(prior_path.read_bytes())==failed['parent_manifest_sha256']
    source=Path(next(x for x in prior['arms'] if x['arm']=='softmax_oneadd')['executable']).parent/'src'
    original={name:(source/name).read_text() for name in (b.MAIN,b.LOAD,b.tl.HOST_NAME)}
    generated={f:b.overlay(original,f) for f in (8,128)}
    report=dict(status='RESUMING_CPU_ONLY',GPU_launches=0,prior_failed_manifest_sha256=c.sha((oldout/'build_manifest.json').read_bytes()),schema=failed['schema'],arms=[])
    def save():c.write_json(out/'build_manifest.json',report)
    save()
    for rec in prior['arms']:
        if rec['arm'] not in ('native_publication_control','softmax_oneadd'):continue
        oldwork=Path(rec['executable']).parent
        parent_sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',rec['executable']],text=True)
        parent=c.sass_sections(parent_sass)
        assert all(c.function_summary(xs)['text_sha256']==rec['functions'][n]['text_sha256'] for n,xs in parent.items())
        for view,first,enabled in [('off',8,False),('early',8,True),('late',128,True)]:
            key=rec['arm']+'_'+view;private=work/key;existing=key in ('native_publication_control_off','native_publication_control_early')
            if existing:
                assert private.exists()
                assert all((private/'src'/n).read_text()==text for n,text in generated[first].items())
            else:
                assert not private.exists();private.mkdir();shutil.copytree(oldwork/'src',private/'src')
                for n,text in generated[first].items():(private/'src'/n).write_text(text)
                for entry in prior['include_response_files']:
                    path=Path(entry['isolated']);assert c.sha(path.read_bytes())==entry['isolated_sha256']
                    (private/path.relative_to(oldwork)).write_text(path.read_text().replace(str(oldwork),str(private)))
            commands={label:[x.replace(str(oldwork),str(private)) for x in rec[label+'_command']] for label in ('compile','link')}
            if enabled:commands['compile'].insert(1,'-DMXFP8_TIMELINE_PROBE')
            if not existing:
                for label,cmd in commands.items():
                    print('CPU_ONLY',key,label,flush=True);c.run_logged(cmd,Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8'),out/(key+'.'+label+'.log'))
            exe=private/Path(rec['executable']).name
            sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(exe)],text=True)
            (out/(key+'.sass')).write_text(sass);actual=c.sass_sections(sass);assert set(actual)==set(parent)
            same=all(c.device_words(actual[n])==c.device_words(parent[n]) for n in parent)
            if not enabled:assert same
            audits={}
            for n,xs in actual.items():
                if 'Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8' not in n:continue
                pc,nc=role_counts(parent[n]),role_counts(xs)
                for f in ('QK_MMA','PV_MMA','scale_UTCCP','TMA_output_store','all_MMA','LDRED'):assert pc[f]==nc[f],(key,n,f)
                selected='VariableLength' not in n and ('NoMask' in n or 'ResidualMask' in n)
                audits[n]=dict(parent_counts=pc,counts=nc,regular_runtime_scope=selected)
                if selected:audits[n].update(parent_loader=loader_audit(parent[n]),loader=loader_audit(xs))
            (out/(key+'.resources')).write_bytes(subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(exe)]))
            report['arms'].append(dict(arm=key,parent_arm=rec['arm'],view=view,first_tile=first,tile_count=16,timer_enabled=enabled,executable=str(exe),sha256=c.sha(exe.read_bytes()),all_device_words_identical_to_parent=same,
                recovered_existing_binary=existing,commands=commands,functions={n:c.function_summary(xs) for n,xs in actual.items()},role_audit=audits))
            save()
    report['status']='COMPILED_TIMER_OFF_WORDS_IDENTICAL_INSTRUMENTED_GUARD_AUDIT_PENDING';save()
    print('COMPILED_SIX_PARENTS_CPU_ONLY',flush=True)
if __name__=='__main__':main()
