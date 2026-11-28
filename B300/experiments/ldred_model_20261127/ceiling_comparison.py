"""Current entry point; legacy61-derived implementation is retained separately."""
from pathlib import Path
import runpy
runpy.run_path(str(Path(__file__).with_name("ceiling_comparison_ready_relaxed.py")),run_name="__main__")
