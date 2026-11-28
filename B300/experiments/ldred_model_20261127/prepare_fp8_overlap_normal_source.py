"""Keep feedback FP32 values normal via the native conversion merge operand.

No integer feedback operation is needed in the loop when ptxas recognizes
the two-half packing. Native code must be inspected before GPU execution.
"""
from pathlib import Path
p=Path(__file__).resolve().parent;s=(p/'fp8_overlap_probe.cu').read_text()
old=''' if constexpr(O==3){uint16_t packed;
  asm volatile("cvt.rn.satfinite.e4m3x2.f32 %0,%1,%2;":"=h"(packed):"f"(a.f.x),"f"(a.f.y));
  b.f.x=__uint_as_float(uint32_t(packed));}'''
new=''' if constexpr(O==3){uint32_t packed;
  asm volatile("{.reg .b16 p,lo,hi;mov.b32 {lo,hi},%2;"
               "cvt.rn.satfinite.e4m3x2.f32 p,%1,%2;mov.b32 %0,{p,lo};}"
               :"=r"(packed):"f"(a.f.x),"f"(a.f.y));
  b.f.x=__uint_as_float(packed);}'''
assert s.count(old)==1;s=s.replace(old,new)
old='if(op==3){uint32_t v=encode(float(j+2));memcpy(&expected[op][j].f.x,&v,4);}'
new='''if(op==3){uint32_t y;memcpy(&y,&expected[op][j].f.y,4);y|=0x3f00;memcpy(&expected[op][j].f.y,&y,4);
     for(int z=0;z<iterations*16;z++){uint32_t before,v;
      memcpy(&before,&expected[op][j].f.x,4);
      v=((y&65535)<<16)|(unsigned(encode(expected[op][j].f.x))<<8)|encode(expected[op][j].f.y);
      memcpy(&expected[op][j].f.x,&v,4);if(before==v)break;}}'''
assert s.count(old)==1;s=s.replace(old,new)
old='int g=t/128;Bits want;want.f=make_float2(j+1,j+2);'
new=old+'if(g==0){uint32_t y;memcpy(&y,&want.f.y,4);y|=0x3f00;memcpy(&want.f.y,&y,4);}'
assert s.count(old)==1;s=s.replace(old,new)
old='x.f=make_float2(j+1,j+2);h[t*8+j]=x.u;'
new='x.f=make_float2(j+1,j+2);if(t<128){uint32_t y;memcpy(&y,&x.f.y,4);y|=0x3f00;memcpy(&x.f.y,&y,4);}h[t*8+j]=x.u;'
assert s.count(old)==1;s=s.replace(old,new)
old='(g<2&&(mask&(1<<g))&&(g==0?A:B)==3)?value.u!=want.u:'
new='(g>=2||!(mask&(1<<g))||(g==0?A:B)==3)?value.u!=want.u:'
assert s.count(old)==1;s=s.replace(old,new)
s=s.replace('// Packed CVT output bits feed the next conversion without integer feedback.',
'''// Normal FP32 feedback: y low bits=0x3f00 merge into the upper output half.
// All CVT and inactive outputs checked bit-for-bit; no integer loop feedback.''')
(p/'fp8_overlap_normal.cu').write_text(s,newline='\n')
print('FP8_OVERLAP_NORMAL_SOURCE_READY; native audit required')
