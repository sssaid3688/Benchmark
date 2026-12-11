"""Remove runtime inner-loop bookkeeping in a separate matched control."""
from pathlib import Path
import difflib,hashlib,json
P=Path(__file__).resolve().parent;src=P/'lp_1cta_tma_reuse_cpu_v1';out=P/'lp_1cta_tma_reuse_unroll_v1'
assert not out.exists();out.mkdir()
s=(src/'tma_supply.cu').read_text(encoding='utf-8');old=s
before='       #pragma unroll 1\n       for(int q=0;q<reuse;q++){'
assert s.count(before)==1
s=s.replace(before,'       #pragma unroll\n       for(int q=0;q<2;q++){\n       if(q<reuse){')
before='       } // Both accumulators consume the same B before stage release.'
assert s.count(before)==1;s=s.replace(before,'       }} // Both accumulators consume the same B before stage release.')
(out/'tma_supply.cu').write_text(s,encoding='utf-8')
(out/'source.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),fromfile=src.name+'/tma_supply.cu',tofile=out.name+'/tma_supply.cu')),encoding='utf-8')
for name in ('build.py','resident_gap.py','review_observation.py','run.py','counter.py','counter_suite.py'):(out/name).write_bytes((src/name).read_bytes())
s=(src/'audit.py').read_text();s=s.replace("allcounts['UTCQMMA']==4","allcounts['UTCQMMA']==8").replace("allcounts['UTCCP.T.S.4x32dp128bit']==2","allcounts['UTCCP.T.S.4x32dp128bit']==4")
s=s.replace("('UTCQMMA',4),('UTCCP.T.S.4x32dp128bit',2)","('UTCQMMA',8),('UTCCP.T.S.4x32dp128bit',4)")
(out/'audit.py').write_text(s)
(out/'DESIGN.md').write_text((src/'DESIGN.md').read_text(encoding='utf-8')+'''
追加对照：父版runtime内层q循环引入显著SS常驻控制开销，不能拿其358 cycles称硬件服务下限。本版将q=0/1展开，使用同一runtime reuse条件控制第二份MMA；两臂共用机器码。静态8条MMA/4次SF拷贝，动态reuse1/2保持4/8条MMA、2/4次SF拷贝，TMA相同。父版原始结果全部保留，不与本版跨二进制宣称固定排程配对。
''',encoding='utf-8')
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
(out/'PREPARATION.json').write_text(json.dumps(dict(parent=src.name,parent_source_sha256=sha(src/'tma_supply.cu'),source_sha256=sha(out/'tma_supply.cu'),prepare_sha256=sha(Path(__file__))),indent=2)+'\n')
print(out)
