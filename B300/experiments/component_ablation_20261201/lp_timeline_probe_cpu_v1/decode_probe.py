#!/usr/bin/env python3
"""CPU-only decoder for LP globaltimer samples. No GPU or plotting dependencies."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

ROLES = ("mma0", "mma1", "softmax0", "softmax1", "corr0", "corr1")
LAYOUT = (6, 2, 16, 16)
WORDS = 3072
MMA0_EVENTS = [
    "Vwait_before", "Vwait_after", "P_O_wait_before", "P_O_wait_after",
    "PV_scale_done_submit_before", "PV_submit_after", "Kwait_before", "Kwait_after",
    "Sreuse_wait_before", "Sreuse_wait_after", "QK_scale_done_submit_before",
    "QK_submit_after", "QK_fullwait_before", "QK_fullwait_after", None, None,
]
MMA1_EVENTS = [None if i in (0, 1, 6, 7) else label for i, label in enumerate(MMA0_EVENTS)]
SOFTMAX_EVENTS = [
    "S_wait_before", "S_wait_after", "S_load_drain_done", "max_stats_published",
    "exp_pack_done", "P_published", "rowsum_done_emptywait_before", "emptywait_after",
] + [None] * 8
CORRECTION_EVENTS = [
    "stats_wait_before", "stats_wait_after", "scale_ballot_done",
    "conditional_body_before", "conditional_body_after", "release_after",
] + [None] * 9 + ["body_executed"]
EVENTS = dict(mma0=MMA0_EVENTS, mma1=MMA1_EVENTS, softmax0=SOFTMAX_EVENTS,
              softmax1=SOFTMAX_EVENTS, corr0=CORRECTION_EVENTS, corr1=CORRECTION_EVENTS)
FIELDS = (
    "role", "window", "window_start", "window_stop", "step_in_window",
    "step_ordinal", "nominal_n_block", "slot", "event", "kind",
    "raw_value", "timestamp_ns", "correction_execute", "present",
)


def is_int(value):
    # JSON booleans are not timestamps or shape dimensions.
    return isinstance(value, int) and not isinstance(value, bool)


def decode(data, requested_mode=None):
    """Return (CSV records, validation). Do not access files or any device."""
    errors, warnings, records = [], [], []
    report = {
        "schema": "lp_globaltimer_6x2x16x16_v1", "pass": False,
        "buffer_layout": list(LAYOUT), "roles": list(ROLES),
        "time_unit": "ns", "errors": errors, "warnings": warnings,
        "scope": "buffer structure, presence and per-step timestamp order only",
        "proves_fa_accuracy": False, "proves_loaded_code_identity": False,
        "proves_gpu_execution_duration": False,
    }
    if not isinstance(data, dict):
        errors.append("input must be a JSON object")
        return records, report
    declared_mode = data.get("mode")
    if declared_mode is not None and declared_mode not in ("off", "probe"):
        errors.append("mode must be off or probe")
    if requested_mode and declared_mode and requested_mode != declared_mode:
        errors.append("command-line mode conflicts with JSON mode")
    mode = requested_mode or declared_mode or "probe"
    report["mode"] = mode
    capture_expected = data.get("capture_expected", True)
    if not isinstance(capture_expected, bool):
        errors.append("capture_expected must be a JSON boolean")
        capture_expected = True
    report["capture_expected"] = capture_expected
    active = mode == "probe" and capture_expected
    shape = data.get("shape")
    shape_ok = (
        isinstance(shape, list) and len(shape) == 4
        and all(is_int(x) and x > 0 for x in shape)
        and shape[0] == 1 and shape[1] == 40 and shape[3] == 128
    )
    if not shape_ok:
        errors.append("shape must be [1,40,S,128] with positive integer S")
    report["shape"] = shape
    n_tiles = (shape[2] + 127) // 128 if shape_ok else None
    report["kv_tile_count"] = n_tiles
    windows = data.get("windows")
    windows_ok = (
        isinstance(windows, list) and len(windows) == 2
        and all(isinstance(w, list) and len(w) == 2
                and all(is_int(x) for x in w)
                and w[1] - w[0] == 16 for w in windows)
    )
    if not windows_ok:
        errors.append("windows must contain two integer half-open ranges of 16 steps")
    elif n_tiles is not None:
        if active and any(w[0] < 0 or w[1] > n_tiles for w in windows):
            errors.append("sample window exceeds KV tile count")
        if windows != [[8, 24], [n_tiles - 24, n_tiles - 8]]:
            errors.append("windows must be [[8,24],[N-24,N-8]], N=ceil(S/128)")
        if active and max(windows[0][0], windows[1][0]) < min(windows[0][1], windows[1][1]):
            errors.append("early and late windows overlap; use a larger validation shape")
        if mode == "probe" and not capture_expected and n_tiles >= 48:
            errors.append("capture_expected=false is only allowed for small shapes with N<48")
        if active and n_tiles < 48:
            errors.append("small shapes with N<48 require capture_expected=false")
    report["windows"] = windows

    events = data.get("events")
    events_ok = isinstance(events, dict) and set(events) == set(ROLES)
    if events_ok:
        for role in ROLES:
            labels = events[role]
            if not isinstance(labels, list) or len(labels) != 16:
                events_ok = False
                errors.append(f"events.{role} must contain exactly 16 labels")
                continue
            if any(label is not None and (not isinstance(label, str) or not label.strip())
                   for label in labels):
                events_ok = False
                errors.append(f"events.{role} labels must be nonempty strings or null")
            time_slots = range(15) if role.startswith("corr") else range(16)
            if not any(labels[i] is not None for i in time_slots):
                events_ok = False
                errors.append(f"events.{role} must define at least one timestamp slot")
            if role.startswith("corr") and labels[15] is None:
                events_ok = False
                errors.append(f"events.{role}[15] must label the correction execute flag")
            if [x is None for x in labels] != [x is None for x in EVENTS[role]]:
                errors.append(f"events.{role} active slots differ from the audited probe layout")
    else:
        errors.append("events must have exactly the six role keys")
    probe = data.get("probe")
    probe_ok = isinstance(probe, list) and len(probe) == WORDS
    if not probe_ok:
        errors.append(f"probe must be a flat list of exactly {WORDS} signed int64 words")
    elif any(not is_int(x) or x < -(1 << 63) or x >= (1 << 63) for x in probe):
        probe_ok = False
        errors.append("every probe word must be a signed int64 integer")
    expected_selection = {"cta": 0, "m_block": 0, "head": 0, "batch": 0}
    selection = data.get("selection")
    report["expected_selection"] = expected_selection
    report["selection_declared"] = selection is not None
    if selection is None:
        warnings.append("selection metadata absent; buffer alone cannot prove CTA/work-tile selection")
    elif selection != expected_selection:
        errors.append(f"selection must equal {expected_selection}")
    if not (shape_ok and windows_ok and events_ok and probe_ok):
        return records, report

    report["all_zero"] = all(x == 0 for x in probe)
    report["nonzero_words"] = sum(x != 0 for x in probe)
    if not active and not report["all_zero"]:
        errors.append("off or capture_expected=false requires all 3072 words to be zero")
    if active and report["all_zero"]:
        errors.append("probe mode contains no timestamps; not an implicit off pass")
    required_count = present_count = flag_count = 0
    groups = []
    for r, role in enumerate(ROLES):
        for w, (start, stop) in enumerate(windows):
            for j in range(16):
                previous = None
                times = []
                local_errors = []
                for slot in range(16):
                    index = (((r * 2 + w) * 16 + j) * 16 + slot)
                    value, label = probe[index], events[role][slot]
                    flag = role.startswith("corr") and slot == 15
                    kind = "correction_flag" if flag else ("timestamp" if label is not None else "unused")
                    location = f"{role}/w{w}/step{start + j}/slot{slot}"
                    if kind == "unused":
                        if value != 0:
                            local_errors.append(f"{location}: unused slot must be zero")
                    elif flag:
                        flag_count += 1
                        if value not in (0, 1):
                            local_errors.append(f"{location}: correction flag must be 0 or 1")
                    else:
                        required_count += 1
                        if value > 0:
                            present_count += 1
                            times.append(value)
                        if active:
                            if value <= 0:
                                local_errors.append(f"{location}: required timestamp must be positive")
                            elif previous is not None and value < previous:
                                local_errors.append(f"{location}: timestamps decrease in slot order")
                            if value > 0:
                                previous = value
                    records.append({
                        "role": role, "window": w, "window_start": start, "window_stop": stop,
                        "step_in_window": j, "step_ordinal": start + j,
                        "nominal_n_block": n_tiles - 1 - (start + j),
                        "slot": slot, "event": label or "", "kind": kind,
                        "raw_value": value,
                        "timestamp_ns": value if kind == "timestamp" else "",
                        "correction_execute": value if flag else "",
                        "present": int(value > 0) if kind == "timestamp" else "",
                    })
                errors.extend(local_errors)
                groups.append({
                    "role": role, "window": w, "step_ordinal": start + j,
                    "timestamp_count": len(times), "slot_order_pass": not local_errors,
                    "first_timestamp_ns": times[0] if times else None,
                    "last_timestamp_ns": times[-1] if times else None,
                })
    report.update({
        "defined_timestamp_words": required_count,
        "required_timestamp_words": required_count if active else 0,
        "present_timestamp_words": present_count,
        "correction_flag_words": flag_count,
        "groups": groups,
        "pass": not errors,
        "off_zero_only_pass": mode == "off" and not errors,
        "small_shape_zero_only_pass": mode == "probe" and not capture_expected and not errors,
    })
    return records, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON capture; integer timestamps only")
    parser.add_argument("--output", type=Path, required=True, help="new output directory")
    parser.add_argument("--mode", choices=("off", "probe"), default=None)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output directory already exists; refusing to overwrite")
    raw = args.input.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        data = None
        parse_error = str(exc)
    else:
        parse_error = None
    records, report = decode(data, args.mode)
    if parse_error:
        report["errors"].append("JSON parse error: " + parse_error)
    report["input_file"] = str(args.input.resolve())
    report["input_sha256"] = hashlib.sha256(raw).hexdigest()
    report["decoder_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.mkdir(parents=True, exist_ok=False)
    with (args.output / "timestamps.csv").open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    (args.output / "validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"pass": report["pass"], "mode": report.get("mode"),
                      "records": len(records), "errors": len(report["errors"]),
                      "output": str(args.output)}, ensure_ascii=False))
    return 0 if report["pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
