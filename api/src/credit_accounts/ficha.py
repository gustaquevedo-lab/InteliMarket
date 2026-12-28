"""Ficha para decidir el crédito (regla 02-14, Limcont.exe): lo que debe, lo que pagó y lo que compra el cliente."""

from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs
from api.src.credit_accounts.models import pedidos_abiertos_sql
from api.src.inteliforce.service import hoy_paraguay
from api.src.sales_orders import permisos

TIPOS = {"cheque": "Cheque a plazo", "devuelto": "Cheque devuelto", "pagare": "Pagaré", "factura": "Factura"}


async def _filas(db: AsyncSession, sql: str, **p) -> list[dict]:
    return [dict(r._mapping) for r in (await db.execute(text(sql), p)).fetchall()]


async def ficha_credito(db: AsyncSession, company_id: str, customer_id: str) -> dict | None:
    hoy: date = hoy_paraguay()
    p = {"c": str(company_id), "k": str(customer_id)}
    cab = await _filas(db, f"""
        SELECT c.id::text AS customer_id, c.razon_social, c.ruc, c.codigo_legacy AS codigo,
               upper(COALESCE(a.tipo_credito, 'N')) AS tipo_credito, COALESCE(a.limite_credito, 0)::bigint AS limite, a.dias_plazo,
               c.credito_preventa_habilitado AS preventa_habilitada, {pedidos_abiertos_sql('a')}::bigint AS pedidos_abiertos
        FROM customers c LEFT JOIN credit_accounts a ON a.customer_id = c.id AND a.company_id = c.company_id
        WHERE c.id = :k AND c.company_id = :c LIMIT 1""", **p)
    if not cab:
        return None
    if not await permisos.regla_empresa(db, company_id, permisos.CONTROL_ESTRICTO):
        cab[0]["preventa_habilitada"] = None  # solo la controla la empresa con control estricto
    documentos = await _filas(db, """
        SELECT 'factura' AS tipo, numero_documento AS numero, fecha_vencimiento AS vence, saldo_pendiente::bigint AS saldo
        FROM accounts_receivable WHERE company_id = :c AND customer_id = :k AND estado IN ('pendiente', 'parcial') AND saldo_pendiente <> 0
        UNION ALL
        SELECT CASE WHEN tipo = 'pagare' THEN 'pagare' WHEN estado = 'rechazado' THEN 'devuelto' ELSE 'cheque' END,
               numero, fecha_vencimiento, (monto - COALESCE(monto_cobrado, 0))::bigint
        FROM checks WHERE company_id = :c AND customer_id = :k AND monto > COALESCE(monto_cobrado, 0)
          AND ((tipo = 'cheque' AND estado = 'cartera' AND COALESCE(es_diferido, true)) OR (tipo = 'cheque' AND estado = 'rechazado')
               OR (tipo = 'pagare' AND estado IN ('cartera', 'depositado', 'pendiente')))
        ORDER BY vence NULLS LAST, numero""", **p)
    totales = dict.fromkeys(TIPOS, 0)
    for d in documentos:
        totales[d["tipo"]] += int(d["saldo"])
        d["atraso"] = max(0, (hoy - d["vence"]).days) if d["vence"] else 0
        d["nombre"] = TIPOS[d["tipo"]]
    # sin fecha de pago es un documento que el sistema anterior borró y volvió a cargar con otro monto: no lo pagó
    cobrados = await _filas(db, """
        SELECT * FROM (
            SELECT a.numero_documento AS numero, a.monto_original::bigint AS monto, a.fecha_vencimiento AS vence,
                   GREATEST((SELECT MAX(rp.fecha) FROM receivable_payment_allocations x JOIN receivable_payments rp ON rp.id = x.receivable_payment_id
                             WHERE x.accounts_receivable_id = a.id AND COALESCE(rp.anulado, false) = false),
                            (SELECT MAX(h.fecha_pago) FROM accounts_receivable_payments h WHERE h.receivable_id = a.id)) AS pagado
            FROM accounts_receivable a WHERE a.company_id = :c AND a.customer_id = :k AND a.estado = 'pagado') p
        WHERE pagado IS NOT NULL ORDER BY vence DESC NULLS LAST LIMIT 10""", **p)
    for d in cobrados:
        d["atraso"] = max(0, (d["pagado"] - d["vence"]).days) if d["vence"] else None
    trimestres = await _filas(db, """
        SELECT EXTRACT(year FROM f)::int AS anho, EXTRACT(quarter FROM f)::int AS trimestre, SUM(total) FILTER (WHERE NOT nota)::bigint AS total,
               COUNT(*) FILTER (WHERE NOT nota)::int AS facturas, COALESCE(SUM(abs(total)) FILTER (WHERE nota), 0)::bigint AS devuelto
        FROM (SELECT (fecha AT TIME ZONE 'America/Asuncion')::date AS f, total, COALESCE(tipo_comprobante, '') = 'notacredito' AS nota FROM sales
              WHERE company_id = :c AND customer_id = :k AND estado NOT IN ('anulado', 'cancelado', 'pendiente_aprobacion')
                AND fecha >= make_date(:a, 1, 1)::timestamp AT TIME ZONE 'America/Asuncion') s
        GROUP BY 1, 2 ORDER BY 1, 2""", a=hoy.year - 1, **p)
    for t in trimestres:
        t["total"] = int(t["total"] or 0)
        t["promedio_mes"] = int(gs(t["total"] / 3))
    productos = await _filas(db, """
        SELECT pr.sku, pr.nombre, SUM(i.cantidad)::float AS cantidad, SUM(i.total)::bigint AS total
        FROM sale_items i JOIN sales s ON s.id = i.sale_id JOIN products pr ON pr.id = i.product_id
        WHERE s.company_id = :c AND s.customer_id = :k AND COALESCE(s.tipo_comprobante, '') <> 'notacredito' AND s.estado NOT IN ('anulado', 'cancelado', 'pendiente_aprobacion')
          AND s.fecha >= now() - interval '90 days'
        GROUP BY 1, 2 ORDER BY 4 DESC NULLS LAST LIMIT 15""", **p)
    deuda = sum(totales.values())
    return {**cab[0], "deuda": deuda, "disponible": int(cab[0]["limite"]) - deuda - int(cab[0]["pedidos_abiertos"]), "totales": totales, "documentos": documentos,
            "atraso_maximo": max((d["atraso"] for d in documentos), default=0), "cobrados": cobrados,
            "trimestres": trimestres, "productos": productos}
