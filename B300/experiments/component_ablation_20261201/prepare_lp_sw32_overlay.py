"""Create independently hashed hw32/sw32 source packages; CPU and file I/O only."""
import argparse
import ast
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

COMMIT='eea62182ac265dfa264edd5fcc8264d31271124d'
KERNEL='cute/flash_fwd_sm100.py'
PINNED={KERNEL:'13a0d60b47a5a21743f3a536d9cfb9d4c5afa01ac7b99cb0b65efce9822565ed',
    'cute/interface.py':'5c9cee62ebded611151dc1315e13144c64cd20e628e2c117bc34e7e14372b3ef',
    'cute/mxfp8.py':'1716eba8743bbda4407eb28b2a64a4a1392570bf1c06ca4a6efe7ee79c2d2574',
    'cute/softmax.py':'db34a04b3122587fc0e680a5da3247b8d1c1e517886f41d9ee3d2aa723c990b3'}
OLD='''        if const_expr(
            self.blockscaled
            and self.is_sm103
            and self.m_block_size == 128
            and self.score_mod is None
            and self.mask_mod is None
        ):
            tmem_load_red_atom = cute.make_copy_atom('''
NEW=OLD.replace('            self.blockscaled\n','            False  # Independent sw32 control: ordinary score loads + software max.\n            and self.blockscaled\n')
def sha(data): return hashlib.sha256(data).hexdigest()
def save(path,data):path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')

def validate(root):
    m=json.loads((root/'manifest.json').read_text())
    assert m['status']=='CPU_SOURCE_OVERLAY_READY_RUNTIME_PENDING'
    for arm in ('hw32','sw32'):
        base=root/arm/'lp_fa4'
        actual={p.relative_to(base).as_posix():sha(p.read_bytes()) for p in base.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
        assert actual==m['arms'][arm]['files']
    hw=(root/'hw32/lp_fa4'/KERNEL).read_bytes();sw=(root/'sw32/lp_fa4'/KERNEL).read_bytes()
    assert hw.count(OLD.encode())==1 and sw==hw.replace(OLD.encode(),NEW.encode())
    assert hw.count(b'self.is_sm103')==sw.count(b'self.is_sm103')
    assert [k for k in m['arms']['hw32']['files'] if m['arms']['hw32']['files'][k]!=m['arms']['sw32']['files'][k]]==[KERNEL]
    return m

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo',type=Path,default=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201'))
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--write',action='store_true');p.add_argument('--check-only',action='store_true');a=p.parse_args()
    if a.check_only:
        m=validate(a.out_dir);print(json.dumps(dict(status='CPU_OVERLAY_HASHES_VERIFIED',arms={k:v['kernel_sha256'] for k,v in m['arms'].items()},GPU_launches=0),indent=2));return
    if not a.write: print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',arms=['hw32','sw32'],only_changed_source=KERNEL,is_sm103_preserved=True),indent=2));return
    assert not a.out_dir.exists()
    assert subprocess.check_output(['git','-C',str(a.repo),'rev-parse','HEAD'],text=True).strip()==COMMIT
    src=a.repo/'lp_fa4/src/lp_fa4'
    for name,expected in PINNED.items():assert sha((src/name).read_bytes())==expected,name
    original=(src/KERNEL).read_bytes();assert original.count(OLD.encode())==1
    changed=original.replace(OLD.encode(),NEW.encode());ast.parse(changed)
    a.out_dir.mkdir(parents=True)
    record=dict(status='CPU_SOURCE_OVERLAY_READY_RUNTIME_PENDING',source_commit=COMMIT,source_package=str(src.resolve()),
        builder_sha256=sha(Path(__file__).read_bytes()),GPU_launches=0,upstream_mutated=False,is_sm103_preserved=True,
        changed_files=[KERNEL],source_patch='Disable only construction of the optional LD.RED atom. Existing software max branch, all other SM103 decisions and synchronization retained.',arms={})
    for arm in ('hw32','sw32'):
        dest=a.out_dir/arm/'lp_fa4'
        shutil.copytree(src,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm=='sw32':(dest/KERNEL).write_bytes(changed)
        files={f.relative_to(dest).as_posix():sha(f.read_bytes()) for f in sorted(dest.rglob('*')) if f.is_file()}
        record['arms'][arm]=dict(import_root=str(dest.parent.resolve()),kernel_sha256=files[KERNEL],files=files,correct_math_intended=True)
    (a.out_dir/'sw32.patch').write_text(''.join(difflib.unified_diff(original.decode().splitlines(True),changed.decode().splitlines(True),fromfile='hw32/'+KERNEL,tofile='sw32/'+KERNEL)),encoding='utf-8')
    save(a.out_dir/'manifest.json',record);validate(a.out_dir)
    print(json.dumps(dict(status=record['status'],manifest=str(a.out_dir/'manifest.json'),arm_kernel_SHA={k:v['kernel_sha256'] for k,v in record['arms'].items()},GPU_launches=0),indent=2))

if __name__=='__main__':main()
