#!/bin/bash
# Repite el cierre de sueldos de uno o mas meses en bases desechables, a la vez.   cierre_sueldos.sh 2026-10 2026-11   EMBARGO=1 suma una retención judicial y una a un tercero
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg; [ $# -gt 0 ] || set -- 2026-11
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/cierre_sueldos.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; for m in $*; do ( b=sueldos_\${m/-/_}; \$P -c \"drop database if exists \$b with (force)\" -c \"create database \$b template base_ensayo strategy file_copy\" 2>/dev/null
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/\$b timeout 100 ~/intelimarket/.venv/bin/python ../cierre_sueldos.py \$m ${EMBARGO:+embargo} > ../\$b.txt 2>&1 || true; \$P -c \"drop database if exists \$b with (force)\" ) & done; wait; for m in $*; do echo \"== \$m\"; grep -viE 'warn|^ *(return|class|@)' ../sueldos_\${m/-/_}.txt | tail -40; done"
