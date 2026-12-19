#!/usr/bin/env python3
"""
Worker automático de Cargos Logísticos para Columbia.
Evalúa periódicamente pedidos abiertos (RESUMIDO = 0) y ventas de salón abiertas (CIERRE = 0)
e invoca sp_im_aplicar_cargo_pedido / sp_im_aplicar_cargo_tventa cuando detecta cambios.

Diseñado para correr sin modificar ningún ejecutable .exe de Columbia y ser 100% reversible
mediante el interruptor maestro im_cargo_config.activo = 0.
"""

import argparse
import hashlib
import logging
import os
import signal
import sys
import time

import pymysql
import pymysql.cursors

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("columbia-cargo-worker")

_RUNNING = True


def _stop_handler(_signum, _frame):
    global _RUNNING
    _RUNNING = False


def get_conn():
    return pymysql.connect(
        host=os.getenv("COLUMBIA_CARGO_MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("COLUMBIA_CARGO_MYSQL_PORT", "3307")),
        user=os.getenv("COLUMBIA_CARGO_MYSQL_USER", "root"),
        password=os.getenv("COLUMBIA_CARGO_MYSQL_PASSWORD", "sandbox_root"),
        database=os.getenv("COLUMBIA_CARGO_MYSQL_DB", "columbia"),
        charset="latin1",
        connect_timeout=5,
        cursorclass=pymysql.cursors.DictCursor,
    )


def process_once(conn, seen_state: dict[str, str]) -> dict[str, int]:
    """Ejecuta un ciclo de evaluación sobre pedidos abiertos y ventas de salón abiertas.
    Usa un hash de (activo, porcentaje_default, max_regla_updated, base_items) para
    no re-ejecutar el SP si nada cambió.
    """
    stats = {"pedidos": 0, "tventas": 0}
    cur = conn.cursor()

    cur.execute(
        """
        SELECT c.activo, c.porcentaje_default, c.updated_at,
               COALESCE(p.CODIGO, CAST(c.id_producto AS CHAR)) AS cod_prod
          FROM im_cargo_config c
          LEFT JOIN productos p ON p.IDPRODUCTO = c.id_producto
         WHERE c.id = 1
         LIMIT 1
        """
    )
    cfg = cur.fetchone()
    if not cfg:
        return stats
    id_prod = str(cfg["cod_prod"])

    cur.execute("SELECT COUNT(*) AS n, COALESCE(MAX(updated_at), '') AS u FROM im_cargo_reglas")
    reg_meta = cur.fetchone()
    cfg_sig = f"{cfg['activo']}|{cfg['porcentaje_default']}|{cfg['updated_at']}|{reg_meta['n']}|{reg_meta['u']}"

    # 1. Preventa: pedidos abiertos (RESUMIDO = 0) de los últimos 3 días
    cur.execute(
        """
        SELECT p.ID_PEDIDOS AS id,
               p.IDCLIENTE,
               p.TIPOVENTA,
               p.ID_DEPOSITO,
               COUNT(i.IDITEMPEDIDOS) AS cnt,
               COALESCE(SUM(CASE WHEN i.IDPRODUCTO <> %s THEN i.SUBTOTAL ELSE 0 END), 0) AS base_sum,
               COALESCE(SUM(CASE WHEN i.IDPRODUCTO = %s THEN 1 ELSE 0 END), 0) AS has_cargo
          FROM pedidos_clientes p
          LEFT JOIN item_pedidos_clientes i ON i.ID_PEDIDO_CLIENTES = p.ID_PEDIDOS
         WHERE COALESCE(p.RESUMIDO, 0) = 0
           AND p.FECHA >= DATE_SUB(CURDATE(), INTERVAL 3 DAY)
         GROUP BY p.ID_PEDIDOS
        """,
        (id_prod, id_prod),
    )
    for row in cur.fetchall():
        if row["cnt"] == 0:
            continue
        key = f"P:{row['id']}"
        sig = hashlib.md5(
            f"{cfg_sig}|{row['IDCLIENTE']}|{row['TIPOVENTA']}|{row['ID_DEPOSITO']}|{row['base_sum']}|{row['has_cargo']}".encode()
        ).hexdigest()
        if seen_state.get(key) == sig:
            continue
        # Si está apagado y no tiene cargo previo, tampoco hace falta llamar al SP
        if cfg["activo"] == 0 and row["has_cargo"] == 0:
            seen_state[key] = sig
            continue
        cur.callproc("sp_im_aplicar_cargo_pedido", (row["id"],))
        conn.commit()
        cur.execute(
            "SELECT COUNT(*) AS c FROM item_pedidos_clientes WHERE ID_PEDIDO_CLIENTES = %s AND IDPRODUCTO = %s",
            (row["id"], id_prod),
        )
        new_has_cargo = 1 if int(cur.fetchone()["c"] or 0) > 0 else 0
        seen_state[key] = hashlib.md5(
            f"{cfg_sig}|{row['IDCLIENTE']}|{row['TIPOVENTA']}|{row['ID_DEPOSITO']}|{row['base_sum']}|{new_has_cargo}".encode()
        ).hexdigest()
        stats["pedidos"] += 1

    # 2. Salón: ventas abiertas (CIERRE = 0) de los últimos 3 días
    cur.execute(
        """
        SELECT t.IDFACVENTAS AS id,
               t.IDCLIENTE,
               t.IDTIPO_VENTA,
               t.IDDEPOSITO,
               COUNT(d.ID) AS cnt,
               COALESCE(SUM(CASE WHEN d.IDPRODUCTOS <> %s THEN d.SUBTOTAL ELSE 0 END), 0) AS base_sum,
               COALESCE(SUM(CASE WHEN d.IDPRODUCTOS = %s THEN 1 ELSE 0 END), 0) AS has_cargo
          FROM tventas t
          LEFT JOIN tventasdet d ON d.IDVENTAS = t.IDFACVENTAS
         WHERE COALESCE(t.CIERRE, 0) = 0
           AND t.FECHA >= DATE_SUB(CURDATE(), INTERVAL 3 DAY)
         GROUP BY t.IDFACVENTAS
        """,
        (id_prod, id_prod),
    )
    for row in cur.fetchall():
        if row["cnt"] == 0:
            continue
        key = f"T:{row['id']}"
        sig = hashlib.md5(
            f"{cfg_sig}|{row['IDCLIENTE']}|{row['IDTIPO_VENTA']}|{row['IDDEPOSITO']}|{row['base_sum']}|{row['has_cargo']}".encode()
        ).hexdigest()
        if seen_state.get(key) == sig:
            continue
        if cfg["activo"] == 0 and row["has_cargo"] == 0:
            seen_state[key] = sig
            continue
        cur.callproc("sp_im_aplicar_cargo_tventa", (row["id"],))
        conn.commit()
        cur.execute(
            "SELECT COUNT(*) AS c FROM tventasdet WHERE IDVENTAS = %s AND IDPRODUCTOS = %s",
            (row["id"], id_prod),
        )
        new_has_cargo = 1 if int(cur.fetchone()["c"] or 0) > 0 else 0
        seen_state[key] = hashlib.md5(
            f"{cfg_sig}|{row['IDCLIENTE']}|{row['IDTIPO_VENTA']}|{row['IDDEPOSITO']}|{row['base_sum']}|{new_has_cargo}".encode()
        ).hexdigest()
        stats["tventas"] += 1

    return stats


def main():
    parser = argparse.ArgumentParser(description="Worker automático de cargos Columbia")
    parser.add_argument("--interval", type=float, default=2.0, help="Intervalo en segundos")
    parser.add_argument("--once", action="store_true", help="Ejecutar un solo ciclo y salir")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, _stop_handler)
    signal.signal(signal.SIGTERM, _stop_handler)

    seen_state: dict[str, str] = {}
    log.info(
        "Iniciando cargo_worker contra %s:%s/%s (intervalo %.1fs)",
        os.getenv("COLUMBIA_CARGO_MYSQL_HOST", "127.0.0.1"),
        os.getenv("COLUMBIA_CARGO_MYSQL_PORT", "3307"),
        os.getenv("COLUMBIA_CARGO_MYSQL_DB", "columbia"),
        args.interval,
    )

    while _RUNNING:
        conn = None
        try:
            conn = get_conn()
            res = process_once(conn, seen_state)
            if res["pedidos"] or res["tventas"]:
                log.info("Procesados -> pedidos=%d tventas=%d", res["pedidos"], res["tventas"])
        except Exception as exc:
            log.error("Error en ciclo de worker: %s", exc)
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
