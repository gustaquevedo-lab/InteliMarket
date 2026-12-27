"""Precio especial por cliente (01-05): porcentaje sobre el precio de su lista. Positivo es recargo, negativo descuento.

Una sola regla por linea del pedido: manda la del producto, despues la de la linea y despues la del proveedor.
"""

import uuid
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from api.src.common.money import gs


def aplicar(precio: Decimal, porcentaje: Decimal | None) -> Decimal:
    return gs(precio * (100 + porcentaje) / 100) if porcentaje else precio


async def porcentajes(db, company_id, customer_id, product_ids: list) -> dict:
    """{producto: porcentaje} de los productos que tienen precio especial para ese cliente."""
    rows = (await db.execute(text("""
        SELECT DISTINCT ON (p.id) p.id, r.porcentaje
        FROM customer_price_rules r
        JOIN products p ON p.id = ANY(:pids) AND (r.product_id = p.id OR r.linea_id = p.linea_id OR r.supplier_id = p.supplier_id)
        WHERE r.company_id = :c AND r.customer_id = :cli
        ORDER BY p.id, (r.product_id IS NULL), (r.linea_id IS NULL)"""),
        {"c": str(company_id), "cli": str(customer_id), "pids": product_ids})).fetchall()
    return {pid: Decimal(str(pct)) for pid, pct in rows}


async def porcentajes_de_clientes(db, company_id, customer_ids: list, product_ids: list) -> dict[str, dict[str, float]]:
    """{cliente: {producto: porcentaje}} para el celular; mismo orden de reglas que `porcentajes`."""
    rows = (await db.execute(text("""
        SELECT DISTINCT ON (r.customer_id, p.id) r.customer_id::text, p.id::text, r.porcentaje::float
        FROM customer_price_rules r
        JOIN products p ON p.id = ANY(:pids) AND (r.product_id = p.id OR r.linea_id = p.linea_id OR r.supplier_id = p.supplier_id)
        WHERE r.company_id = :c AND r.customer_id = ANY(:clis)
        ORDER BY r.customer_id, p.id, (r.product_id IS NULL), (r.linea_id IS NULL)"""),
        {"c": str(company_id), "clis": customer_ids, "pids": product_ids})).fetchall()
    out: dict[str, dict[str, float]] = {}
    for cli, pid, pct in rows:
        out.setdefault(cli, {})[pid] = pct
    return out


async def listar(db, company_id: str, customer_id: str | None = None) -> list[dict]:
    rows = (await db.execute(text("""
        SELECT r.id::text AS id, r.customer_id::text AS customer_id, c.razon_social AS cliente, c.codigo_legacy AS cliente_codigo,
               r.porcentaje::float AS porcentaje,
               CASE WHEN r.product_id IS NOT NULL THEN 'producto' WHEN r.linea_id IS NOT NULL THEN 'linea' ELSE 'proveedor' END AS alcance,
               COALESCE(p.nombre, l.nombre, s.razon_social) AS nombre, p.sku
        FROM customer_price_rules r JOIN customers c ON c.id = r.customer_id
        LEFT JOIN products p ON p.id = r.product_id LEFT JOIN product_lines l ON l.id = r.linea_id
        LEFT JOIN suppliers s ON s.id = r.supplier_id
        WHERE r.company_id = :c AND (CAST(:cli AS uuid) IS NULL OR r.customer_id = CAST(:cli AS uuid))
        ORDER BY c.razon_social, alcance, nombre"""), {"c": company_id, "cli": customer_id})).fetchall()
    return [dict(r._mapping) for r in rows]


async def crear(db, company_id: str, data, user_id: str) -> dict:
    rid = str(uuid.uuid4())
    columna = {"producto": "product_id", "linea": "linea_id", "proveedor": "supplier_id"}[data.alcance]
    try:
        await db.execute(text(f"""
            INSERT INTO customer_price_rules (id, company_id, customer_id, {columna}, porcentaje, created_by)
            VALUES (:id, :c, :cli, :ref, :pct, :u)"""),
            {"id": rid, "c": company_id, "cli": str(data.customer_id), "ref": str(data.referencia_id), "pct": data.porcentaje, "u": user_id})
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        if "ux_customer_price_rules_alcance" in str(e):
            raise HTTPException(409, "Ese cliente ya tiene un precio especial para lo mismo: quitá el anterior")
        raise HTTPException(400, "Cliente, producto, línea o proveedor inexistente")
    return {"id": rid}


async def quitar(db, company_id: str, regla_id: str) -> None:
    r = await db.execute(text("DELETE FROM customer_price_rules WHERE id = :id AND company_id = :c"), {"id": regla_id, "c": company_id})
    if not r.rowcount:
        raise HTTPException(404, "Precio especial no encontrado")
    await db.commit()
