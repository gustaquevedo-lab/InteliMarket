#!/bin/bash
# Depositos y faltantes reales desde octubre, y lo que un vendedor no puede escribir; cada parte en su base desechable.   tesoreria.sh ["depositos faltantes maestros"]
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg; partes=${1:-"depositos faltantes maestros"}
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R"/scripts/ensayo_distribuidora/{dia_real,extraer_tesoreria}.py $H:$E/
ssh $H "cd ~/$E/repo; ~/intelimarket/.venv/bin/python ../extraer_tesoreria.py; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'
for p in $partes; do \$P -c \"drop database if exists tes_\$p with (force)\" -c \"create database tes_\$p template base_ensayo strategy file_copy\" 2>/dev/null; done
for p in $partes; do (ENSAYO_LIMITE=250 ENSAYO_DB=tes_\$p timeout 280 ~/intelimarket/.venv/bin/python ../dia_real.py \$p ../tesoreria.json ../res_\$p.json > ../res_\$p.txt 2>&1; \$P -c \"drop database if exists tes_\$p with (force)\") & done; wait
for p in $partes; do echo \"== \$p\"; grep -vE '^ *(warn|/|return|Pydantic|class |@)|Warning' ../res_\$p.txt | tail -${LINEAS:-90}; done"
