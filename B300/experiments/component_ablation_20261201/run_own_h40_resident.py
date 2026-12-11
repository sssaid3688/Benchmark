"""Existing H40 driver/gates with an explicit idle-resident host monitor."""
import run_own_h40_opportunistic as original
from resident_process_runner import monitored_resident

if __name__=='__main__':
    original.monitored=monitored_resident
    original.main()
