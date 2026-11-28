"""Extend the existing audited overlap protocol with helper-free CVT chains.

Pure CVT reinterprets packed output bits as next float input. It converges to
a subnormal bit pattern, checked exactly. Static native counts must prove the
work remains; no inference until the compiler-produced loop is inspected.
"""
from pathlib import Path
p=Path(__file__).resolve().parent
s=(p/'port_overlap_probe.cu').read_text()
s=s.replace('port_overlap','fp8_overlap')
s=s.replace('_Z12fp8_overlap','_Z11fp8_overlap')
s=s.replace('// Pairwise overlap, same binary/runtime group mask. One warp/group/SMSP.',
'''// FP8 conversion resource overlap. Same binary and runtime group mask.
// Packed CVT output bits feed the next conversion without integer feedback.
// All target instruction counts must survive native-code audit.''')
anchor=' return b.u;'
assert s.count(anchor)==1
s=s.replace(anchor,''' if constexpr(O==3){uint16_t packed;
  asm volatile("cvt.rn.satfinite.e4m3x2.f32 %0,%1,%2;":"=h"(packed):"f"(a.f.x),"f"(a.f.y));
  b.f.x=__uint_as_float(uint32_t(packed));}
 return b.u;''')
anchor='union Bits{uint64_t u;float2 f;};'
s=s.replace(anchor,anchor+'''
static uint8_t encode(float f){
 unsigned sign=std::signbit(f)?128:0,code=0;double best=1e300,a=std::fabs(double(f));
 for(unsigned c=0;c<127;c++){unsigned e=c>>3,m=c&7;
  double v=e?std::ldexp(1.0+m/8.0,int(e)-7):std::ldexp(double(m),-9),d=std::fabs(v-a);
  if(d<best||(d==best&&!(c&1))){best=d;code=c;}}
 return uint8_t(sign|code);
}
''')
s=s.replace('Bits expected[3][8]','Bits expected[4][8]').replace('op<3','op<4')
s=s.replace('if(op==1){expected', 'if(op==3){uint32_t v=encode(float(j+2));memcpy(&expected[op][j].f.x,&v,4);}\n    if(op==1){expected')
s=s.replace('#include <cstdlib>','#include <cstdlib>\n#include <cstring>')
s=s.replace('rep<5','rep<20').replace('if(rep>=2)','if(rep>=10)').replace('(unsigned long long)spans[1]','(unsigned long long)spans[5]')
anchor='if(!std::isfinite(value.f.x)||!std::isfinite(value.f.y)||err>1e-6f)'
assert s.count(anchor)==1
s=s.replace(anchor,'if((g<2&&(mask&(1<<g))&&(g==0?A:B)==3)?value.u!=want.u:(!std::isfinite(value.f.x)||!std::isfinite(value.f.y)||err>1e-6f))')
s=s.replace('run<0,1>(in,out,clocks);run<0,2>(in,out,clocks);run<1,2>(in,out,clocks);',
    'run<3,0>(in,out,clocks);run<3,1>(in,out,clocks);run<3,2>(in,out,clocks);')
assert s.count('run<3,')==3
assert '_Z11fp8_overlap' in s
(p/'fp8_overlap_probe.cu').write_text(s,newline='\n')
print('FP8_OVERLAP_SOURCE_READY; requires static and numerical validation')
