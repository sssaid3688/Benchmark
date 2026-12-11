"""Make an isolated constant-P / local-scale source pair. CPU only."""
import argparse
import ast
import difflib
import hashlib
import json
from pathlib import Path
import shutil

HERE=Path(__file__).resolve().parent
P=HERE.parent
ARMS=('control','local_scale')

def sha(b):return hashlib.sha256(b).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,indent=2)+'\n')

def validate(root):
    m=json.loads((root/'manifest.json').read_text())
    assert m['status']=='CPU_ISOLATED_STATS_VALUE_SOURCE_READY'
    for arm in ARMS:
        files={f.relative_to(root/arm/'lp_fa4').as_posix():sha(f.read_bytes()) for f in (root/arm/'lp_fa4').rglob('*.py')}
        assert files==m['arms'][arm]['files']
    changed=[f for f in m['arms']['control']['files'] if m['arms']['control']['files'][f]!=m['arms']['local_scale']['files'][f]]
    assert changed==['cute/flash_fwd_sm100.py']
    return m

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--write',action='store_true');ap.add_argument('--out-dir',type=Path,default=HERE/'overlay_v1');a=ap.parse_args()
    if not a.write:print('CPU plan only: local constant scale, no GPU');return
    parent=P/'lp_bypass_score_cpu_v1/overlay_v1/oneadd_zero_bypass_score/lp_fa4'
    source=parent/'cute/flash_fwd_sm100.py';old=source.read_text()
    store='''                tSrScale_r2t = cute.make_rmem_tensor(
                    thr_tmem_store_scale.partition_S(tScScale).shape, Float32
                )
                tSrScale_r2t[0] = acc_scale
                cute.copy(thr_tmem_store_scale, tSrScale_r2t, tStScale_r2t)
                cute.arch.fence_view_async_tmem_store()'''
    load='''                            cute.copy(
                                thr_tmem_load_vec,
                                tStScales_t2r[stage],
                                tSrScale_t2r,
                            )
                            cute.arch.fence_view_async_tmem_load()
                            scale = tSrScale_t2r[0]'''
    assert old.count(store)==old.count(load)==1
    new=old.replace(store,'''                # Diagnostic A: steady acc_scale is known to be exactly one.
                # Keep the original stats/P/O synchronization protocol.
                pass''').replace(load,'''                            # Diagnostic A: same value as the removed scalar TMEM read.
                            scale = Float32(1.0)''')
    ast.parse(new)
    # No first/final or synchronization source call is changed.
    sync_tokens=('consumer_wait_w_index_phase','producer_acquire_w_index_phase','consumer_release_w_index','arrive_w_index','arrive_and_wait_w_index')
    assert all(old.count(t)==new.count(t) for t in sync_tokens)
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    m=dict(status='CPU_ISOLATED_STATS_VALUE_SOURCE_READY',parent=str(parent),parent_source_sha256=sha(source.read_bytes()),
           scope='Only blockscaled steady scalar scale store/read and their exclusive fences are replaced. All source synchronization retained. Compiler may remove now-dead ballot/O body.',
           correct_FA_claim=False,arms={})
    for arm in ARMS:
        dest=a.out_dir/arm/'lp_fa4';shutil.copytree(parent,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm=='local_scale':(dest/'cute/flash_fwd_sm100.py').write_text(new)
        m['arms'][arm]={'files':{f.relative_to(dest).as_posix():sha(f.read_bytes()) for f in dest.rglob('*.py')}}
    (a.out_dir/'stats_value.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='control/flash_fwd_sm100.py',tofile='local_scale/flash_fwd_sm100.py')))
    save(a.out_dir/'manifest.json',m);validate(a.out_dir)
    print(json.dumps({'status':m['status'],'manifest_sha256':sha((a.out_dir/'manifest.json').read_bytes()),'GPU_launches':0}))

if __name__=='__main__':main()
