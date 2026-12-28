#!/bin/bash
# 09-14: repite el día real en copias descartables y rehace desde el documento cada asiento propio.  uso: regenerar.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude=.venv --exclude='._*' api/src) | ssh $H "tar xf - -C $E/repo 2>/dev/null"
scp -q "$R/scripts/ensayo_distribuidora/"{dia_real,regenerar}.py $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; for p in \${PARTES:-cajas compras}; do D=~/casa-gonzalito/dias/2026-12-23.json; [ \$p = compras ] && D=~/casa-gonzalito/dias/compras.json; \$P -c \"drop database if exists reg_\$p with (force)\" -c \"create database reg_\$p template base_ensayo strategy file_copy\"; ENSAYO_LIMITE=130 ENSAYO_DB=reg_\$p timeout 170 ~/intelimarket/.venv/bin/python ../dia_real.py \$p \$D /tmp/reg_\$p.json > /tmp/reg_\$p.txt 2>&1 || true; echo \"== \$p \$(tail -1 /tmp/reg_\$p.txt | cut -c1-120)\"; timeout 170 ~/intelimarket/.venv/bin/python ../regenerar.py reg_\$p 2>&1 | tail -30 | cut -c1-700; \$P -c \"drop database if exists reg_\$p with (force)\"; done"
