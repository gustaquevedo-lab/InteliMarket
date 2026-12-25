"""Servicio de configuración, simulación y auditoría de Cargos Logísticos en Columbia MySQL."""

import asyncio
import os
from decimal import Decimal, ROUND_HALF_UP

import pymysql
import pymysql.cursors

from api.src.common.money import iva_incluido


def _mysql_cfg() -> dict:
    """Retorna configuración de conexión hacia Columbia (por defecto apunta al sandbox Minisforum)."""
    return {
        "host": os.getenv("COLUMBIA_CARGO_MYSQL_HOST", "127.0.0.1"),
        "port": int(os.getenv("COLUMBIA_CARGO_MYSQL_PORT", "3307")),
        "user": os.getenv("COLUMBIA_CARGO_MYSQL_USER", "root"),
        "password": os.getenv("COLUMBIA_CARGO_MYSQL_PASSWORD", "sandbox_root"),
        "database": os.getenv("COLUMBIA_CARGO_MYSQL_DB", "columbia"),
        "charset": "latin1",
        "connect_timeout": 5,
        "cursorclass": pymysql.cursors.DictCursor,
    }


def _connect():
    return pymysql.connect(**_mysql_cfg())


def _target_meta() -> dict:
    cfg = _mysql_cfg()
    is_prod = cfg["host"] == "192.168.1.103"
    return {
        "target_host": cfg["host"],
        "target_port": cfg["port"],
        "target_env": "PRODUCCION" if is_prod else "SANDBOX",
    }


def _get_config_sync() -> dict:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM im_cargo_config WHERE id = 1 LIMIT 1")
        row = cur.fetchone()
        if not row:
            raise ValueError("im_cargo_config id=1 no inicializada en Columbia")
        row["activo"] = bool(row["activo"])
        row.update(_target_meta())
        return row
    finally:
        conn.close()


def _update_config_sync(activo: bool, porcentaje_default: Decimal, updated_by: str | None) -> dict:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE im_cargo_config SET activo = %s, porcentaje_default = %s, updated_at = NOW(), updated_by = %s WHERE id = 1",
            (1 if activo else 0, float(porcentaje_default), updated_by or "intelimarket"),
        )
        conn.commit()
    finally:
        conn.close()
    return _get_config_sync()


def _normalize_clientes_csv(data: dict) -> str | None:
    ids: list[str] = []
    if data.get("clientes_ids"):
        for cid in data["clientes_ids"]:
            s = str(cid).strip()
            if s and s not in ids:
                ids.append(s)
    elif data.get("id_cliente"):
        for part in str(data["id_cliente"]).split(","):
            s = part.strip()
            if s and s not in ids:
                ids.append(s)
    return ",".join(ids) if ids else None


def _enrich_reglas_clientes(cur, rows: list[dict]) -> list[dict]:
    all_ids: list[str] = []
    for r in rows:
        r["activo"] = bool(r["activo"])
        raw = str(r.get("id_cliente") or "").strip()
        cids = [x.strip() for x in raw.split(",") if x.strip()]
        r["clientes_ids"] = cids
        for cid in cids:
            if cid not in all_ids:
                all_ids.append(cid)

    names_map: dict[str, dict] = {}
    if all_ids:
        placeholders = ",".join(["%s"] * len(all_ids))
        cur.execute(
            f"SELECT IDCLIENTES AS id, RAZONSOCIAL AS nombre, RUC AS ruc FROM clientes WHERE IDCLIENTES IN ({placeholders})",
            tuple(all_ids),
        )
        for c in cur.fetchall():
            names_map[str(c["id"])] = {"id": str(c["id"]), "nombre": c["nombre"], "ruc": c.get("ruc")}

    for r in rows:
        r["clientes_detalle"] = [
            names_map.get(cid, {"id": cid, "nombre": f"Cliente #{cid}", "ruc": None})
            for cid in r["clientes_ids"]
        ]
    return rows


def _list_reglas_sync() -> list[dict]:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM im_cargo_reglas ORDER BY prioridad ASC, id ASC")
        rows = cur.fetchall()
        return _enrich_reglas_clientes(cur, rows)
    finally:
        conn.close()


