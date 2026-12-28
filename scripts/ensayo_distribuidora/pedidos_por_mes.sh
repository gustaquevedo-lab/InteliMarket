#!/bin/bash
# Pedidos (01-28): cantidad, líneas e importe por mes contra vpedidos. En el servidor: bash pedidos_por_mes.sh "comando psql -Atc" [desde] [hasta]
PG="$1"; D="${2:-2016-01-01}"; H="${3:-2026-12-24}"
cd ~/casa-gonzalito/auditoria_dic
./leg "SELECT LEFT(v.FECHA,7), COUNT(DISTINCT v.CODICLIE,v.CODIFUNC,v.FECHA,v.REF), COUNT(*), CAST(SUM(ROUND(v.SUBTOTAL)) AS SIGNED) FROM vpedidos v JOIN productos p ON p.CODIGO=v.CODIPROD JOIN clientes c ON c.IDCLIENTES=v.CODICLIE WHERE v.FECHA BETWEEN '$D' AND '$H' AND v.CODIPROD<>'-1' AND v.CAN>0 GROUP BY 1" | tail -n +2 | tr '\t' '|' | sort > /tmp/pm_leg
$PG "SELECT to_char(o.fecha AT TIME ZONE 'America/Asuncion','YYYY-MM'), count(DISTINCT o.id), count(*), sum(i.total)::bigint FROM sales_orders o JOIN sales_order_items i ON i.order_id=o.id WHERE o.origen='app_movil' AND o.fecha >= '$D 00:00-03' AND (o.fecha AT TIME ZONE 'America/Asuncion')::date <= '$H' GROUP BY 1" | sort > /tmp/pm_im
echo "meses: $(wc -l < /tmp/pm_leg)  iguales: $(comm -12 /tmp/pm_leg /tmp/pm_im | wc -l)"; echo "columbia: $(awk -F'|' '{a+=$2;b+=$3;c+=$4}END{printf "%d pedidos %d lineas %.0f",a,b,c}' /tmp/pm_leg)  aca: $(awk -F'|' '{a+=$2;b+=$3;c+=$4}END{printf "%d pedidos %d lineas %.0f",a,b,c}' /tmp/pm_im)"
diff /tmp/pm_leg /tmp/pm_im | head -${4:-30}
