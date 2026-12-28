"""11-14: quién cambió qué en los maestros. Las filas las escribe el disparador `anotar_cambio`; acá se firma la conexión y se consulta."""
import uuid

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from api.src.sales_orders import permisos

FIRMA = text("SELECT set_config('app.usuario', :u, true), set_config('app.empresa', :e, true)")


@event.listens_for(Session, "after_begin")
def _firmar_transaccion(session, transaction, connection):
    """La firma vale por transacción: se repite si la ruta confirma y sigue escribiendo."""
    if firma := session.info.get("firma"):
        connection.execute(FIRMA, firma)


async def firmar(db: AsyncSession, user: dict, metodo: str) -> None:
    """Lo que se cambie en los maestros queda a nombre de quien entró. Solo al escribir y en empresas con control estricto."""
    if metodo in ("GET", "HEAD", "OPTIONS") or not await permisos.regla_empresa(db, user["company_id"], permisos.CONTROL_ESTRICTO):
        return
    firma = {"u": str(user["id"]), "e": str(user["company_id"])}
    db.info["firma"] = firma
    await db.execute(FIRMA, firma)


# que consulta da el nombre de la ficha, y en que tabla esta el nombre de cada campo que guarda un identificador
FICHA = {
    "cliente": (("customers", "credit_accounts", "customer_credit_limits", "customer_price_rules"), "SELECT concat_ws(' ', codigo_legacy, razon_social) FROM customers WHERE id = h.registro"),
    "producto": (("products", "price_list_items", "sp_tiered_prices"), "SELECT concat_ws(' ', sku, nombre) FROM products WHERE id = h.registro"),
    "proveedor": (("suppliers",), "SELECT razon_social FROM suppliers WHERE id = h.registro"),
    "persona": (("employees",), "SELECT concat_ws(' ', codigo, nombre) FROM employees WHERE id = h.registro"),
    "usuario": (("users", "rbac_user_roles"), "SELECT nombre FROM users WHERE id = h.registro"),
    "rol": (("rbac_role_permissions",), "SELECT name FROM rbac_roles WHERE id = h.registro"),
}
NOMBRES = {
    "users": ("nombre", ("cobrador_id", "user_id")), "price_lists": ("nombre", ("price_list_id",)), "suppliers": ("razon_social", ("supplier_id",)),
    "warehouses": ("nombre", ("warehouse_id",)), "product_categories": ("nombre", ("category_id", "categoria_id")), "product_lines": ("nombre", ("linea_id",)),
    "rbac_roles": ("name", ("role_id",)), "rbac_permissions": ("name", ("permission_id",)),
}


async def listar(db: AsyncSession, company_id, tipo=None, registro=None, buscar=None, desde=None, hasta=None, limit=100, offset=0) -> dict:
    ficha = "CASE " + " ".join(f"WHEN h.tabla IN ({', '.join(repr(t) for t in tablas)}) THEN ({sql})" for tablas, sql in FICHA.values()) + " END"
    donde, p = ["h.company_id = :c"], {"c": str(company_id), "limit": limit, "offset": offset}
    if tipo:
        donde.append("h.tabla = ANY(:tablas)"); p["tablas"] = list(FICHA[tipo][0])
    if registro:
        donde.append("h.registro = :r"); p["r"] = str(registro)
    if desde:
        donde.append("h.created_at >= (CAST(:desde AS date))::timestamp AT TIME ZONE 'America/Asuncion'"); p["desde"] = desde
    if hasta:
        donde.append("h.created_at < (CAST(:hasta AS date) + 1)::timestamp AT TIME ZONE 'America/Asuncion'"); p["hasta"] = hasta
    filtro = ""
    if buscar:
        filtro = "WHERE ficha ILIKE :q OR usuario ILIKE :q"; p["q"] = f"%{buscar.strip()}%"
    filas = [dict(r) for r in (await db.execute(text(f"""
        SELECT *, count(*) OVER () AS total FROM (
            SELECT h.id, h.tabla, h.registro, h.renglon, h.accion, h.cambios, h.created_at, u.nombre AS usuario, {ficha} AS ficha
            FROM historial_cambios h LEFT JOIN users u ON u.id = h.usuario_id WHERE {' AND '.join(donde)}) x
        {filtro} ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset"""), p)).mappings()]
    total = filas[0]["total"] if filas else 0

    tabla_de = {campo: t for t, (_, campos) in NOMBRES.items() for campo in campos}
    ids: dict[str, set] = {}
    for f in filas:
        f["tipo"] = next(k for k, (tablas, _) in FICHA.items() if f["tabla"] in tablas)
        for campo, par in f["cambios"].items():
            if campo in tabla_de:
                ids.setdefault(tabla_de[campo], set()).update(v for v in par if v)
        if f["renglon"]:
            ids.setdefault({"rbac_role_permissions": "rbac_permissions", "rbac_user_roles": "rbac_roles"}.get(f["tabla"], "price_lists"), set()).add(str(f["renglon"]))
    nombres: dict[str, str] = {}
    for t, valores in ids.items():
        r = await db.execute(text(f"SELECT id::text, {NOMBRES[t][0]} FROM {t} WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": [uuid.UUID(v) for v in valores]})
        nombres.update({i: n for i, n in r.all()})
    for f in filas:
        f.pop("total")
        f["detalle"] = nombres.get(str(f.pop("renglon")))
        f["cambios"] = [{"campo": k, "antes": nombres.get(str(a), a), "despues": nombres.get(str(d), d)} for k, (a, d) in sorted(f["cambios"].items())]
    return {"total": total, "items": filas}
