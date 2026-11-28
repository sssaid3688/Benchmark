"""Reuse explicit-manifest checkpoint mechanics without changing runtime code."""
from pathlib import Path
p=Path(__file__).resolve().parent
for kind in ['package','commit','backup']:
    s=(p/f'{kind}_fp8_read_controls.py').read_text()
    s=s.replace('fp8_read_controls','fp8_dispatch_preparation')
    s=s.replace('FP8_SOURCE_REUSE_CONTROLS.md','FP8_SOURCE_SWAP_AND_YIELD.md')
    s=s.replace('378 ordinary configurations and six hardware profiles pass; complete FA bottleneck still unproved',
                'Static preparation verified and raw1-yield hypothesis rejected; new GPU runs still queued')
    s=s.replace('9b757b32c8852e6132ff432a8bd06e3644519eb7','f4e6c43c649f8fa60fa20a2eeb1a012bbb96c34f')
    s=s.replace('Audit FP8 source placement and operand reuse controls','Prepare source-position controls and audit raw yield polarity')
    if kind=='package':
        s=s.replace("'CONTINUATION.md', 'THEORETICAL_CEILING.md'", "'CONTINUATION.md', 'GLOBAL_HANDOFF_AND_MEMORY.md', 'create_fp8_dispatch_checkpoint.py', 'THEORETICAL_CEILING.md'")
    f=p/f'{kind}_fp8_dispatch_preparation.py';assert not f.exists()
    compile(s,str(f),'exec');f.write_text(s,encoding='utf-8',newline='\n')
print('CREATED_THREE_EXPLICIT_MANIFEST_CHECKPOINT_HELPERS')
