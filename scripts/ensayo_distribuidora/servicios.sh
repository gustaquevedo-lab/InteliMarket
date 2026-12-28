#!/bin/bash
# 03-09: facturas de servicio, condición y vencimiento contra la copia del legacy, en una base desechable.   servicios.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/servicios.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; \$P -c 'drop database if exists servicios with (force)' -c 'create database servicios template base_ensayo strategy file_copy' 2>/dev/null
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/servicios timeout 400 ~/intelimarket/.venv/bin/python ../servicios.py > ../servicios.log 2>&1; grep -vE 'Warning|INFO|Pydantic|^ *(return|class|@)' ../servicios.log | tail -60; \$P -c 'drop database if exists servicios with (force)'"
