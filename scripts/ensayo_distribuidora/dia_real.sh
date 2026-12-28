#!/bin/bash
# Repite el dia real en la copia con el codigo de esta carpeta y baja el resultado (sin datos de clientes).  uso: dia_real.sh [cargas|cajas]
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg; partes=${1:-"cargas cajas"}
ssh $H "mkdir -p $E/repo"; (cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude=.venv --exclude='._*' api/src scripts/migracion_casa_gonzalito/sync_incremental.py) | ssh $H "tar xf - -C $E/repo 2>/dev/null"
scp -q "$R/scripts/ensayo_distribuidora/dia_real.py" $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres'; for p in $partes; do ( \$P -c \"drop database if exists dia_\$p with (force)\" -c \"create database dia_\$p template base_ensayo strategy file_copy\"; ENSAYO_PERFIL=${ENSAYO_PERFIL:-} ENSAYO_RECHAZOS=${ENSAYO_RECHAZOS:-} ENSAYO_LIMITE=${ENSAYO_LIMITE:-110} ENSAYO_DB=dia_\$p timeout 170 ~/intelimarket/.venv/bin/python ../dia_real.py \$p ~/casa-gonzalito/dias/2026-12-23.json ../res_\$p.json > ../res_\$p.txt 2>&1 ) & done; wait; for p in $partes; do echo \"== \$p\"; grep -vE '^ *(warn|/|return|Pydantic)|Warning' ../res_\$p.txt | tail -75; psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres -c \"drop database if exists dia_\$p with (force)\"; done"
# con las dos partes: pasa el resultado a los procesos del panel
[ "$partes" = "cargas cajas" ] || exit 0
V=$(git -C "$R" rev-parse --short HEAD); git -C "$R" diff --quiet HEAD -- api/src scripts || V="$V con cambios sin guardar"
scp -q "$R/scripts/ensayo_distribuidora/reglas_dia_real.py" $H:$E/; echo "== panel"
ssh $H "cd ~/$E && ~/intelimarket/.venv/bin/python reglas_dia_real.py res_cargas.json res_cajas.json '$V' panel.json"
scp -q $H:$E/panel.json "$R/docs/legacy-gonzalito/tablero/dia_real.json"; python3 "$R/docs/legacy-gonzalito/tablero/centro.py" pruebas "$R/docs/legacy-gonzalito/tablero/dia_real.json"
