#!/bin/bash
# Alta y copia de un ciclo de actividades en una base desechable.   actividades_ciclo.sh 202612 202701
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/actividades_ciclo.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; b=actividades_$2; \$P -c \"drop database if exists \$b with (force)\" -c \"create database \$b template base_ensayo strategy file_copy\" 2>/dev/null
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/\$b timeout 100 ~/intelimarket/.venv/bin/python ../actividades_ciclo.py $1 $2 2>&1 | grep -viE 'warn|^ *(return|class|@)' | tail -60 || true; \$P -c \"drop database if exists \$b with (force)\""