def _create_regla_sync(data: dict) -> dict:
    conn = _connect()
    try:
        cur = conn.cursor()
        cli_csv = _normalize_clientes_csv(data)
        cur.execute(
            """
            INSERT INTO im_cargo_reglas
                (nombre, prioridad, id_cliente, grupo_cliente, id_tipo_venta, id_deposito,
                 canal, zona_ruta, localidad, monto_min, monto_max, porcentaje, activo, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
            """,
            (
                data["nombre"],
                data["prioridad"],
                cli_csv,
                data.get("grupo_cliente"),
                data.get("id_tipo_venta"),
                data.get("id_deposito"),
                data.get("canal", "ALL"),
                data.get("zona_ruta") or None,
                (data.get("localidad") or "").strip() or None,
                float(data["monto_min"]) if data.get("monto_min") is not None else None,
                float(data["monto_max"]) if data.get("monto_max") is not None else None,
                float(data["porcentaje"]),
                1 if data.get("activo", True) else 0,
            ),
        )
        new_id = cur.lastrowid
        conn.commit()
        cur.execute("SELECT * FROM im_cargo_reglas WHERE id = %s", (new_id,))
        row = cur.fetchone()
        return _enrich_reglas_clientes(cur, [row])[0]
    finally:
        conn.close()


def _update_regla_sync(regla_id: int, data: dict) -> dict | None:
    conn = _connect()
    try:
        cur = conn.cursor()
        cli_csv = _normalize_clientes_csv(data)
        cur.execute(
            """
            UPDATE im_cargo_reglas
               SET nombre = %s, prioridad = %s, id_cliente = %s, grupo_cliente = %s,
                   id_tipo_venta = %s, id_deposito = %s, canal = %s, zona_ruta = %s, localidad = %s,
                   monto_min = %s, monto_max = %s, porcentaje = %s, activo = %s, updated_at = NOW()
             WHERE id = %s
            """,
            (
                data["nombre"],
                data["prioridad"],
                cli_csv,
                data.get("grupo_cliente"),
                data.get("id_tipo_venta"),
                data.get("id_deposito"),
                data.get("canal", "ALL"),
                data.get("zona_ruta") or None,
                (data.get("localidad") or "").strip() or None,
                float(data["monto_min"]) if data.get("monto_min") is not None else None,
                float(data["monto_max"]) if data.get("monto_max") is not None else None,
                float(data["porcentaje"]),
                1 if data.get("activo", True) else 0,
                regla_id,
            ),
        )
        conn.commit()
        cur.execute("SELECT * FROM im_cargo_reglas WHERE id = %s", (regla_id,))
        row = cur.fetchone()
        if row:
            return _enrich_reglas_clientes(cur, [row])[0]
        return None
    finally:
        conn.close()


def _delete_regla_sync(regla_id: int) -> bool:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM im_cargo_reglas WHERE id = %s", (regla_id,))
        deleted = cur.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


