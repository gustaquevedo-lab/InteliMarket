#!/bin/bash
# Repite en la copia los traslados y conteos reales del legacy (06-07, 06-09) y las compras de diciembre (07-01/03/15/16).  uso: semana_stock.sh ["traslados conteos compras"]
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg; partes=${1:-"traslados conteos compras"}
ssh $H "mkdir -p $E/repo"; (cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude=.venv --exclude='._*' api/src scripts/migracion_casa_gonzalito/sync_incremental.py) | ssh $H "tar xf - -C $E/repo 2>/dev/null"
scp -q "$R"/scripts/ensayo_distribuidora/{dia_real,extraer_stock,extraer_compras}.py $H:$E/
ssh $H "cd ~/$E/repo; J=~/casa-gonzalito/dias/stock.json; [ -s \$J ] || ~/intelimarket/.venv/bin/python ../extraer_stock.py 2026-12-10 2026-10-01 \$J; K=~/casa-gonzalito/dias/compras.json; [ -s \$K ] || ~/intelimarket/.venv/bin/python ../extraer_compras.py 2026-12-01 2026-12-31 \$K
P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; for p in $partes; do ( \$P -c \"drop database if exists dia_\$p with (force)\" -c \"create database dia_\$p template base_ensayo strategy file_copy\"; ENSAYO_LIMITE=${ENSAYO_LIMITE:-150} ENSAYO_DB=dia_\$p timeout 200 ~/intelimarket/.venv/bin/python ../dia_real.py \$p \$([ \$p = compras -o \$p = recepciones ] && echo \$K || echo \$J) ../res_\$p.json > ../res_\$p.txt 2>&1; \$P -c \"drop database dia_\$p with (force)\" ) & done; wait; for p in $partes; do echo \"== \$p\"; grep -v Warning ../res_\$p.txt; done"
