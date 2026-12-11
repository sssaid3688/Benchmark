"""Install a pinned official NumPy wheel into a private CPU-oracle directory."""
import hashlib,json,platform,sys,urllib.request,zipfile
from pathlib import Path
P=Path(__file__).resolve().parent
target=P/'oracle_python_packages';wheel_dir=P/'oracle_wheel_cache'
assert sys.version_info[:2]==(3,12) and sys.platform=='linux' and platform.machine()=='x86_64'
assert not target.exists()
wheel_dir.mkdir(exist_ok=True)
with urllib.request.urlopen('https://pypi.org/pypi/numpy/2.2.6/json',timeout=60) as response:meta=json.load(response)
candidates=[x for x in meta['urls'] if 'cp312-cp312-manylinux_2_17_x86_64' in x['filename']]
assert len(candidates)==1
rec=candidates[0];assert rec['url'].startswith('https://files.pythonhosted.org/')
wheel=wheel_dir/rec['filename'];assert not wheel.exists()
urllib.request.urlretrieve(rec['url'],wheel)
assert hashlib.sha256(wheel.read_bytes()).hexdigest()==rec['digests']['sha256']
target.mkdir()
with zipfile.ZipFile(wheel) as archive:
    for name in archive.namelist():assert (target/name).resolve().is_relative_to(target.resolve())
    archive.extractall(target)
sys.path.insert(0,str(target))
import numpy as np
assert np.__version__=='2.2.6' and float(np.sum(np.array([1.,2.,3.])))==6
(P/'oracle_numpy_provenance.json').write_text(json.dumps(dict(version=np.__version__,wheel=rec['filename'],
    url=rec['url'],sha256=rec['digests']['sha256'],python=sys.version,target=str(target),system_packages_modified=False),indent=2)+'\n')
print('PRIVATE_NUMPY_READY',np.__version__,str(target),flush=True)
