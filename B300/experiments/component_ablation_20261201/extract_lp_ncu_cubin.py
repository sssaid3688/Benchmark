"""Extract the bounded native CUDA ELF embedded in an existing NCU report.

Pure CPU/file I/O. No profiler invocation, CUDA calls, JIT, or GPU work.
"""
import argparse
import json
from pathlib import Path
import struct
from prepare_recompiled_corr_policy import sha


def extract(raw):
    candidates=[];position=0
    while True:
        start=raw.find(b'\x7fELF',position)
        if start<0:break
        position=start+4
        h=struct.unpack_from('<16sHHIQQQIHHHHHH',raw,start)
        if h[0][4:6]!=b'\x02\x01' or h[2]!=190:continue
        assert h[8]==64 and h[11]==64 and h[12]>0
        sections=[struct.unpack_from('<IIQQQQIIQQ',raw,start+h[6]+i*h[11]) for i in range(h[12])]
        end=max([h[8],h[6]+h[11]*h[12],h[5]+h[9]*h[10]]+
            [s[4]+s[5] for s in sections if s[1]!=8])
        assert start+end<=len(raw)
        names=sections[h[13]];strtab=raw[start+names[4]:start+names[4]+names[5]]
        text=[]
        for s in sections:
            name=strtab[s[0]:].split(b'\x00',1)[0].decode()
            if name.startswith('.text.'):
                words=raw[start+s[4]:start+s[4]+s[5]]
                text.append(dict(section=name,offset=s[4],bytes=s[5],sha256=sha(words)))
        assert text
        candidates.append((raw[start:start+end],dict(report_offset=start,elf_extent=end,
            elf_class=64,little_endian=True,machine=190,text_sections=text,
            extent_definition='Maximum referenced ELF header/program table/section table/non-NOBITS section extent; no surrounding NCU protobuf copied')))
    assert len(candidates)==1,'Require one unambiguous native CUDA ELF'
    return candidates[0]


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True)
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--write',action='store_true');a=p.parse_args()
    raw=a.report.read_bytes();cubin,evidence=extract(raw)
    evidence.update(status='EXTRACTED_NATIVE_ELF_CPU_ONLY',report_sha256=sha(raw),cubin_sha256=sha(cubin),GPU_launches=0)
    if a.write:
        assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
        (a.out_dir/'baseline.cubin').write_bytes(cubin)
        (a.out_dir/'extraction.json').write_text(json.dumps(evidence,indent=2)+'\n')
    print(json.dumps(evidence,indent=2))


if __name__=='__main__':main()
