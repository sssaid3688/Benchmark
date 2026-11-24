#!/usr/bin/env bash
# Correctness-checked B300 2-SM MXFP8 FA target (equal Q/K/V head counts).
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
exe=${B300_FA_BIN:-"$here/build/b200_blackwell_fmha_mxfp8/op6static2sm_no_e2rsf_fa4mufu_b200_blackwell_fmha_mxfp8"}
exec "$exe" "$@"
