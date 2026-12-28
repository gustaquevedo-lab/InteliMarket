#!/bin/bash
# Cheques a plazo, al dia y devueltos, y autorizacion de cada caja, contra la copia del legacy, en una base desechable.   cheques.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/cheques.py" "$R/scripts/ensayo_distribuidora/cajas_autorizacion.py" "$R/scripts/ensayo_distribuidora/dia_real.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; \$P -c 'drop database if exists cheques with (force)' -c 'drop database if exists dia_dif with (force)' -c 'create database cheques template base_ensayo strategy file_copy' -c 'create database dia_dif template base_ensayo strategy file_copy' 2>/dev/null
  timeout 60 ~/intelimarket/.venv/bin/python ../cajas_autorizacion.py | cut -c1-900
  (ENSAYO_DB=dia_dif timeout 100 ~/intelimarket/.venv/bin/python ../dia_real.py diferencias ../cajas_grandes.json ../res_dif.json > ../res_dif.txt 2>&1) &
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/cheques timeout 170 ~/intelimarket/.venv/bin/python ../cheques.py 2>&1 | grep -vE 'Warning|^ *(return|class|@)' | tail -60; wait; grep -vE '^ *(warn|/|return|Pydantic)|Warning' ../res_dif.txt | tail -60; \$P -c 'drop database if exists cheques with (force)' -c 'drop database if exists dia_dif with (force)'"
