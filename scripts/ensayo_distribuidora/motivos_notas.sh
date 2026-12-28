#!/bin/bash
# Motivos de las notas de credito de 2026 y las cajas de diciembre con descuentos, contra el legacy (03-18, 03-20, 03-21).   motivos_notas.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/dia_real.py" "$R/scripts/ensayo_distribuidora/motivos_notas_datos.py" "$R/scripts/ensayo_distribuidora/sync_desde_copia.py" $H:$E/
ssh $H "bash -s" <<'S'
cd ~/casa-gonzalito/ensayo_pg/repo; PY=~/intelimarket/.venv/bin/python; B=notas_ens
P() { psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres "$@"; }
$PY ../motivos_notas_datos.py ../motivos_notas.json & 
P -c "drop database if exists $B with (force)" -c "create database $B template base_ensayo strategy file_copy" 2>/dev/null
t=$SECONDS; $PY ../sync_desde_copia.py --base=$B --once=notas 2>&1 | grep -E "devoluciones|motivos|rror" ; $PY ../sync_desde_copia.py --base=$B --once=motivos_nc 2>&1 | grep -E "devoluciones|motivos|rror"; echo "conector: $((SECONDS-t)) s"; wait
ENSAYO_DB=$B timeout 110 $PY ../dia_real.py notas ../motivos_notas.json ../res_notas.json 2>&1 | grep -vE 'arn|^ *(return|class|@)' | tail -60
P -c "drop database if exists $B with (force)"
S
