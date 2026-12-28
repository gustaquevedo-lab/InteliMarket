#!/bin/bash
# Quien puede tocar el credito (02-12) y el asiento del cierre de actividades contra el legacy (09-01), cada uno en su base desechable.   permisos_actividades.sh
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"; scp -q "$R/scripts/ensayo_distribuidora/dia_real.py" $H:$E/
ssh $H "bash -s" <<'S'
cd ~/casa-gonzalito/ensayo_pg/repo
~/intelimarket/.venv/bin/python - <<'P'
import json, os, pymysql
c = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True).cursor()
c.execute("SELECT DATE_FORMAT(FECHADOC,'%Y%m'), IDCODICUENT, MONTO, CONCEPTO FROM assiento WHERE FECHADOC BETWEEN '2026-09-30' AND '2026-11-30' AND DH=0 AND IDCODICUENT IN (1151,11512,11517,11519) AND (CONCEPTO LIKE 'Retorno Paresa%' OR CONCEPTO LIKE 'Desc. A Recuperar %-%')")
contra = {"1151": "3131", "11512": "31312", "11517": "31315", "11519": "31320"}; r = [(k, str(a), contra[str(a)], int(m)) for k, a, m, _ in c.fetchall()]
json.dump(dict(retornos=r), open("../retornos.json", "w")); print("comprobantes de fin de mes:", len(r))
P
# la base de ensayo no trae los descuentos aplicados: se leen de la base en uso (solo lectura) y se cargan en la desechable
(cd ~/casa-gonzalito/auditoria_dic && ./im "\\copy (SELECT p.id,p.company_id,p.actividad_id,p.sale_id,p.descuento_monto,p.unidades_bonificadas,p.valor FROM actividad_aplicaciones p JOIN actividades a ON a.id=p.actividad_id WHERE a.ciclo BETWEEN '202609' AND '202611') TO STDOUT") > ../aplicaciones.tsv; wc -l < ../aplicaciones.tsv
uno() { psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres -c "drop database if exists $1 with (force)" -c "create database $1 template base_ensayo strategy file_copy" 2>/dev/null
  [ $2 = actividades ] && psql -q -h 127.0.0.1 -p 5455 -U intelimarket $1 -c "create temp table t(id uuid,c uuid,a uuid,s uuid,d numeric,u numeric,v numeric)" -c "\\copy t from ../aplicaciones.tsv" -c "insert into actividad_aplicaciones(id,company_id,actividad_id,sale_id,descuento_monto,unidades_bonificadas,valor) select t.* from t join actividades x on x.id=t.a on conflict do nothing"
  ENSAYO_DB=$1 timeout 110 ~/intelimarket/.venv/bin/python ../dia_real.py $2 ../retornos.json ../res_$2.json 2>&1 | grep -vE 'arn|^ *(return|class|@)' | tail -50; psql -q -h 127.0.0.1 -p 5455 -U intelimarket postgres -c "drop database if exists $1 with (force)"; }
uno permisos_ens permisos & uno actividades_ens actividades & wait
S
