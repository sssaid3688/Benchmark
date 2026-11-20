#!/usr/bin/env bash
# Use the residual-aware 1-SM kernel for shapes rejected by the 2-SM kernel.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
q= k= mask=no d=128 dvo= h=16 hk= varlen=0
for arg in "$@"; do
  case "$arg" in --q=*) q=${arg#*=};; --k=*) k=${arg#*=};; --mask=*) mask=${arg#*=};; --d=*) d=${arg#*=};; --d_vo=*) dvo=${arg#*=};; --h=*) h=${arg#*=};; --h_k=*) hk=${arg#*=};; --varlen|--varlen-q=*|--varlen-k=*) varlen=1;; esac
done
if [[ -z "$q" && -z "$k" ]]; then
  echo 'Specify at least --q=<length> or --k=<length>.' >&2; exit 2
fi
q=${q:-$k}; k=${k:-$q}
if [[ ! "$q" =~ ^[1-9][0-9]*$ || ! "$k" =~ ^[1-9][0-9]*$ ]]; then
  echo 'Q and K must be positive integer lengths.' >&2; exit 2
fi
dvo=${dvo:-$d}; hk=${hk:-$h}
args=()
for arg in "$@"; do [[ "$arg" == --mask=* ]] || args+=("$arg"); done
if [[ "$d" == 128 && "$dvo" == 128 && "$h" == "$hk" && "$mask" == no && "$varlen" == 0 ]] && (( q % 128 == 0 && k % 256 == 0 )); then
  target=fag_cand_colloop_exact
else
  target=fag_bwd_fp8_1sm
  [[ "$mask" != no ]] || mask=residual
fi
printf 'B300 FAG selected %s (Q=%s K=%s mask=%s)\n' "$target" "$q" "$k" "$mask" >&2
exec "$here/build/$target" "${args[@]}" "--mask=$mask"
