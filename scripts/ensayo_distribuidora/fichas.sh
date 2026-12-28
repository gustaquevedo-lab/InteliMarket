#!/bin/bash
# 11-01, 11-05 y 11-07: todas las fichas de cliente, de producto y del personal, campo por campo, contra Columbia. Solo lee.   BASE=pantallas fichas.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
scp -q "$R/scripts/ensayo_distribuidora/fichas.py" $H:$E/
ssh $H "cd ~/$E && timeout 300 ~/intelimarket/.venv/bin/python fichas.py ${BASE:-pantallas} 2>&1"
