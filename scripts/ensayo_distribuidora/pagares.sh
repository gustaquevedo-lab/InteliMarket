#!/bin/bash
# 05-13: pagares firmados y cobrados en la caja, contra la copia del legacy, en una base desechable.   pagares.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/pagares.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; \$P -c 'drop database if exists pagares with (force)' -c 'create database pagares template base_ensayo strategy file_copy' 2>/dev/null
  DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/pagares timeout 400 ~/intelimarket/.venv/bin/python ../pagares.py 2>&1 | grep -vE 'Warning|^ *(return|class|@)' | tail -60; \$P -c 'drop database if exists pagares with (force)'"
