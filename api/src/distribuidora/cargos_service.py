"""Servicio de configuración, simulación y auditoría de Cargos Logísticos en Columbia MySQL."""

import asyncio
import os
from decimal import Decimal, ROUND_HALF_UP

import pymysql
import pymysql.cursors


def _mysql_cfg() -> dict:
    """Retorna configuración de conexión hacia Columbia (por defecto apunta al sandbox Minisforum)."""
    return {
        "host": os.getenv("COLUMBIA_CARGO_MYSQL_HOST", "192.168.1.247"),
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


def _list_reglas_sync() -> list[dict]:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM im_cargo_reglas ORDER BY prioridad ASC, id ASC")
        rows = cur.fetchall()
        for r in rows:
            r["activo"] = bool(r["activo"])
        return rows
    finally:
        conn.close()


def _create_regla_sync(data: dict) -> dict:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO im_cargo_reglas
                (nombre, prioridad, id_cliente, grupo_cliente, id_tipo_venta, id_deposito,
                 canal, zona_ruta, monto_min, monto_max, porcentaje, activo, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
            """,
            (
                data["nombre"],
                data["prioridad"],
                data.get("id_cliente") or None,
                data.get("grupo_cliente"),
                data.get("id_tipo_venta"),
                data.get("id_deposito"),
                data.get("canal", "ALL"),
                data.get("zona_ruta") or None,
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
        row["activo"] = bool(row["activo"])
        return row
    finally:
        conn.close()


def _update_regla_sync(regla_id: int, data: dict) -> dict | None:
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE im_cargo_reglas
               SET nombre = %s, prioridad = %s, id_cliente = %s, grupo_cliente = %s,
                   id_tipo_venta = %s, id_deposito = %s, canal = %s, zona_ruta = %s,
                   monto_min = %s, monto_max = %s, porcentaje = %s, activo = %s, updated_at = NOW()
             WHERE id = %s
            """,
            (
                data["nombre"],
                data["prioridad"],
                data.get("id_cliente") or None,
                data.get("grupo_cliente"),
                data.get("id_tipo_venta"),
                data.get("id_deposito"),
                data.get("canal", "ALL"),
                data.get("zona_ruta") or None,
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
            row["activo"] = bool(row["activo"])
        return row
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
        if payload.get("id_cliente") and (grupo is None or not zona):
            cur.execute("SELECT LISTA, ZONA FROM clientes WHERE IDCLIENTES = %s LIMIT 1", (payload["id_cliente"],))
            cli = cur.fetchone()
            if cli:
                if grupo is None:
                    grupo = cli["LISTA"]
                if not zona:
                    zona = cli["ZONA"]

        cur.execute(
            """
            SELECT id, nombre, porcentaje
              FROM im_cargo_reglas
             WHERE activo = 1
               AND canal IN ('ALL', %s)
               AND (id_cliente IS NULL OR id_cliente = '' OR id_cliente = %s)
               AND (grupo_cliente IS NULL OR grupo_cliente = %s)
               AND (id_tipo_venta IS NULL OR id_tipo_venta = %s)
               AND (id_deposito IS NULL OR id_deposito = %s)
               AND (zona_ruta IS NULL OR zona_ruta = '' OR zona_ruta = %s)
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
                float(monto_base),
                float(monto_base),
            ),
        )
        regla = cur.fetchone()
    finally:
        conn.close()

    pct = Decimal(str(regla["porcentaje"])) if regla else Decimal(str(cfg["porcentaje_default"]))
    monto_cargo = int((Decimal(monto_base) * pct / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    iva_10 = round(monto_cargo / 11.0, 2) if monto_cargo > 0 else 0.0
    gravada_10 = round(monto_cargo - iva_10, 2) if monto_cargo > 0 else 0.0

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
    id_prod = str(cfg["id_producto"])
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT COUNT(DISTINCT iv.IDVENTAS) AS facturas_count,
                   COALESCE(SUM(iv.SUBTOTAL), 0) AS total_bruto
              FROM item_ventas iv
             INNER JOIN fac_ventas fv ON fv.IDFACVENTAS = iv.IDVENTAS
             WHERE iv.IDPRODUCTOS = %s
               AND fv.FECHA BETWEEN %s AND %s
            """,
            (id_prod, desde, hasta),
        )
        row = cur.fetchone() or {"facturas_count": 0, "total_bruto": 0}
        total_bruto = int(round(float(row["total_bruto"] or 0)))
        iva_10 = int(round(total_bruto / 11.0)) if total_bruto > 0 else 0
        neto_10 = total_bruto - iva_10

        cur.execute("SELECT CODCTASERVICIO FROM productos WHERE IDPRODUCTO = %s LIMIT 1", (cfg["id_producto"],))
        prod = cur.fetchone()
        cta_dest = int(prod["CODCTASERVICIO"]) if prod and prod["CODCTASERVICIO"] else 31113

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
