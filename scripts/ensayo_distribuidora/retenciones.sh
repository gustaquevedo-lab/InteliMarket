#!/bin/bash
# Retenciones de IVA a proveedores de octubre a diciembre, contra la copia del legacy, en una base desechable.   retenciones.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/"{retenciones_datos,dia_real}.py $H:$E/
ssh $H "cd ~/$E/repo; P='psql -q -h 127.0.0.1 -p 5455 -U intelimarket'; (\$P postgres -c 'drop database if exists retenciones with (force)' -c 'create database retenciones template base_ensayo strategy file_copy' 2>/dev/null
  \$P retenciones -c \"insert into accounting_role_mappings(company_id,role_key,descripcion,account_code) select company_id,'retencion_iva_proveedores','Retencion de IVA a proveedores',codigo_legacy from general_ledger_accounts where codigo_legacy='2132' on conflict do nothing\") &
  ~/intelimarket/.venv/bin/python ../retenciones_datos.py ../retenciones.json 2>&1 | tail -5; wait
  ENSAYO_DB=retenciones timeout 140 ~/intelimarket/.venv/bin/python ../dia_real.py retenciones ../retenciones.json ../res_ret.json 2>&1 | grep -vE 'Warning|^ *(return|class|@)' | tail -70; \$P postgres -c 'drop database if exists retenciones with (force)'"
