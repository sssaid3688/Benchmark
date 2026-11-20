#!/bin/bash
set -euo pipefail
cd /bench/B300/Hadamard
for spec in 8192_2048 16384_2048 8192_4096 16384_4096 32768_4096 170112_5120 510336_5120; do
 IFS=_ read -r m k <<< "$spec"
 echo "START $spec $(date -u)"
 python -u verify_unfused.py "$m" "$k" 0
 echo "PASS $spec $(date -u)"
done