def _simular_sync(payload: dict) -> dict:
    cfg = _get_config_sync()
    monto_base = int(Decimal(payload["monto_base"]).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if not cfg["activo"]:
        return {
            "activo": False,
            "regla_id": None,
            "regla_nombre": None,
            "porcentaje_aplicado": Decimal("0.00"),
            "monto_base": monto_base,
            "monto_cargo": 0,
            "iva_10": 0.0,
            "gravada_10": 0.0,
            "total_final": monto_base,
        }

    conn = _connect()
    try:
        cur = conn.cursor()
        grupo = payload.get("grupo_cliente")
        zona = payload.get("zona_ruta")
        localidad = (payload.get("localidad") or "").strip()
        if payload.get("id_cliente") and (grupo is None or not zona or not localidad):
            cur.execute("SELECT LISTA, ZONA, LOCALIDAD FROM clientes WHERE IDCLIENTES = %s LIMIT 1", (payload["id_cliente"],))
            cli = cur.fetchone()
            if cli:
                if grupo is None:
                    grupo = cli["LISTA"]
                if not zona:
                    zona = cli["ZONA"]
                if not localidad:
                    localidad = (cli.get("LOCALIDAD") or "").strip()

        cur.execute(
            """
            SELECT id, nombre, porcentaje
              FROM im_cargo_reglas
             WHERE activo = 1
               AND canal IN ('ALL', %s)
               AND (id_cliente IS NULL OR id_cliente = '' OR FIND_IN_SET(%s, REPLACE(id_cliente, ' ', '')) > 0)
               AND (grupo_cliente IS NULL OR grupo_cliente = %s)
               AND (id_tipo_venta IS NULL OR id_tipo_venta = %s)
               AND (id_deposito IS NULL OR id_deposito = %s)
               AND (zona_ruta IS NULL OR zona_ruta = '' OR zona_ruta = %s)
               AND (localidad IS NULL OR localidad = '' OR UPPER(%s) LIKE CONCAT('%%', UPPER(TRIM(localidad)), '%%'))
               AND (monto_min IS NULL OR %s >= monto_min)
               AND (monto_max IS NULL OR %s <= monto_max)
             ORDER BY prioridad ASC, id ASC
             LIMIT 1
            """,
            (
                payload["canal"],
                payload.get("id_cliente") or "",
                grupo,
                payload["id_tipo_venta"],
                payload["id_deposito"],
                zona or "",
                localidad,
                float(monto_base),
                float(monto_base),
            ),
        )
        regla = cur.fetchone()
    finally:
        conn.close()

    pct = Decimal(str(regla["porcentaje"])) if regla else Decimal(str(cfg["porcentaje_default"]))
    monto_cargo = int((Decimal(monto_base) * pct / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    iva_10 = float(iva_incluido(monto_cargo, 10)) if monto_cargo > 0 else 0.0
    gravada_10 = float(monto_cargo - iva_10) if monto_cargo > 0 else 0.0

    return {
        "activo": True,
        "regla_id": regla["id"] if regla else None,
        "regla_nombre": regla["nombre"] if regla else "Porcentaje Default",
        "porcentaje_aplicado": pct,
        "monto_base": monto_base,
        "monto_cargo": monto_cargo,
        "iva_10": iva_10,
        "gravada_10": gravada_10,
        "total_final": monto_base + monto_cargo,
    }


def _list_logs_sync(limit: int = 100) -> list[dict]:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM im_cargo_log ORDER BY id DESC LIMIT %s", (limit,))
        return cur.fetchall()
    finally:
        conn.close()


def _resumen_contable_sync(desde: str, hasta: str) -> dict:
    cfg = _get_config_sync()
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT CODCTASERVICIO, CODIGO FROM productos WHERE IDPRODUCTO = %s LIMIT 1", (cfg["id_producto"],))
        prod = cur.fetchone()
        cta_dest = int(prod["CODCTASERVICIO"]) if prod and prod["CODCTASERVICIO"] else 31114
        cod_prod = str(prod["CODIGO"]) if prod and prod.get("CODIGO") else str(cfg["id_producto"])

        cur.execute(
            """
            SELECT COUNT(DISTINCT iv.IDVENTAS) AS facturas_count,
                   COALESCE(SUM(iv.SUBTOTAL), 0) AS total_bruto
              FROM item_ventas iv
             INNER JOIN fac_ventas fv ON fv.IDFACVENTAS = iv.IDVENTAS
             WHERE iv.IDPRODUCTOS = %s
               AND fv.FECHA BETWEEN %s AND %s
            """,
            (cod_prod, desde, hasta),
        )
        row = cur.fetchone() or {"facturas_count": 0, "total_bruto": 0}
        total_bruto = int(round(float(row["total_bruto"] or 0)))
        iva_10 = int(iva_incluido(total_bruto, 10)) if total_bruto > 0 else 0
        neto_10 = total_bruto - iva_10

        return {
            "desde": desde,
            "hasta": hasta,
            "id_producto": cfg["id_producto"],
            "cuenta_destino": cta_dest,
            "facturas_count": int(row["facturas_count"] or 0),
            "total_bruto": total_bruto,
            "neto_gravado_10": neto_10,
            "iva_10": iva_10,
            "asiento_reclasificacion": [
                {
                    "codicuent": 3112,
                    "concepto": "Ventas de Mercaderias Gravadas (Reclasif. Servicios Logisticos)",
                    "debe": neto_10,
                    "haber": 0,
                },
                {
                    "codicuent": cta_dest,
                    "concepto": "INGRESOS POR SERVICIOS LOGISTICOS Y ADMINISTRATIVOS",
                    "debe": 0,
                    "haber": neto_10,
                },
            ],
        }
    finally:
        conn.close()


async def get_config() -> dict:
    return await asyncio.to_thread(_get_config_sync)


async def update_config(activo: bool, porcentaje_default: Decimal, updated_by: str | None) -> dict:
    return await asyncio.to_thread(_update_config_sync, activo, porcentaje_default, updated_by)


async def list_reglas() -> list[dict]:
    return await asyncio.to_thread(_list_reglas_sync)


async def create_regla(data: dict) -> dict:
    return await asyncio.to_thread(_create_regla_sync, data)


async def update_regla(regla_id: int, data: dict) -> dict | None:
    return await asyncio.to_thread(_update_regla_sync, regla_id, data)


async def delete_regla(regla_id: int) -> bool:
    return await asyncio.to_thread(_delete_regla_sync, regla_id)


async def simular(payload: dict) -> dict:
    return await asyncio.to_thread(_simular_sync, payload)


async def list_logs(limit: int = 100) -> list[dict]:
    return await asyncio.to_thread(_list_logs_sync, limit)


async def resumen_contable(desde: str, hasta: str) -> dict:
    return await asyncio.to_thread(_resumen_contable_sync, desde, hasta)


def _simular_emision_sandbox_sync(payload: dict) -> dict:
    cfg_conn = _mysql_cfg()
    if cfg_conn["host"] == "192.168.1.103":
        raise PermissionError("La simulación de emisión está bloqueada en producción")

    conn = _connect()
    try:
        cur = conn.cursor()
        id_cliente = payload.get("id_cliente") or "1286"
        id_deposito = int(payload.get("id_deposito") or 1)
        id_tipo_venta = int(payload.get("id_tipo_venta") or 1)
        monto_base = int(payload.get("monto_base") or 1000000)

        cur.execute(
            "SELECT RAZONSOCIAL, NOMBRE, RUC, DV, DIRECION, EMAIL FROM clientes WHERE IDCLIENTES = %s LIMIT 1",
            (id_cliente,),
        )
        cli = cur.fetchone() or {
            "RAZONSOCIAL": "CLIENTE DEMO SANDBOX",
            "NOMBRE": "CLIENTE DEMO SANDBOX",
            "RUC": "80053752",
            "DV": "1",
            "DIRECION": "ASUNCION",
            "EMAIL": "demo@sandbox.local",
        }
        ruc_cli = str(cli.get("RUC") or "80053752").strip()
        dv_cli = str(cli.get("DV") or "1").strip()
        nom_cli = str(cli.get("RAZONSOCIAL") or cli.get("NOMBRE") or "CLIENTE DEMO SANDBOX").strip()
        dir_cli = str(cli.get("DIRECION") or "ASUNCION").strip()
        email_cli = str(cli.get("EMAIL") or "").strip()

        # 1. Crear pedido en pedidos_clientes + item_pedidos_clientes
        raw_items = payload.get("items") or []
        prepared_items = []
        if raw_items:
            for req_it in raw_items:
                pid = str(req_it["id_producto"]).strip()
                qty = float(req_it.get("cantidad") or 1)
                cur.execute(
                    """
                    SELECT p.IDPRODUCTO, p.CODIGO, p.NOMBRE, COALESCE(p.IMPUESTO, 10) AS IMPUESTO,
                           ROUND(COALESCE(pv.PRECIO1, 0), 0) AS precio1
                      FROM productos p
                      LEFT JOIN precios_ventas pv ON pv.CODIGO = p.CODIGO
                     WHERE p.IDPRODUCTO = %s
                     LIMIT 1
                    """,
                    (pid,),
                )
                prow = cur.fetchone()
                if not prow:
                    continue
                unit_price = int(req_it["precio_unitario"]) if req_it.get("precio_unitario") is not None else int(prow["precio1"] or 0)
                if unit_price <= 0:
                    unit_price = 10000
                sub = int(round(qty * unit_price))
                tasa = int(prow["IMPUESTO"] or 10)
                if tasa == 10:
                    iva_it = float(iva_incluido(sub, 10))
                    ex_it, g5_it, g10_it = 0.0, 0.0, float(sub - iva_it)
                elif tasa == 5:
                    iva_it = float(iva_incluido(sub, 5))
                    ex_it, g5_it, g10_it = 0.0, float(sub - iva_it), 0.0
                else:
                    iva_it = 0.0
                    ex_it, g5_it, g10_it = float(sub), 0.0, 0.0
                prepared_items.append({
                    "id_producto": str(prow["CODIGO"]),
                    "cantidad": qty,
                    "precio": unit_price,
                    "subtotal": sub,
                    "iva": iva_it,
                    "exentas": ex_it,
                    "grav5": g5_it,
                    "grav10": g10_it,
                    "tsiva": tasa,
                })
            monto_base = sum(x["subtotal"] for x in prepared_items)
        else:
            iva_base = float(iva_incluido(monto_base, 10))
            prepared_items.append({
                "id_producto": "31",
                "cantidad": 1.0,
                "precio": monto_base,
                "subtotal": monto_base,
                "iva": iva_base,
                "exentas": 0.0,
                "grav5": 0.0,
                "grav10": float(monto_base - iva_base),
                "tsiva": 10,
            })

        cur.execute(
            "INSERT INTO pedidos_clientes (IDCLIENTE, ID_DEPOSITO, DEPOSITO, TIPOVENTA, MONTO, FECHA, HORA, RESUMIDO) "
            "VALUES (%s, %s, %s, %s, %s, CURDATE(), NOW(), 0)",
            (id_cliente, id_deposito, id_deposito, id_tipo_venta, monto_base),
        )
        id_pedido = cur.lastrowid
        for pi in prepared_items:
            cur.execute(
                "INSERT INTO item_pedidos_clientes "
                "(ID_PEDIDO_CLIENTES, IDPRODUCTO, CANTIDAD, PRECVENTA, DESCUENTO, IMPUESTO, SUBTOTAL, DEPOSITO, EXENTAS, GRAV5, GRAV10, TSIVA, EXISTE, CONFIRMADO) "
                "VALUES (%s, %s, %s, %s, 0, %s, %s, %s, %s, %s, %s, %s, 1, 1)",
                (
                    id_pedido, pi["id_producto"], pi["cantidad"], pi["precio"],
                    pi["iva"], pi["subtotal"], id_deposito,
                    pi["exentas"], pi["grav5"], pi["grav10"], pi["tsiva"],
                ),
            )
        conn.commit()

        # 2. Ejecutar SP de cargo
        cur.callproc("sp_im_aplicar_cargo_pedido", (id_pedido,))
        conn.commit()

        # Leer pedido actualizado e ítems
        cur.execute("SELECT MONTO FROM pedidos_clientes WHERE ID_PEDIDOS = %s", (id_pedido,))
        total_factura = int(cur.fetchone()["MONTO"])

        cur.execute(
            """
            SELECT ipc.IDPRODUCTO, p.CODIGO, p.NOMBRE, ipc.CANTIDAD, ipc.PRECVENTA,
                   ipc.DESCUENTO, ipc.IMPUESTO, ipc.SUBTOTAL, ipc.GRAV10, ipc.TSIVA
              FROM item_pedidos_clientes ipc
              LEFT JOIN productos p ON p.CODIGO = ipc.IDPRODUCTO
             WHERE ipc.ID_PEDIDO_CLIENTES = %s
             ORDER BY ipc.IDITEMPEDIDOS ASC
            """,
            (id_pedido,),
        )
        ped_items = cur.fetchall()

        # 3. Simular pase a fac_ventas + item_ventas + assiento (como Resumen.Exe)
        seq = 9000000 + (id_pedido % 999999)
        numfac = f"20001001{seq:07d}"
        id_caja_sim = 9000000 + (id_pedido % 999999)
        cur.execute(
            """
            INSERT INTO fac_ventas
                (IDVENDEDOR, IDCLIENTE, IDCAMION, IDRESUMEN, IDDEPOSITO, NUMFAC, MONTO, FECHA, HORA,
                 MODOPAGO, RENDIDO, CIERRE, IMPRESO, ID_CAJA, IDTIPO_VENTA, RUC, DV, TIMBRADO)
            VALUES ('999', %s, 1, 0, %s, %s, %s, CURDATE(), NOW(), 1, 0, 1, 1, %s, %s, %s, %s, '17090459')
            """,
            (id_cliente, id_deposito, numfac, total_factura, id_caja_sim, id_tipo_venta, ruc_cli, dv_cli),
        )
        id_facventas = cur.lastrowid

        items_out = []
        monto_cargo = 0
        for it in ped_items:
            cur.execute(
                """
                INSERT INTO item_ventas
                    (IDVENTAS, IDDEPOSITO, NUMFAC, IDPRODUCTOS, CANTIDAD, PRECVENTA, DESCUENTO,
                     IMPUESTO, SUBTOTAL, FECHA, HORA, EXENTAS, GRAV5, GRAV10, TSIVA)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CURDATE(), NOW(), 0, 0, %s, %s)
                """,
                (
                    id_facventas, id_deposito, numfac, it["IDPRODUCTO"], it["CANTIDAD"],
                    it["PRECVENTA"], it["DESCUENTO"], it["IMPUESTO"], it["SUBTOTAL"],
                    it["GRAV10"], it["TSIVA"],
                ),
            )
            if (it["NOMBRE"] or "").strip() == "SERVICIOS LOGISTICOS Y ADMINISTRATIVOS":
                monto_cargo = int(round(float(it["SUBTOTAL"])))
            items_out.append({
                "id_producto": it["IDPRODUCTO"],
                "codigo": it["CODIGO"] or it["IDPRODUCTO"],
                "nombre": it["NOMBRE"] or f"Producto {it['IDPRODUCTO']}",
                "cantidad": float(it["CANTIDAD"]),
                "precio_unitario": int(round(float(it["PRECVENTA"]))),
                "subtotal": int(round(float(it["SUBTOTAL"]))),
                "iva": float(it["IMPUESTO"]),
                "grav10": float(it["GRAV10"]),
            })

        cur.execute("UPDATE pedidos_clientes SET RESUMIDO = 1, FACTURADO = 1, NUMFAC = %s WHERE ID_PEDIDOS = %s", (numfac, id_pedido))

        iva_total = int(iva_incluido(total_factura, 10))
        neto_total = total_factura - iva_total
        asientos = [
            {"codicuent": 1127, "concepto": "Mercaderias En Transito Ventas", "debe": total_factura, "haber": 0},
            {"codicuent": 3112, "concepto": "Ventas Mercaderias Gravadas", "debe": 0, "haber": neto_total},
            {"codicuent": 1213, "concepto": "Iva Ventas", "debe": 0, "haber": iva_total},
        ]
        for a in asientos:
            dh = 0 if a["debe"] > 0 else 1
            monto_a = a["debe"] if a["debe"] > 0 else a["haber"]
            cur.execute(
                """
                INSERT INTO assiento (IDCODICUENT, ID_CAJAS, NUMERDOC, FECHADOC, CONCEPTO, MONTO, FECHA, DH, DEPOSITO)
                VALUES (%s, %s, %s, CURDATE(), %s, %s, CURDATE(), %s, %s)
                """,
                (a["codicuent"], id_caja_sim, str(id_caja_sim), a["concepto"], monto_a, dh, id_deposito),
            )
        conn.commit()

        # 4. Armar TXT SICFE v150 simulado (sin enviar a SET)
        cdc_sim = f"01800054270001001{seq:07d}22026121719999999990"
        lines = [
            "AA001;150;",
            "B001;1;Normal;;",
            f"C001;1;Factura electrónica;001;001;{seq:07d};;17090459;2024-03-13;",
            "D001;2026-12-17T10:45:00;",
            "D010;1;Venta de mercaderia;1;IVA;PYG;Guarani;;;;;",
            "D100;80005427;0;;CASA GONZALITO;JORGE CASACCIA CASI PICUIBA;1;;14;AMAMBAY;185;PEDRO JUAN CABALLERO;2;",
            "D130;46699;COMERCIO AL POR MAYOR DE OTROS PRODUCTOS N.C.P.;",
            f"D200;1;1;PRY;Paraguay;2;{ruc_cli};{dv_cli};;;{nom_cli};;{dir_cli};1;;;;;;;;{email_cli};",
            f"E600;{id_tipo_venta};{'Contado' if id_tipo_venta == 1 else 'Crédito'};",
        ]
        for it in items_out:
            lines.extend([
                f"E700;{it['codigo']};;;;;;{it['nombre']};77;UNI;{it['cantidad']:.4f};;;;;;;;;",
                f"E720;{it['precio_unitario']:.3f};;{it['subtotal']:.3f};",
                "EA001;;0.000;;;0.000;;;",
                f"E730;1;GRAVADO IVA;100;10;{it['grav10']:.3f};{it['iva']:.3f};0;",
            ])
        lines.extend([
            f"F001;0.000;0;0.000;{total_factura:.3f};{total_factura:.3f};0.000;0;0;0;0;0;0;0;0;;{total_factura:.3f};0.000;{iva_total:.3f};;;{iva_total:.3f};0.000;{neto_total:.3f};{neto_total:.3f};",
            "H000;1;",
            f"H001;1;Electrónico;{cdc_sim};;;;;;;;;;;;",
            "J001;SIMULACION SANDBOX - NO ENVIADO A SIFEN;",
        ])

        return {
            "id_pedido": id_pedido,
            "id_facventas": id_facventas,
            "numfac": numfac,
            "cdc_simulado": cdc_sim,
            "monto_base": monto_base,
            "monto_cargo": monto_cargo,
            "total_factura": total_factura,
            "items": items_out,
            "asientos": asientos,
            "txt_sicfe": "\n".join(lines),
        }
    finally:
        conn.close()


async def simular_emision_sandbox(payload: dict) -> dict:
    return await asyncio.to_thread(_simular_emision_sandbox_sync, payload)


def _get_catalogos_sync() -> dict:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT ID_DEPOSITO AS id, DESCRIPCION AS nombre FROM deposito ORDER BY ID_DEPOSITO")
        depositos = cur.fetchall()
        cur.execute("SELECT LISTA AS id, DISCRIPTION AS nombre FROM listas ORDER BY LISTA")
        listas_map = {int(r["id"]): str(r["nombre"]).strip() for r in cur.fetchall() if r.get("id") is not None}
        cur.execute("SELECT DISTINCT LISTA AS id FROM clientes WHERE LISTA IS NOT NULL ORDER BY LISTA")
        listas_detalle = []
        listas_ids = []
        for r in cur.fetchall():
            lid = int(r["id"])
            listas_ids.append(lid)
            desc = listas_map.get(lid) or f"Lista de Precios {lid}"
            listas_detalle.append({"id": lid, "nombre": desc})
        cur.execute("SELECT DISTINCT ZONA AS nombre FROM clientes WHERE ZONA IS NOT NULL AND ZONA != '' ORDER BY ZONA LIMIT 100")
        zonas = [r["nombre"] for r in cur.fetchall()]
        cur.execute(
            """
            SELECT TRIM(LOCALIDAD) AS nombre, COUNT(*) AS cnt
              FROM clientes
             WHERE COALESCE(INACTIVO, 0) = 0
               AND LOCALIDAD IS NOT NULL
               AND TRIM(LOCALIDAD) NOT IN ('', '0')
             GROUP BY TRIM(LOCALIDAD)
             ORDER BY cnt DESC
             LIMIT 80
            """
        )
        localidades = [r["nombre"] for r in cur.fetchall()]
        return {"depositos": depositos, "listas": listas_ids, "listas_detalle": listas_detalle, "zonas": zonas, "localidades": localidades}
    finally:
        conn.close()


def _buscar_clientes_sync(q: str) -> list[dict]:
    conn = _connect()
    try:
        cur = conn.cursor()
        like = f"%{q.strip()}%"
        cur.execute(
            """
            SELECT IDCLIENTES AS id, RAZONSOCIAL AS nombre, RUC, DV, LISTA, ZONA
              FROM clientes
             WHERE INACTIVO = 0
               AND (IDCLIENTES LIKE %s OR RAZONSOCIAL LIKE %s OR RUC LIKE %s)
             ORDER BY RAZONSOCIAL ASC
             LIMIT 20
            """,
            (like, like, like),
        )
        return cur.fetchall()
    finally:
        conn.close()


async def get_catalogos() -> dict:
    return await asyncio.to_thread(_get_catalogos_sync)


async def buscar_clientes(q: str) -> list[dict]:
    return await asyncio.to_thread(_buscar_clientes_sync, q)


def _buscar_productos_sync(q: str) -> list[dict]:
    conn = _connect()
    try:
        cur = conn.cursor()
        like = f"%{q.strip()}%"
        cur.execute(
            """
            SELECT p.IDPRODUCTO AS id, p.CODIGO AS codigo, p.NOMBRE AS nombre,
                   COALESCE(p.IMPUESTO, 10) AS impuesto,
                   ROUND(COALESCE(pv.PRECIO1, 0), 0) AS precio
              FROM productos p
              LEFT JOIN precios_ventas pv ON pv.CODIGO = p.CODIGO
             WHERE p.INACTIVO = 0 AND COALESCE(p.SERVICIO, 0) = 0
               AND (p.NOMBRE LIKE %s OR p.CODIGO LIKE %s OR CAST(p.IDPRODUCTO AS CHAR) LIKE %s)
             GROUP BY p.IDPRODUCTO
             ORDER BY p.NOMBRE ASC
             LIMIT 20
            """,
            (like, like, like),
        )
        return cur.fetchall()
    finally:
        conn.close()


async def buscar_productos(q: str) -> list[dict]:
    return await asyncio.to_thread(_buscar_productos_sync, q)
