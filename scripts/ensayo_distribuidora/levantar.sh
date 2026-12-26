#!/bin/bash
# Levanta la copia de ensayo (127.0.0.1:5455) desde el ultimo respaldo. No toca la base real.
#   levantar.sh            crea la copia (una vez)     levantar.sh nueva    vuelve a la foto inicial
#   levantar.sh borrar     apaga y borra la copia
set -euo pipefail
D=$HOME/casa-gonzalito/ensayo_pg; B=/usr/lib/postgresql/18/bin; P="-h 127.0.0.1 -p 5455 -U intelimarket"
case "${1:-}" in
borrar) "$B/pg_ctl" -D "$D/data" -m immediate stop || true; rm -rf "$D"; echo borrada; exit;;
nueva) psql -q $P postgres -c "drop database if exists intelimarket with (force)" -c "create database intelimarket template base_ensayo strategy file_copy"; echo lista; exit;;
esac
[ -e "$D/data" ] && { echo "ya existe: usar 'nueva' o 'borrar'"; exit 1; }
ss -ltn | grep -q ":5455 " && { echo "puerto 5455 ocupado"; exit 1; }
F=$(ls -t "$HOME"/backups-distribuidora/backup_public_*.dump | head -1); mkdir -p "$D/sock" "$D/data"; chmod 700 "$D" "$D/data"
"$B/initdb" -D "$D/data" -U intelimarket --auth=trust -E UTF8 --locale=C.UTF-8 >/dev/null
cat >> "$D/data/postgresql.conf" <<C
port=5455
listen_addresses='127.0.0.1'
unix_socket_directories='$D/sock'
shared_buffers=1GB
maintenance_work_mem=512MB
max_wal_size=8GB
fsync=off
synchronous_commit=off
full_page_writes=off
autovacuum=off
C
"$B/pg_ctl" -D "$D/data" -l "$D/pg.log" -w start >/dev/null
psql -q $P postgres -c "create database base_ensayo"; nice "$B/pg_restore" $P -d base_ensayo -j 6 --no-owner --no-privileges "$F" 2>"$D/restore.err" || true
psql -q $P base_ensayo -c "update customers set telefono=null,email=null" -c "update users set telefono=null" -c "analyze"
for t in webhook_deliveries whatsapp_configs integration_configs intelifact_configs sueldok_sync_config payment_integration_configs; do psql -q $P base_ensayo -c "delete from $t"; done
"$0" nueva; echo "respaldo $(basename "$F"); $(du -sh "$D/data" | cut -f1); errores: $(grep -c error: "$D/restore.err" || true)"
