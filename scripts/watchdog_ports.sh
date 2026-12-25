#!/usr/bin/env bash
# Mata sueltos en 8000/8010 y asegura que systemd tenga el control
SYSTEMCTL=/usr/bin/systemctl

for port in 8000 8010; do
    # Obtener PID en el puerto
    pid=$(ss -tlnp "sport = :$port" 2>/dev/null | awk '/LISTEN/{match($0,/pid=([0-9]+)/,m); if(m[1]) print m[1]}' | head -1)
    [ -z "$pid" ] && continue

    # Ver si es de systemd (systemd pone INVOCATION_ID en /proc/$pid/environ)
    if ! grep -q INVOCATION_ID /proc/$pid/environ 2>/dev/null; then
        echo "$(date): killing suelto PID=$pid en :$port"
        kill "$pid" 2>/dev/null || true
        sleep 2
    fi
done

# Asegurar que los servicios estén activos
for svc in intelimarket-api intelimarket-api-2; do
    if ! $SYSTEMCTL is-active --quiet "$svc"; then
        echo "$(date): restarting $svc"
        sudo $SYSTEMCTL restart "$svc"
    fi
done
