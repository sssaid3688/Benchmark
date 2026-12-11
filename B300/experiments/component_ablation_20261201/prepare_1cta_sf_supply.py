"""Create a separate runtime-controlled SF-copy experiment; never edit its parent."""
from pathlib import Path
import hashlib
import json
P=Path(__file__).resolve().parent;src=P/'lp_1cta_supply_cpu_v1';dst=P/'lp_1cta_sf_cpu_v1'
assert not dst.exists();dst.mkdir()
s=(src/'mma_supply.cu').read_text()
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
once('// Independent 1-CTA MXFP8 M128/N128/K128 SS/TS service experiment.','// Runtime SF mode: 0 resident, 1 refresh constant, 2 alternating refresh validation.\n// All modes of each SS/TS path use the same kernel machine code.')
once('constexpr int BAR_OFFSET=(A_BYTES+B_BYTES+15)/16*16;','constexpr int SF_OFFSET=A_BYTES+B_BYTES, SF_BANK_BYTES=512;\nconstexpr int BAR_OFFSET=(SF_OFFSET+2*SF_BANK_BYTES+15)/16*16;')
once('int iterations,int batch,int pattern,unsigned scale_byte){','int iterations,int batch,int pattern,unsigned scale_byte,int sf_mode){')
once(' if(tid==384){',' for(int i=tid;i<2*SF_BANK_BYTES;i+=blockDim.x)storage[SF_OFFSET+i]=scale_byte+i/SF_BANK_BYTES;\n if(tid==384){')
once('   if(elect_one_sync()){','   auto sf_tensor=make_tensor(make_smem_ptr(storage+SF_OFFSET),Layout<Shape<_32,_16>,Stride<_16,_1>>{});\n   uint64_t sf_desc=UMMA::make_umma_desc<UMMA::Major::K>(sf_tensor);\n   if(elect_one_sync()){')
once('       for(int bi=0;bi<batch;bi++){','       for(int bi=0;bi<batch;bi++){\n         if(sf_mode){\n           uint64_t selected=sf_desc+uint64_t(sf_mode==2 ? (bi&1)*(SF_BANK_BYTES/16) : 0);\n           SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(selected,*tb+320);\n           SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(selected,*tb+336);\n         }')
# Do not allow a shared tb reload inside the target interval: use cached dst.
s=s.replace('::copy(selected,*tb+320);','::copy(selected,dst+320);').replace('::copy(selected,*tb+336);','::copy(selected,dst+336);')
once('     }}\n     asm volatile','     }descriptors[20]=sf_desc;descriptors[21]=sf_desc+SF_BANK_BYTES/16;}\n     asm volatile')
once('unsigned sf,bool profile){','unsigned sf,bool profile,int sf_mode){')
once('ck(cudaMalloc(&descs,20*8));','ck(cudaMalloc(&descs,22*8));')
once('clocks(grid),desc(20);','clocks(grid),desc(22);')
once('float(dot*iterations*batch)*(sf==127?1.0f:4.0f);','float(dot*iterations*(sf_mode==2 ? (batch+1)/2+4*(batch/2) : batch))*(sf==127?1.0f:4.0f);')
once('(output,ticks,ids,descs,iterations,batch,pattern,sf);','(output,ticks,ids,descs,iterations,batch,pattern,sf,sf_mode);')
once('desc.data(),descs,160','desc.data(),descs,176')
once('printf("{\\\"ts\\\":%d,','printf("{\\\"sf_mode\\\":%d,\\\"ts\\\":%d,')
once('TS,grid,smem,iterations,batch,pattern,sf,rep-10,unique.size());','sf_mode,TS,grid,smem,iterations,batch,pattern,sf,rep-10,unique.size());')
once('for(int i=0;i<20;i++)printf','for(int i=0;i<22;i++)printf')
once('for(int ts:{0,1})for(int grid:{1,148})for(int smem:{MIN_SMEM,190464}){','for(int ts:{0,1})for(int grid:{1,148})for(int smem:{MIN_SMEM,190464})for(int mode=0;mode<(smoke?3:2);mode++){')
s=s.replace('pattern,sf,false);','pattern,sf,false,mode);').replace('1,127,false);','1,127,false,mode);')
once('if(argc!=9)','if(argc!=10)')
once('sf_byte profile\\n','sf_byte profile sf_mode\\n')
once('profile=atoi(argv[8]);','profile=atoi(argv[8]),mode=atoi(argv[9]);')
once('||(profile!=0&&profile!=1))','||(profile!=0&&profile!=1)||mode<0||mode>2)')
s=s.replace('pattern,sf,profile);','pattern,sf,profile,mode);')
(dst/'mma_supply.cu').write_text(s)
for n in ('build.py','resident_gap.py'):(dst/n).write_bytes((src/n).read_bytes())
(dst/'PREPARATION.json').write_text(json.dumps(dict(parent_source_sha256=hashlib.sha256((src/'mma_supply.cu').read_bytes()).hexdigest(),
    generated_source_sha256=hashlib.sha256((dst/'mma_supply.cu').read_bytes()).hexdigest(),
    modes={'0':'Pre-resident scale','1':'Two 4x32dp128bit SF copies before each K128 group','2':'Same copies, alternating input scale between adjacent groups; correctness-only'}),indent=2)+'\n')
(dst/'DESIGN.md').write_text('''# 单 CTA scale 供给对照

从已通过精度与SASS核验的单CTA MMA基准派生，单独目录。每个SS/TS的三个模式共用同一函数机器码，通过runtime sf_mode选择是否执行两次4x32dp128bit UTCCP；这是原LP实际采用的规格，每组读1024B scale SMEM。其他MMA、提交/完成等待、初始化、输出检查、资源配置和timing区间共同保留。

mode0常驻scale，mode1每K128组刷新相同scale，用于性能；mode2在相邻组交替两个非零scale，用于验证复制与复用顺序。它们都只测同一个数据tile的循环，不是完整FA。正式2次、预热10次；所有输出与host逐元素精确比较。最终dynamic counter需证明mode1多出的UTCCP及SMEM流量，而MMA ops保持。

SF SMEM两份各512B，dst为TMEM320..323与336..339，互不与accumulator0..127或TS A384..415重叠。发出copy和MMA的是同一warp同一thread，遵循tcgen05.cp→mma以及mma的A/metadata读取→cp写入配对顺序；SMEM初始化经fence.proxy.async和CTA同步后仅被读取。源SF随组交替的正确性门用于暴露覆写/读取顺序错误。

官方依据：PTX ISA §9.7.18.6.2（https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#tcgen05-memory-consistency-model）。不添加额外copy完成wait来人为串行化原本可流水的路径。

状态：CPU准备。尚未发射或获得结果。
''')
print(dst)
