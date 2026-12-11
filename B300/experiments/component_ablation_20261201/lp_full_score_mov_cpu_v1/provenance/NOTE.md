# Driver gate provenance

The run.py formal-phase precondition was changed during the smoke suite from requiring other-role byte identity to requiring semantic-sequence and schedule-control identity with branch/call/return relocation. The earlier driver is preserved here. This condition is not executed in smoke. The GPU worker, monitor, source overlays and all GPU invocation arguments were unchanged. Some smoke records compute the driver hash from the current file at completion, which may be later than the driver loaded at process startup; both versions are retained. All identity and formal captures start after this final driver gate change.

The initial smoke launch attempt failed on importing a missing resident_gap helper before any output directory or GPU worker was created. Copying the unchanged helper resolved it; no GPU run was overwritten or discarded.
