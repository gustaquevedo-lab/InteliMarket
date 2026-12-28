#!/bin/bash
# Aplica UNA migracion a la base en uso, con respaldo de las tablas que toca. Alembic no funciona (falta un archivo viejo): se hace asi.
#   migrar_produccion.sh api/alembic/versions/ARCHIVO.py tabla1 [tabla2 ...]             solo comprueba, no escribe
#   migrar_produccion.sh --aplicar api/alembic/versions/ARCHIVO.py tabla1 [tabla2 ...]   respalda y aplica
# Antes: aplicarla a la copia (GUIA_DE_TRABAJO.md, "Migraciones"). Despues: recien ahi subir el codigo que la necesita.
set -euo pipefail
A=no; [ "${1:-}" = --aplicar ] && { A=si; shift; }
F=${1:?falta el archivo}; shift; [ $# -gt 0 ] || { echo "falta nombrar las tablas que se respaldan"; exit 1; }
[ -f "$F" ] || { echo "no existe $F"; exit 1; }
for t in "$@"; do [[ $t =~ ^[a-z_0-9]+$ ]] || { echo "tabla rara: $t"; exit 1; }; done
v() { grep -E "^$1\b" "$F" | head -1 | grep -oE "[\"'][0-9a-z_]+[\"']" | tr -d "\"'"; }
R=$(v revision); D=$(v down_revision); [ -n "$R" ] && [ -n "$D" ] || { echo "no encuentro revision y down_revision"; exit 1; }
H=intellihouse@minisforum-ia; N=$(basename "$F"); [[ $N =~ ^[A-Za-z0-9_]+\.py$ ]] || { echo "nombre raro: $N"; exit 1; }
scp -q "$F" "$H:casa-gonzalito/ensayo_pg/repo/mig/$N"
ssh $H "bash -s -- $A $N $R $D $*" <<'X'
set -euo pipefail; A=$1 N=$2 R=$3 D=$4; shift 4; E=~/casa-gonzalito/ensayo_pg
C=$(psql -Atq -h 127.0.0.1 -p 5455 -U intelimarket base_ensayo -c "select version_num from alembic_version")
cd ~/intelimarket; U=$(grep -E '^DATABASE_URL=' .env | cut -d= -f2- | tr -d '"' | sed 's#^postgresql+asyncpg#postgresql#')
P=$(psql -Atq "$U" -c "select version_num from alembic_version")
esta() { grep -qx "$2" <<< "$1"; }   # alembic_version guarda varias filas; la que avanza es la mayor
echo "copia: $(sort <<< "$C" | tail -1) | en uso: $(sort <<< "$P" | tail -1) | esta migracion: $D -> $R"
esta "$P" "$R" && { echo "ya estaba aplicada"; exit 0; }
esta "$P" "$D" || { echo "ALTO: la base en uso no esta en $D"; exit 1; }
[[ $(sort <<< "$C" | tail -1) < $R ]] && { echo "ALTO: primero aplicala a la copia"; exit 1; }
T=""; for t in "$@"; do [ -n "$(psql -Atq "$U" -c "select to_regclass('public.$t')")" ] && T="$T -t public.$t" || echo "tabla nueva, sin respaldo: $t"; done
[ "$A" = si ] || { echo "comprobado; con --aplicar se ejecuta"; exit 0; }
B=~/backups-distribuidora/antes_${R}_$(date +%Y%m%d_%H%M).sql.gz
pg_dump "$U" -t public.alembic_version $T | gzip > "$B"; ls -la "$B" | awk '{print "respaldo",$5,$9}'
PGOPTIONS='-c lock_timeout=8000' .venv/bin/python $E/migrar.py "$(echo "$U" | sed 's#^postgresql:#postgresql+psycopg:#')" $E/repo/mig/$N 2>&1 | sed 's#//[^@]*@#//***@#g' | tail -4
esta "$(psql -Atq "$U" -c "select version_num from alembic_version")" "$R" && echo "LISTO: $R" || { echo "NO QUEDO APLICADA"; exit 1; }
X
