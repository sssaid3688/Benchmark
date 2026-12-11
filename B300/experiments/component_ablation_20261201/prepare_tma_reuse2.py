"""Prepare a distinct, runtime-matched B reuse control; never edit parent evidence."""
from pathlib import Path
import difflib,hashlib,json
P=Path(__file__).resolve().parent;src=P/'lp_1cta_tma_sf32_cpu_v1';out=P/'lp_1cta_tma_reuse_cpu_v1'
assert not out.exists();out.mkdir()
def replace(s,old,new,n=1):
    assert s.count(old)==n,(old,s.count(old));return s.replace(old,new)
s=(src/'tma_supply.cu').read_text(encoding='utf-8');original=s
s=replace(s,'int groups,int pool,int pattern,int use_tma){','int groups,int pool,int pattern,int use_tma,int reuse){')
s=replace(s,'for(int c=0;c<128;c++)SM100','for(int c=0;c<256;c++)SM100')
s=replace(s,'       SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(sfa_desc,dst+320);',
'''       #pragma unroll 1
       for(int q=0;q<reuse;q++){
       uint32_t mdst=dst+q*128;
       SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(sfa_desc,dst+320);''')
s=replace(s,'::"r"(dst),','::"r"(mdst),',2)
s=replace(s,'       uint32_t barptr=cast_smem_ptr_to_uint(empty+s);','       } // Both accumulators consume the same B before stage release.\n       uint32_t barptr=cast_smem_ptr_to_uint(empty+s);')
s=replace(s,'for(int col=0;col<128;col++){uint32_t v;', 'for(int q=0;q<2;q++)for(int col=0;col<128;col++){uint32_t v;')
s=replace(s,'::copy(row+col,v);','::copy(row+q*128+col,v);')
s=replace(s,'output[(blockIdx.x*128+tid)*128+col]','output[((blockIdx.x*2+q)*128+tid)*128+col]')
s=replace(s,'int groups,int use_tma,bool profile){','int groups,int use_tma,int reuse,bool profile){')
s=replace(s,'size_t(grid)*128*128','size_t(grid)*2*128*128',2)
s=replace(s,'src.pattern,use_tma);','src.pattern,use_tma,reuse);')
s=replace(s,'values[i]!=expected[i%(128*128)]','values[i]!=(((i/(128*128))%2<reuse)?expected[i%(128*128)]:0.0f)')
s=replace(s,'\"ts\\\":%d,', '\"reuse\\\":%d,\\\"ts\\\":%d,')
s=replace(s,'TS,Stages,use_tma,grid,MATCHED_SMEM,groups,src.pool,src.pattern,rep-10', 'reuse,TS,Stages,use_tma,grid,MATCHED_SMEM,groups,src.pool,src.pattern,rep-10')
s=replace(s,'int groups,int mode,bool profile){','int groups,int mode,int reuse,bool profile){')
s=replace(s,'(s,groups,mode,profile)','(s,groups,mode,reuse,profile)',2)
s=replace(s,'for(int mode:{0,1})dispatch(src,ts,stages,19,mode,false);','for(int mode:{0,1})for(int reuse:{1,2})dispatch(src,ts,stages,19,mode,reuse,false);')
s=replace(s,'for(int groups:{256,1024,4096})dispatch(src,ts,stages,groups,mode,false);','for(int reuse:{1,2})for(int groups:{256,1024,4096})dispatch(src,ts,stages,groups,mode,reuse,false);')
s=replace(s,'if(argc!=9)','if(argc!=10)')
s=replace(s,'pool pattern tma profile','pool pattern tma reuse profile')
s=replace(s,'profile=atoi(argv[8])','reuse=atoi(argv[8]),profile=atoi(argv[9])')
s=replace(s,'||(profile!=0&&profile!=1)', '||(reuse!=1&&reuse!=2)||(profile!=0&&profile!=1)')
s=replace(s,'dispatch(src,ts,stages,groups,mode,profile);','dispatch(src,ts,stages,groups,mode,reuse,profile);')
(out/'tma_supply.cu').write_text(s,encoding='utf-8')
(out/'source.patch').write_text(''.join(difflib.unified_diff(original.splitlines(True),s.splitlines(True),fromfile=src.name+'/tma_supply.cu',tofile=out.name+'/tma_supply.cu')),encoding='utf-8')
for name in ('build.py','resident_gap.py','review_observation.py'):(out/name).write_bytes((src/name).read_bytes())
s=(src/'audit.py').read_text();s=replace(s,"res.count('STACK:0')==res.count('LOCAL:0')==res.count('REG:56')==6","res.count('STACK:0')==res.count('LOCAL:0')==6")
(out/'audit.py').write_text(s)
s=(src/'run.py').read_text();s=replace(s,"p.add_argument('--tma'","p.add_argument('--reuse',type=int,choices=[1,2],default=2);p.add_argument('--tma'")
s=replace(s,"str(a.tma),'1'","str(a.tma),str(a.reuse),'1'")
s=replace(s,"'smoke':192,'matrix':360","'smoke':384,'matrix':720")
(out/'run.py').write_text(s)
s=(src/'counter.py').read_text();s=replace(s,"p.add_argument('--pool'","p.add_argument('--reuse',type=int,choices=[1,2],required=True);p.add_argument('--pool'")
s=replace(s,"str(a.tma),'1'","str(a.tma),str(a.reuse),'1'")
s=replace(s,"4*groups*grid,SF:8*groups*grid,MA:(0 if a.ts else 128*groups*grid),MB:128*groups*grid,","4*groups*grid*a.reuse,SF:8*groups*grid*a.reuse,MA:(0 if a.ts else 128*groups*grid*a.reuse),MB:128*groups*grid*a.reuse,")
s=replace(s,'OPS:2*128**3*groups*grid,','OPS:2*128**3*groups*grid*a.reuse,')
s=replace(s,"S2_iiii'","S2_iiiii'")
s=replace(s,"rows[0]['tma'])==(a.ts,a.stages,a.pool,a.tma)","rows[0]['tma'],rows[0]['reuse'])==(a.ts,a.stages,a.pool,a.tma,a.reuse)")
(out/'counter.py').write_text(s)
(out/'DESIGN.md').write_text('''# 匹配 B tile 复用两次的供数对照

同一个六函数集合内runtime reuse=1/2。两份独立128×128累加器占TMEM 0..127和128..255；A值相同，B/SF由每个stage供应一次。reuse=2时每个B供两组K128 MMA，两组分别更新不同累加器；两份结果全部输出并逐元素验证。每组依然两次SF复制，只有第二组完成才释放stage；full/empty协议、TMA载荷和stage数固定。

reuse=1的第二份输出为零，同样初始化和输出。循环内新增runtime重复循环，单次和双次使用同一函数，寄存器和非目标资源分配共用。不能把新reuse=1与父版当固定机器码配对。四条静态MMA由runtime循环执行，需动态确认reuse=2 MMA/SF恰好翻倍而TMA不变。

这只匹配LP两个Q块对同一B的复用次数，仍是独立同类SS或TS微基准，没有完整FA的QK→P→PV和O依赖。A值相同但两份结果独立可观测，避免结果删除；不声称完整FA新性能。10次预热、2次正式、grid1/148，host/launch不在内部clock64计时内。
''',encoding='utf-8')
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
(out/'PREPARATION.json').write_text(json.dumps(dict(parent=src.name,parent_source_sha256=sha(src/'tma_supply.cu'),source_sha256=sha(out/'tma_supply.cu'),prepare_sha256=sha(Path(__file__))),indent=2)+'\n')
print(out)
