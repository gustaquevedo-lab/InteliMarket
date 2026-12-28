#!/bin/bash
# Anular notas de credito y facturas (03-22) en bases desechables, las tres partes a la vez.   anulaciones.sh ["notas propias juntas pedidos"]
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/anulaciones.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; for x in ${1:-notas propias juntas pedidos}; do \$P -c \"drop database if exists anula_\$x with (force)\" -c \"create database anula_\$x template base_ensayo strategy file_copy\" 2>/dev/null; done
  for x in ${1:-notas propias juntas pedidos}; do (DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/anula_\$x timeout 170 ~/intelimarket/.venv/bin/python ../anulaciones.py \$x > /tmp/anula_\$x.txt 2>&1 || true) & done; wait
  for x in ${1:-notas propias juntas pedidos}; do echo \"== \$x\"; grep -E '^(OK|DIFER|COMPLETO|[0-9]+ DIF|       |[A-Za-z_.]+(Error|Exception)|\\[SQL)|anulaciones.py|api/src' /tmp/anula_\$x.txt | grep -vE '^ {8}' | tail -30; \$P -c \"drop database if exists anula_\$x with (force)\"; done"
