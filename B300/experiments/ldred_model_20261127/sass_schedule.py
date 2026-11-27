#!/usr/bin/env python3
"""Inspect static issue constraints. This is not a dynamic-cycle measurement."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

def read(path):
    s=Path(path).read_text()
    result=[]
    pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
    for m in re.finditer(pat,s):
        pc=int(m[1],16); asm=m[2].strip(); hi=int(m[4],16)
        result.append({'pc':pc,'asm':asm,'stall':(hi>>41)&15,'yield':(hi>>45)&1,
                       'wrbar':(hi>>46)&7,'rdbar':(hi>>49)&7,'wait':(hi>>52)&63})
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('file');p.add_argument('--start',default='0');p.add_argument('--end',default='ffffffff');a=p.parse_args()
    ins=[i for i in read(a.file) if int(a.start,16)<=i['pc']<int(a.end,16)]
    for i in ins:
        print(f"{i['pc']:05x} S{i['stall']:02} W{i['wrbar']} R{i['rdbar']} B{i['wait']:02x} {i['asm']}")
    print(json.dumps({'inst_count':len(ins),'static_stall_sum':sum(i['stall'] for i in ins),
        'counts':dict(Counter(re.sub(r'^@!?[A-Z0-9]+\s+','',i['asm']).split()[0] for i in ins))},indent=2))
