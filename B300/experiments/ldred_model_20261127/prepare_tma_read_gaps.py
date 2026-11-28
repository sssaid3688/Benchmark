"""Hold out start-clock issue intervals; no instruction/order changes."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent
dump='/usr/local/cuda-13.0/bin/cuobjdump'
base=json.loads((p/'tma_read_boundary_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
result={}
for gap in (3,7):
    for mode in ('early','wait'):
        original=(p/('tma_read_'+mode)).read_bytes()
        assert hashlib.sha256(original).hexdigest()==base['variants'][mode]['sha256']
        binary=original
        for part in (p/('tma_read_'+mode+'.sass')).read_text().split('Function : ')[1:]:
            name=part.splitlines()[0].strip()
            xs=[(int(m[1],16),m[2].strip(),int(m[3],16),int(m[4],16)) for m in re.finditer(pat,part)]
            info=next(x for x in base['kernels'] if x['name']==name)
            pc=int(info['start'],16)
            old=b''.join(struct.pack('<QQ',lo,hi) for _,_,lo,hi in xs)
            new=[]
            for addr,asm,lo,hi in xs:
                if addr==pc:
                    assert 'SR_CLOCKLO' in asm and ((hi>>41)&15)==1
                    hi=(hi&~(15<<41))|(gap<<41)
                new.append(struct.pack('<QQ',lo,hi))
            assert binary.count(old)==1
            binary=binary.replace(old,b''.join(new))
        diff=[i for i,(a,b) in enumerate(zip(original,binary)) if a!=b]
        assert len(diff)==3 and len(original)==len(binary)
        stem=f'tma_read_gap{gap}_{mode}'
        f=p/stem;f.write_bytes(binary);f.chmod(0o755)
        sass=subprocess.check_output([dump,'--dump-sass',str(f)],text=True)
        (p/(stem+'.sass')).write_text(sass)
        before=[(m[1],m[2].strip(),m[3],m[4]) for m in re.finditer(pat,(p/('tma_read_'+mode+'.sass')).read_text())]
        after=[(m[1],m[2].strip(),m[3],m[4]) for m in re.finditer(pat,sass)]
        changed=[(a,b) for a,b in zip(before,after) if a!=b]
        assert len(before)==len(after) and len(changed)==3
        for a,b in changed:
            assert a[:3]==b[:3] and 'SR_CLOCKLO' in a[1]
            assert int(a[3],16)^int(b[3],16)==((1^gap)<<41)
        result[stem]=dict(sha256=hashlib.sha256(binary).hexdigest(),gap=gap,mode=mode,
                         changed_bytes=len(diff),only_start_clock_stall_changed=True)
    a=(p/f'tma_read_gap{gap}_early').read_bytes();b=(p/f'tma_read_gap{gap}_wait').read_bytes()
    diffs=[x^y for x,y in zip(a,b) if x!=y]
    assert diffs==[16]*3
(p/'tma_read_gaps_audit.json').write_text(json.dumps(result,indent=2))
print('TMA_READ_GAPS_STATIC_PASS',len(result))
