from pathlib import Path
import runpy
runpy.run_path(str(Path(__file__).resolve().parent/'ceiling_comparison_address_ready.py'),run_name='__main__')
