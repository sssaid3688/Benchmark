#!/usr/bin/env bash
# The 2-SM benchmark variants can produce non-finite output on B300.
# Route correctness-sensitive work through the 1-CTA reference implementation.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
for arg in "$@"; do
  if [[ "$arg" == --mask=causal ]]; then
    echo 'B300 FA causal mode is disabled: the 1024-element test timed out.' >&2
    exit 2
  fi
done
exec "$here/build/b200_blackwell_fmha_mxfp8/1ctab200_blackwell_fmha_mxfp8" "$@"
