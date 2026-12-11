"""A separate matched SF-copy destination control; preserve earlier evidence."""
from pathlib import Path
import json,hashlib
P=Path(__file__).resolve().parent;s=P/'lp_1cta_sf_cpu_v1';d=P/'lp_1cta_sf_destination_v1'
assert not d.exists();d.mkdir()
code=(s/'mma_supply.cu').read_text()
code=code.replace('// Runtime SF mode: 0 resident, 1 refresh constant, 2 alternating refresh validation.','// SF modes: 0 resident, 1 live refresh, 2 alternating-live check, 3 scratch refresh.')
code=code.replace('::copy(selected,dst+320);','::copy(selected,dst+320+(sf_mode==3 ? 32 : 0));').replace('::copy(selected,dst+336);','::copy(selected,dst+336+(sf_mode==3 ? 32 : 0));')
old='   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");\n }\n __syncthreads();if(warp==12)'
new='''   if(sf_mode==3){
     for(int side=0;side<2;side++)for(int col=0;col<4;col++){
       uint32_t value;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+352+side*16+col,value);
       cutlass::arch::fence_view_async_tmem_load();
       if(value!=scale_byte*0x01010101u)output[(blockIdx.x*128+tid)*128]=__uint_as_float(0x7fc00000u);
     }
   }
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");
 }
 __syncthreads();if(warp==12)'''
assert code.count(old)==1;code=code.replace(old,new)
code=code.replace('mode<(smoke?3:2)','mode<4').replace('     }else{\n       for(int batch:','     }else{\n       if(mode==2)continue;\n       for(int batch:').replace('mode>2)','mode>3)')
(d/'mma_supply.cu').write_text(code)
for n in ('build.py','resident_gap.py','audit.py'):(d/n).write_bytes((s/n).read_bytes())
r=(s/'run.py').read_text().replace("choices=[0,1],default=0);a=ap.parse_args()","choices=[0,1,3],default=0);a=ap.parse_args()")
r=r.replace("expected=288 if a.phase=='smoke' else 384","expected=384 if a.phase=='smoke' else 576")
(d/'run.py').write_text(r)
(d/'PREPARATION.json').write_text(json.dumps(dict(parent_source_sha256=hashlib.sha256((s/'mma_supply.cu').read_bytes()).hexdigest(),
    source_sha256=hashlib.sha256((d/'mma_supply.cu').read_bytes()).hexdigest(),modes={'0':'Resident','1':'Live SF destinations','2':'Alternating live correctness check','3':'Same copy to scratch; verify final scratch words outside timing'}),indent=2)+'\n')
(d/'DESIGN.md').write_text('''# SF复制目的地址对照

上一轮SF刷新使SS大批量斜率从256升到约284 cycles，TS斜率仍约256。下一步同一函数机器码中比较mode1 live与mode3 scratch：每组同样两次4x32dp128bit复制、同样源SMEM、同样MMA与同步，仅改变复制目的TMEM是否被紧随的MMA读取。

live为320..323及336..339；scratch为352..355及368..371，避开accumulator0..127、live SF和TS A384..415。scratch最终每个word在计时结束且commit完成后全部检查。mode0作为新二进制的无复制对照；mode2交替scale仅为精度检查。每个SS/TS三种性能模式共用二进制，不能拿之前版本的mode0替代本版对照。

这仍是独立微基准，不能当作完整FA速度或证明整个SMEM端口饱和。若scratch斜率恢复而live不恢复，证据倾向SF发布/消费依赖而非复制流量自身；若二者都保留开销，继续查共享资源竞争。保留实际结果，不预设结论。
''')
print(d)
