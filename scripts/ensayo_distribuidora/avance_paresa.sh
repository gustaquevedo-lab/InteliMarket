#!/bin/bash
# 08-24: Avance PARESA por dia, por linea y por vendedor contra Columbia y contra el archivo real que abria la gerencia.   avance_paresa.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/avance_paresa.py" $H:$E/
ssh $H "cd ~/$E/repo && DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/${BASE:-base_ensayo} timeout 540 ~/intelimarket/.venv/bin/python ../avance_paresa.py 2>&1 | grep -vE 'Warning|^ *(return|class|@)' | tail -60"
