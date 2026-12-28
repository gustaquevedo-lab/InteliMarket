#!/bin/bash
# Levanta el sistema de esta carpeta sobre la copia y lo trae a http://127.0.0.1:8099.   levantar.sh [nueva|apagar]
#   nueva: vuelve la base de pantallas a la foto inicial.  La interfaz se corre aparte: VITE_API_PROXY_TARGET=http://127.0.0.1:8099 npx vite --port 5199
set -euo pipefail
R=$(cd "$(dirname "$0")/../../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg; S=/tmp/tunel-pantallas-$USER
ssh $H "[ -f $E/pantallas.pid ] && kill \$(cat $E/pantallas.pid) 2>/dev/null; rm -f $E/pantallas.pid; true"; [ -S "$S" ] && ssh -S "$S" -O exit $H 2>/dev/null || true
[ "${1:-}" = apagar ] && { echo apagado; exit; }
ssh $H "mkdir -p $E/repo_ui"; (cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo_ui 2>/dev/null"
scp -q "$R/scripts/ensayo_distribuidora/pantallas/api.py" $H:$E/pantallas_api.py
P="psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres"
ssh $H "if [ '${1:-}' = nueva ] || ! $P -Atc \"select 1 from pg_database where datname='pantallas'\" | grep -q 1; then $P -c 'drop database if exists pantallas with (force)' -c 'create database pantallas template base_ensayo strategy file_copy'; fi
cd $E/repo_ui && (setsid ~/intelimarket/.venv/bin/python ../pantallas_api.py > ../pantallas.log 2>&1 < /dev/null & echo \$! > ../pantallas.pid)
for i in \$(seq 40); do curl -sf -o /dev/null localhost:8099/api/health && { echo listo; exit 0; }; sleep 1; done; tail -20 ~/$E/pantallas.log; exit 1"
ssh -f -N -M -S "$S" -L 8099:127.0.0.1:8099 $H
