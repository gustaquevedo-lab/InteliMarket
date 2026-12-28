#!/bin/bash
# Autorizacion de cheques, anulacion de cobros, ficha de credito y diario a Excel contra la copia del legacy; cada parte en su base.   creditos.sh ["cheques ficha diario"]
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg; partes=${1:-"cheques ficha diario"}
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/creditos.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'
for p in $partes; do \$P -c \"drop database if exists cred_\$p with (force)\" -c \"create database cred_\$p template base_ensayo strategy file_copy\" 2>/dev/null; done
for p in $partes; do (DATABASE_URL=postgresql+asyncpg://intelimarket@127.0.0.1:5455/cred_\$p timeout 170 ~/intelimarket/.venv/bin/python ../creditos.py \$p > ../res_cred_\$p.txt 2>&1 || true; \$P -c \"drop database if exists cred_\$p with (force)\") & done; wait
for p in $partes; do echo \"== \$p\"; grep -vE '^ *(warn|/|return|Pydantic|class |@)|Warning' ../res_cred_\$p.txt | cut -c1-900 | tail -40; done"
