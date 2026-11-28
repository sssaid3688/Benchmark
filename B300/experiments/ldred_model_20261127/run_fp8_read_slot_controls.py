"""Run the separately audited slot-clear controls through the common protocol."""
from pathlib import Path
p=Path(__file__).resolve().parent
s=(p/'run_fp8_read_controls.py').read_text()
s=s.replace("OUT/'fp8_read_controls_static_audit.json'","OUT/'fp8_read_slot_controls_static_audit.json'")
start=s.index("candidates=['rz'");end=s.index('for c,mode in order:')
s=s[:start]+"order=[('rz','c_off'),('r4','c_off'),('r5','c_off'),('r5','b_off'),('r4','b_off'),('rz','b_off')]\n"+s[end:]
exec(compile(s,str(p/'run_fp8_read_controls.py')+'[slot_controls]','exec'))
