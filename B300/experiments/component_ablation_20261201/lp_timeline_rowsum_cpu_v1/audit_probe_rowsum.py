"""CPU-only, hash-bound difference/dataflow audit for the actual v2 LP probe.

The target is deliberately incorrect FA: retain the first KV row sum. No GPU
is launched and no binary is modified. Register pairs and predicate domains
are modeled explicitly; this is not a general SASS decompiler.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from prepare_lp_correction_patch import canonical
from prepare_recompiled_corr_policy import controls, encode, opcode, parse_sections, sha, write_json
from audit_lp_rowsum_cpu import audit as audit_off

OFF_SHA = '53669f419badbb2cda14d2b69a4c503b7a531083a3596abd4a33af624b5b44d2'
PROBE_SHAS = {
    '533f8b2b32450038827b555f2f07c1df565ae021afabb8503154728092d083d4': 8193,
    '0f1e0e314dc4c938212c38fc3c509b33340cf786c7115295a61c416ef8cf5ca6': 170100,
    '343588d6e978b1ab273422c977b1b552eb3f1f223b3b9da22e37e53b22380b32': 510300,
}


def regs(s):
    out = set()
    for m in re.finditer(r'(?<![A-Za-z])R(\d+)(?:\.(F32x2|64))?', s):
        start = int(m[1]); out.add(start)
        if m[2]: out.add(start + 1)
    return out


def unpack(x):
    pred, op, tail = re.fullmatch(r'(?:(@\S+) )?(\S+)(?: (.*))?', canonical(x['asm'])).groups()
    return pred, op, (tail or '').split(', ')


def effects(x):
    """Return GPR reads/writes, including F32x2, address and timer pairs."""
    pred, op, parts = unpack(x)
    if op.startswith('LDTM.STAT.x32.'):
        first = int(parts[1][1:])
        return regs(parts[2]), regs(parts[0]) | set(range(first, first + 32))
    if op.startswith('LDTM.x'):
        first = int(parts[0][1:]); width = int(re.search(r'\.x(\d+)', op)[1])
        return regs(parts[1]), set(range(first, first + width))
    if op.startswith('STTM'):
        width = int(re.search(r'\.x(\d+)', op)[1]) if '.x' in op else 1
        first = int(parts[1][1:])
        return regs(parts[0]) | set(range(first, first + width)), set()
    if op.startswith('STG.E.64'):
        first = int(parts[-1][1:])
        return regs(', '.join(parts[:-1])) | {first, first + 1}, set()
    if op == 'STS': return regs(', '.join(parts)), set()
    if op == 'LOP3.LUT' and re.fullmatch(r'P\d+', parts[0]):
        return regs(', '.join(parts[2:])), regs(parts[1])
    if op in ('FFMA2', 'FADD2'):
        first = int(parts[0][1:])
        return regs(', '.join(parts[1:])), {first, first + 1}
    if op == 'CS2R':
        assert parts[1] == 'SR_GLOBALTIMERLO'
        first = int(parts[0][1:])
        return set(), {first, first + 1}
    if op == 'LDC.64' or op.startswith('IMAD.WIDE'):
        first = int(parts[0][1:]); read = regs(', '.join(parts[1:]))
        if op.startswith('IMAD.WIDE') and re.fullmatch(r'R\d+', parts[-1]):
            read.add(int(parts[-1][1:]) + 1)
        return read, {first, first + 1}
    no_gpr_dest = ('UI', 'UL', 'US', 'UU', 'UM', 'UP', 'R2UR', 'R2P', 'ISETP', 'FSETP',
                   'PLOP3', 'SYNCS.', 'NANOSLEEP', 'BRA', 'BAR.', 'FENCE.', 'WARPSYNC', 'NOP', 'LDCU')
    if op.startswith(no_gpr_dest): return regs(', '.join(parts)), set()
    scalar = ('MOV', 'SHF.', 'FFMA', 'FMUL', 'FADD', 'FMNMX', 'FSEL', 'MUFU.', 'F2FP.',
              'IABS', 'I2F.', 'F2I.', 'VIADD', 'IMAD', 'IADD3', 'HFMA2', 'S2R', 'LDG.E',
              'LEA.', 'LOP3.', 'P2R', 'SEL')
    assert op.startswith(scalar), ('Unreviewed operand semantics', x)
    written = regs(parts[0]); assert len(written) == 1, x
    return regs(', '.join(parts[1:])), written


def audit_v2_rowsum(xs):
    digest = sha(encode(xs))
    if digest == OFF_SHA:
        result = audit_off(xs)
        result['audit_route'] = 'unmodified_original_off_audit'
        result['instrumentation'] = 'off'
        return result
    assert digest in PROBE_SHAS, ('Unreviewed full function SHA', digest)
    by = {x['pc']: x for x in xs}
    def exact(pc, asm):
        assert canonical(by[pc]['asm']) == asm, (hex(pc), by[pc]['asm'], asm)
    region = [x for x in xs if 0xaac0 <= x['pc'] <= 0xc400]
    selected = [x for x in region if opcode(x) == 'FADD2'] + [by[0xbf30], by[0xc350]]
    selected.sort(key=lambda x: x['pc']); targets = {x['pc'] for x in selected}
    assert Counter(opcode(x) for x in selected) == Counter({'FADD2': 64, 'FMUL': 1, 'FADD': 1})
    assert len(targets) == 66
    assert all(controls(x)['rdbar'] == controls(x)['wrbar'] == 7 for x in selected)
    assert all(not unpack(x)[0] for x in selected)
    exact(0xbf30, 'FMUL R4, R154, R147')
    exact(0xc350, 'FADD R147, R4, R5')
    exact(0xa9c0, 'FADD R147, R12, R13')
    exact(0xc430, 'STS [R0+0x13c], R147')
    exact(0xc400, 'BRA.U UP3, 0xaac0')
    exact(0x8110, 'UMOV UR19, URZ')
    exact(0xbf20, 'MOV R5, UR19')
    assert not any(re.match(r'(?:@\S+ )?\S+ UR19[, ]', canonical(x['asm'])) for x in xs if 0x8110 < x['pc'] <= 0xc8d0)
    accesses = [x for x in xs if 0xa9c0 <= x['pc'] <= 0xc430 and 147 in regs(x['asm'])]
    assert [x['pc'] for x in accesses] == [0xa9c0, 0xbf30, 0xc350, 0xc430]
    first = [x for x in xs if 0x8520 < x['pc'] < 0xa9c0 and opcode(x) == 'FADD2']
    assert len(first) == 63

    # The probe-enable predicate is recomputed once per KV step, from an
    # unaffected timer index, and remains unchanged through every timer store.
    exact(0xaba0, 'ISETP.GE.AND P1, PT, R150, RZ, PT')
    def writes_p1(x):
        _, op, parts = unpack(x)
        return op.startswith(('ISETP', 'FSETP', 'PLOP3')) and parts[0] == 'P1'
    assert not any(writes_p1(x) for x in xs if 0xaba0 < x['pc'] <= 0xc400)
    waits = {0xac40: (0x10310, 0x10360, 0xac50), 0xc3b0: (0x10370, 0x103c0, 0xc3c0)}
    for call, (begin, end, returned) in waits.items():
        exact(call, f'@!P0 BRA 0x{begin:x}')
        exact(end, f'BRA 0x{returned:x}')
        assert not any(writes_p1(by[pc]) for pc in range(begin, end + 1, 16))
        branches = [canonical(by[pc]['asm']) for pc in range(begin, end, 16) if opcode(by[pc]) == 'BRA']
        assert branches == [f'@!P0 BRA 0x{begin:x}']
        assert opcode(by[begin]) == 'MOV' and effects(by[begin])[1] == {4}

    def active(x, domain):
        pred = unpack(x)[0]
        if domain is None: return True
        if pred == '@P1': return domain
        if pred == '@!P1': return not domain
        return True

    def step(x, live, domain, allow_sum=False, overwritten=None):
        live = set(live)
        if not active(x, domain): return live
        read, written = effects(x)
        if x['pc'] in targets:
            return live | written  # removal may leave any prior destination value
        changed = read & live
        assert not changed or (allow_sum and x['pc'] == 0xc430 and changed == {147}), dict(pc=hex(x['pc']), asm=x['asm'], changed_sources=sorted(changed), P1=domain)
        pred = unpack(x)[0]
        # Unknown predicates may execute OR not execute. They cannot kill an
        # entry difference. Known same-P1 timer definitions can kill it.
        if pred is None or (domain is not None and pred in ('@P1', '@!P1')):
            if overwritten is not None and written & live:
                overwritten.append(dict(pc=x['pc'], asm=x['asm'], registers=sorted(written & live)))
            live -= written
        return live

    def loop(entry, domain):
        live = set(entry); wait_evidence = []
        for x in region:
            live = step(x, live, domain)
            if x['pc'] in waits:
                begin, end, _ = waits[x['pc']]
                side = set(live)
                for pc in range(begin, end + 1, 16): side = step(by[pc], side, domain)
                # Arbitrarily many wait backedges have the same difference
                # state, and both bypass/taken paths merge conservatively.
                again = set(side)
                for pc in range(begin, end + 1, 16): again = step(by[pc], again, domain)
                assert again == side
                wait_evidence.append(dict(call_pc=x['pc'], P1=domain, wait_fixed_point=sorted(side)))
                live |= side
        return live, wait_evidence

    # Join both predicate domains at the KV backedge. This admits P1 changing
    # between consecutive iterations (including true -> false and false -> true).
    entry = set(); passes = []
    for iteration in range(8):
        ends = []; proofs = []
        for domain in (False, True):
            end, wait_proof = loop(entry, domain); ends.append(end)
            proofs.append(dict(P1=domain, taint_at_backedge=sorted(end), wait_paths=wait_proof))
        joined = set.union(*ends)
        passes.append(dict(iteration=iteration, entry=sorted(entry), domains=proofs, joined=sorted(joined)))
        if joined == entry: break
        entry = joined
    else: raise AssertionError('No conservative KV fixed point')
    assert entry == {4, 102, 103, 104, 105, 106, 107, 147}, entry

    # The only intentional changed consumer after the KV loop is publication
    # of the frozen row sum. R4 is overwritten before scheduler arithmetic.
    tail = set(entry); tail_overwrites = []
    for pc in range(0xc410, 0xc930, 16):
        tail = step(by[pc], tail, None, allow_sum=True, overwritten=tail_overwrites)
    assert tail == {102, 103, 104, 105, 106, 107, 147}
    exact(0xc8d0, '@!P0 BRA 0x8120')
    # Next persistent tile overwrites every carried scratch difference before
    # it is consumed. Prefix branch diamonds cannot bypass the four TMEM loads
    # or the R147 overwrite, and have no reference to still-changed registers.
    live = set(tail); resets = []
    for pc in range(0x8120, 0xa9d0, 16):
        if not live: break
        live = step(by[pc], live, None, overwritten=resets)
    assert not live
    prefix_branches = {x['pc']: canonical(x['asm']) for x in xs if 0x8120 <= x['pc'] <= resets[-1]['pc'] and opcode(x).startswith('BRA')}
    assert prefix_branches == {0x8270: '@!P0 BRA 0x101f0', 0x8460: '@!P0 BRA 0x10250', 0x8530: 'BRA.U UP2, 0x8580', 0x8540: 'BRA.U UP5, 0x85a0', 0x8570: 'BRA 0x85a0'}
    assert all(not (regs(by[pc]['asm']) & tail) for pc in range(0x8530, 0x85a0, 16))
    assert all(not (regs(by[pc]['asm']) & tail) for pc in range(0x101f0, 0x102b0, 16))
    assert all(not (regs(by[pc]['asm']) & tail) for pc in range(0x103d0, 0x10430, 16))

    # Exact initialized timer def/use pairs: STG addresses are pairs too.
    # In P1=false both producer and consumer are skipped; in P1=true no
    # intervening instruction clobbers either half. Especially c3c0 replaces
    # both R4 and R5 after all row-sum arithmetic and phase handling.
    timer_pairs = [(0xabb0, 0xac20, 8), (0xac60, 0xaca0, 154),
                   (0xbf10, 0xbf50, 6), (0xc360, 0xc380, 6), (0xc3c0, 0xc3d0, 4)]
    timers = []
    for definition, use, register in timer_pairs:
        exact(definition, f'@P1 CS2R R{register}, SR_GLOBALTIMERLO')
        assert unpack(by[use])[0:2] == ('@P1', 'STG.E.64')
        assert unpack(by[use])[2][-1] == f'R{register}'
        pair = {register, register + 1}
        assert not any(effects(by[pc])[1] & pair for pc in range(definition + 16, use, 16))
        assert not ({definition, use} & targets)
        timers.append(dict(definition=by[definition], store=by[use], initialized_pair=sorted(pair), same_predicate='P1', no_intervening_pair_write=True))
    timer_pointer = [by[pc] for pc in (0xab80, 0xab90, 0xabf0, 0xac10, 0xac50)]
    exact(0xabf0, 'LDC.64 R6, c[0x0][0x888]')
    exact(0xac50, 'IMAD.WIDE R150, R150, 0x8, R6')
    assert not any(effects(x)[1] & {150, 151} for x in selected)

    return dict(status='CPU_PROBE_V2_ROWSUM_DFA_PASS_NO_BINARY_PATCH', GPU_launches=0,
        audit_route='hash_bound_probe_v2_predicate_domains', instrumentation='probe_v2', shape_S=PROBE_SHAS[digest],
        full_function_sha256=digest, selected_count=66, selected_opcode_counts=dict(Counter(opcode(x) for x in selected)),
        selected=selected, fixed_initial_sum_instruction=by[0xa9c0], preserved_first_reduction_FADD2_count=len(first),
        old_sum_scaled_instruction=by[0xbf30], final_sum_publication=by[0xc430], steady_R147_accesses=accesses,
        dataflow_passes=passes, steady_opcode_counts=dict(Counter(opcode(x) for x in region)),
        predicate_definition=by[0xaba0], predicate_unchanged_through_all_steady_timer_uses=True,
        timer_def_use_proofs=timers, timer_pointer_definitions=timer_pointer,
        timer_pointer_and_payload_no_changed_consumers=True, tail_changed_read_only_final_sum_store=True,
        tail_overwrites=tail_overwrites, next_work_tile_scratch_overwrite=resets,
        next_work_prefix_branch_audit=prefix_branches,
        old_sum_pair_high_register_zero=dict(definition=by[0x8110], copy=by[0xbf20]),
        intended_semantics='Freeze R147 to each logical work tile first-KV row sum; P, acc_scale, row_max, O policy, timer addresses and all timer samples remain dataflow-independent of the removed row-sum arithmetic. Final normalization is deliberately changed.',
        limitations=['CPU difference proof is bound to these exact function bytes, not a general SASS proof or proof of numerical correctness.',
                    'Patch builder must separately verify all non-target bytes, original control fields and resources unchanged.',
                    'Probe timing measurements naturally change when row-sum work is removed; identical timer instruction points do not imply identical timestamp values.',
                    'Runtime finite/repeat gates and loaded-binary identity remain required before performance interpretation.'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sass', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    sections = parse_sections(args.sass.read_text()); assert len(sections) == 1
    result = audit_v2_rowsum(next(iter(sections.values())))
    if args.output:
        assert not args.output.exists(); write_json(args.output, result)
    print(json.dumps({k: result[k] for k in ('status', 'full_function_sha256', 'selected_count', 'selected_opcode_counts')}, indent=2))


if __name__ == '__main__': main()
