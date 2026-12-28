#!/bin/bash
# 05-24: el asiento de las cajas reales con cheques, pagares y devueltos, contra el del legacy, en una base desechable.   asientos_caja.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/asientos_caja.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; \$P -c 'drop database if exists asientos_caja with (force)' -c 'create database asientos_caja template base_ensayo strategy file_copy' 2>/dev/null
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/asientos_caja timeout 400 ~/intelimarket/.venv/bin/python ../asientos_caja.py 2>&1 | grep -vE 'Warning|^ *(return|class|@)' | tail -60; \$P -c 'drop database if exists asientos_caja with (force)'"
