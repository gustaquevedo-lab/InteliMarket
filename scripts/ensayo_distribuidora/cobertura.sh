#!/bin/bash
# 01-23, 01-24 y 01-25: cobertura, ubicacion y supervision con diciembre real, en una base desechable.   cobertura.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/cobertura.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; \$P -c 'drop database if exists cobertura with (force)' -c 'create database cobertura template base_ensayo strategy file_copy' 2>/dev/null
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/cobertura timeout 500 ~/intelimarket/.venv/bin/python ../cobertura.py 2>&1 | grep -vE 'Warning|^ *(return|class|@)' | tail -75; \$P -c 'drop database if exists cobertura with (force)'"
