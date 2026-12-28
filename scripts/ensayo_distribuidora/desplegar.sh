#!/bin/bash
# espera a que pase el conector horario, actualiza, reinicia de a una instancia y publica la pantalla
while m=$((10#$(date +%M))); [ $m -lt 2 ] || [ $m -gt 45 ] || pgrep -f sync_incremental.py >/dev/null; do sleep 15; done
set -e; cd ~/intelimarket; git pull -q --ff-only; git log --oneline -1
espera() { for i in $(seq 60); do [ "$(curl -s -o /dev/null -w "%{http_code}" 127.0.0.1:$1/api/health)" = 200 ] && { echo "$1 ok"; return 0; }; sleep 1; done; echo "$1 NO RESPONDE"; return 1; }
sudo -n systemctl restart intelimarket-api-2.service; sleep 2; espera 8010
sudo -n systemctl restart intelimarket-api.service; sleep 2; espera 8000
bash deploy-ui.sh 2>&1 | tail -1
echo FIN $(date)
