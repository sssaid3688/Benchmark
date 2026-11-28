#!/usr/bin/env python3
"""Conditional, optimistic MMA-controller cycle lower bound; no FA timing input.

Uses encoded issue delays and single-command operand-read release parameters.
Ready-check uses the independent uniform-address result calibration. This is not
a full-pipeline simulator or a tight ceiling.
"""
import json
from pathlib import Path
from sass_schedule import read

root = Path(__file__).resolve().parent
current = json.loads((root / 'pipeline_uniform_ready_extension.json').read_text())
ready_latency = current['uniform_ready_cycles']
assert ready_latency > 0 and not current['full_FA_timing_used']
read_model = json.loads((root / 'operand_read_model.json').read_text())
mma_read = read_model['mma']['conditional_single_command_read_release_cycles']
cp_read = read_model['cp']['conditional_single_command_read_release_cycles']
assert (mma_read, cp_read) == (15, 12)
instructions = [i for i in read(root / 'ldred32.sass')
                if 0x2820 <= i['pc'] < 0x3530
                and not 0x2fd0 <= i['pc'] < 0x3000]
# The omitted three instructions copy constant P scales on the FIRST PV only.
# Ordinary predicated instructions are still issued; external wait-loop paths
# are omitted by assuming every barrier is already ready.
t = 0
barriers = {}
waits = []
for ins in instructions:
    issue = max([t] + [barriers.get(b, 0) for b in range(6)
                       if ins['wait'] & (1 << b)])
    if issue > t:
        waits.append(dict(pc=hex(ins['pc']), extra_cycles=issue-t,
                          instruction=ins['asm']))
    t = issue
    if ins['wrbar'] < 6:
        barriers[ins['wrbar']] = t + (
            ready_latency if ins['asm'].startswith('SYNCS.PHASECHK') else 0)
    if ins['rdbar'] < 6:
        if 'UTCQMMA' in ins['asm']:
            barriers[ins['rdbar']] = t + mma_read
        elif 'UTCCP' in ins['asm']:
            # Mutually exclusive UP alternatives: retain the earlier possible
            # release rather than assuming the last syntactic copy is active.
            if ins['pc'] not in (0x29b0, 0x2f20):
                barriers[ins['rdbar']] = t + cp_read
        else:
            barriers[ins['rdbar']] = t
    t += max(1, ins['stall'])

flops = 4 * 128**3
result = dict(
    status='conditional optimistic bound with uniform-address calibration, not a complete model',
    unit='one M256 N128 D128 cooperative iteration, two SMs',
    instructions=len(instructions),
    encoded_issue_cycles=sum(max(1, i['stall']) for i in instructions),
    ready_barrier_latency=ready_latency,
    ready_check_status='Independent uniform-address ready result; native mixed-context transfer conditional',
    mma_operand_read=mma_read,
    cp_operand_read=cp_read,
    extra_waits=waits,
    controller_cycles=t,
    tensor_core_resource_cycles=512,
    same_clock_dense_peak_fraction_ceiling=512/t,
    ceiling_at_2032_MHz_PFLOPS=148 * 2032e6 * flops / t / 1e15,
    ceiling_using_nominal_4_5_PFLOPS=4.5 * 512/t,
    assumptions=[
        'ResidualMask steady unmasked SASS path and decoded stall bits',
        'old61-cycle parameter withdrawn; all four controller checks use independently calibrated uniform-address ready result',
        'predicated instructions retain encoded issue delays',
        'single-command MMA/copy read release 15/12 from independent control-bit probes',
        'earliest issuer used for mutually exclusive copy alternatives',
        'unmeasured scoreboard, memory and queue delays are zero',
        'no inter-role waiting, finite-wave loss, or prologue/epilogue',
        'not applicable to a recompiled/restructured controller without re-audit',
    ])
(root / 'controller_bound.json').write_text(json.dumps(result, indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(result, indent=2))
