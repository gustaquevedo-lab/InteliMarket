#!/bin/bash
# Notas de credito de diciembre rehechas en InteliMarket contra la copia del legacy, en una base desechable.   notas_credito.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/notas_credito.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; \$P -c 'drop database if exists notas_credito with (force)' -c 'create database notas_credito template base_ensayo strategy file_copy' 2>/dev/null
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/notas_credito timeout 400 ~/intelimarket/.venv/bin/python ../notas_credito.py 2>&1 | grep -vE 'Warning|^ *(return|class|@)' | tail -60; \$P -c 'drop database if exists notas_credito with (force)'"
