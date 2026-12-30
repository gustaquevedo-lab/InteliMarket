#!/usr/bin/env python3
"""Comparación diaria de valores reales: Legacy MySQL (columbia) vs InteliMarket (PostgreSQL).

Solo lectura. Pagina por PK entero en lotes de 5.000 con pausa suave para no sobrecargar
el MySQL productivo (192.168.1.103).

Compara:
  1. Stock por producto y depósito (depósitos reales 1..11).
  2. Precios de las 8 listas (P1..P7 + Precio Sugerido, con IVA incluido, tolerancia 1 Gs).
  3. Último costo de productos (productos.PRECIOCOSTO vs products.ultimo_costo).

Exit code: 0 si hay 0 diferencias, 2 si hay diferencias.
"""

import argparse
import os
import sys
import time
import uuid
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from zoneinfo import ZoneInfo

import psycopg
import pymysql

ASUNCION_TZ = ZoneInfo("America/Asuncion")
NS = uuid.UUID("c0a5a600-0000-4000-8000-000000000001")
COMPANY_ID = uuid.UUID("00000000-0000-0000-0000-000000000010")
PRICE_LEVELS = [
    ("pl1", "Precio 1"), ("pl2", "Precio 2"), ("pl3", "Precio 3"),
    ("pl4", "Precio 4"), ("pl5", "Precio 5"), ("pl6", "Precio 6"),
    ("pl7", "Precio 7"), ("plsug", "Precio Sugerido"),
]


def txt_keep(v, maxlen=None):
    if v is None:
        return None
    s = str(v).strip()
    if s == "":
        return None
    return s[:maxlen] if maxlen else s


def plist_id(slug):
    return uuid.uuid5(NS, f"pl:{slug}")


def wh_uuid(id_dep):
    return uuid.uuid5(NS, f"wh:{id_dep}")


def cant(v) -> Decimal:
    """Existencia con sus fracciones (3 decimales, como la base): redondear de un lado y truncar del otro inventa diferencias."""
    return Decimal(str(v or 0)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def fetch_chunked(my, sql, batch_size=5000, sleep_s=0.05):
    last_pk = 0
    while True:
        with my.cursor() as cur:
            cur.execute(sql, (last_pk, batch_size))
            batch = cur.fetchall()
        if not batch:
            break
        for row in batch:
            yield row
        last_pk = int(batch[-1][0])
        if len(batch) < batch_size:
            break
        if sleep_s > 0:
            time.sleep(sleep_s)


def _load_sync_env():
    env_path = os.path.expanduser("~/.gonzalito_sync.env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main():
    _load_sync_env()
    parser = argparse.ArgumentParser(description="Compara valores reales legacy vs InteliMarket")
    parser.add_argument("--mysql-host", default=os.getenv("MYSQL_HOST", "192.168.1.103"))
    parser.add_argument("--mysql-port", type=int, default=int(os.getenv("MYSQL_PORT", "3306")))
    parser.add_argument("--mysql-user", default=os.getenv("MYSQL_USER", "im_sync_ro"))
    parser.add_argument("--mysql-password", default=os.getenv("MYSQL_PASSWORD", ""))
    parser.add_argument("--mysql-db", default=os.getenv("MYSQL_DB", "columbia"))
    parser.add_argument(
        "--pg-dsn",
        default=os.getenv("PG_DSN", "postgresql://intelimarket:intelimarket_dev@localhost:5432/intelimarket"),
    )
    args = parser.parse_args()
    if not args.mysql_password:
        raise SystemExit("MYSQL_PASSWORD no configurada (definir en entorno o ~/.gonzalito_sync.env)")

    ts = datetime.now(ASUNCION_TZ).strftime("%Y-%m-%d %H:%M:%S %Z")
    print(f"=== Comparacion diaria de valores [{ts}] ({args.mysql_host}:{args.mysql_port}/{args.mysql_db}) ===")

    my = pymysql.connect(
        host=args.mysql_host,
        port=args.mysql_port,
        user=args.mysql_user,
        password=args.mysql_password,
        database=args.mysql_db,
        charset="latin1",
    )
    pg = psycopg.connect(args.pg_dsn, autocommit=True)
    sleep_s = 0.05 if args.mysql_host == "192.168.1.103" else 0.0

    # 1. Cargar productos (ultimo_costo y costo_promedio) desde PG
    pg_products = {}
    with pg.cursor() as cur:
        cur.execute(
            "SELECT id, sku, COALESCE(ultimo_costo, 0), COALESCE(costo_promedio, 0) FROM products WHERE company_id = %s",
            (COMPANY_ID,),
        )
        for pid, sku, ucosto, cprom in cur.fetchall():
            pg_products[pid] = (sku, int(round(float(ucosto or 0))), int(round(float(cprom or 0))))

    valid_wh_by_id = {wh_uuid(d): d for d in range(1, 12)}

    # 2. Comparar ultimo_costo y costo_promedio de productos
    cost_diffs = []
    avg_cost_diffs = []
    valid_skus = set()
    for _pk, codigo, preciocosto, preciopromedio in fetch_chunked(
        my,
        "SELECT IDPRODUCTO, CODIGO, PRECIOCOSTO, PRECIOPROMEDIO FROM productos WHERE IDPRODUCTO > %s ORDER BY IDPRODUCTO LIMIT %s",
        sleep_s=sleep_s,
    ):
        cod = txt_keep(codigo, 50)
        if not cod:
            continue
        valid_skus.add(cod)
        pid = uuid.uuid5(NS, f"prod:{cod}")
        leg_cost = int(round(float(preciocosto or 0))) if preciocosto else 0
        leg_avg = int(Decimal(str(preciopromedio)).to_integral_value(rounding=ROUND_CEILING)) if (preciopromedio and Decimal(str(preciopromedio)) > 0) else leg_cost
        if pid not in pg_products:
            cost_diffs.append((cod, leg_cost, "MISSING"))
            avg_cost_diffs.append((cod, leg_avg, "MISSING"))
            continue
        im_cost = pg_products[pid][1]
        im_avg = pg_products[pid][2]
        if leg_cost != im_cost:
            cost_diffs.append((cod, leg_cost, im_cost))
        if leg_avg != im_avg:
            avg_cost_diffs.append((cod, leg_avg, im_avg))

    # 3. Comparar stock depósitos 1..11
    pg_stock, pg_disp = {}, {}
    with pg.cursor() as cur:
        cur.execute(
            "SELECT warehouse_id, product_id, cantidad, cantidad_reservada FROM stock WHERE warehouse_id = ANY(%s)",
            (list(valid_wh_by_id.keys()),),
        )
        for wid, pid, qty, res in cur.fetchall():
            dep = valid_wh_by_id[wid]
            pg_stock[(dep, pid)] = cant(qty)
            pg_disp[(dep, pid)] = max(0, cant(qty) - cant(res))
    # Regla 01-02: disponible = existencia - reservas, piso 0
    with my.cursor() as cur:
        cur.execute("SELECT ID_DEPOSITO, IDPRODUCTO, SUM(CANTIDAD) FROM reservas GROUP BY 1, 2")
        reservas = {(int(d or 0), uuid.uuid5(NS, f"prod:{txt_keep(p, 50)}")): cant(c) for d, p, c in cur.fetchall() if txt_keep(p, 50)}
    disp_checked, disp_con_reserva, disp_diffs = 0, 0, []

    stock_diffs_by_dep = defaultdict(int)
    stock_missing_by_dep = defaultdict(int)
    stock_samples = []
    stock_checked = 0
    for _pk, id_dep, idprod, existencia in fetch_chunked(
        my,
        "SELECT ID_EXISTENCIA, ID_DEPOSITO, IDPRODUCTOS, EXISTENCIA "
        "FROM existencia WHERE ID_EXISTENCIA > %s ORDER BY ID_EXISTENCIA LIMIT %s",
        sleep_s=sleep_s,
    ):
        if id_dep not in range(1, 12):
            continue
        cod = txt_keep(idprod, 50)
        if not cod or cod not in valid_skus:
            continue
        pid = uuid.uuid5(NS, f"prod:{cod}")
        if pid not in pg_products:
            continue
        stock_checked += 1
        leg_qty = cant(existencia)
        key = (int(id_dep), pid)
        if key not in pg_stock:
            if leg_qty != 0:
                stock_missing_by_dep[int(id_dep)] += 1
                if len(stock_samples) < 10:
                    stock_samples.append((int(id_dep), cod, leg_qty, "MISSING"))
            continue
        im_qty = pg_stock[key]
        disp_checked += 1
        disp_con_reserva += bool(reservas.get(key))
        leg_disp = max(0, leg_qty - reservas.get(key, 0))
        if leg_disp != pg_disp[key]:
            disp_diffs.append((int(id_dep), cod, leg_disp, pg_disp[key]))
        if leg_qty != im_qty:
            stock_diffs_by_dep[int(id_dep)] += 1
            if len(stock_samples) < 10:
                stock_samples.append((int(id_dep), cod, leg_qty, im_qty))

    # 4. Comparar precios (8 listas, tolerancia 1 Gs)
    pl_by_uuid = {plist_id(slug): slug for slug, _ in PRICE_LEVELS}
    pg_prices = {}
    with pg.cursor() as cur:
        cur.execute(
            "SELECT price_list_id, product_id, precio FROM price_list_items WHERE price_list_id = ANY(%s)",
            (list(pl_by_uuid.keys()),),
        )
        for plid, pid, precio in cur.fetchall():
            pg_prices[(pl_by_uuid[plid], pid)] = int(round(float(precio or 0)))

    price_diffs_by_list = defaultdict(int)
    price_samples = []
    price_checked = 0
    for row in fetch_chunked(
        my,
        "SELECT pv.IDPRECIO, pv.CODIGO, pv.PRECIO1, pv.PRECIO2, pv.PRECIO3, pv.PRECIO4, pv.PRECIO5, "
        "pv.PRECIO6, pv.PRECIO7, pv.PRECIOSUG, p.IMPUESTO "
        "FROM precios_ventas pv JOIN productos p ON p.CODIGO = pv.CODIGO "
        "WHERE pv.IDPRECIO > %s ORDER BY pv.IDPRECIO LIMIT %s",
        sleep_s=sleep_s,
    ):
        _pk, codigo, *precios, iva = row
        cod = txt_keep(codigo, 50)
        if not cod or cod not in valid_skus:
            continue
        pid = uuid.uuid5(NS, f"prod:{cod}")
        if pid not in pg_products:
            continue
        iva = iva if iva in (0, 5, 10) else 10
        for (slug, _label), raw_p in zip(PRICE_LEVELS, precios):
            leg_p = int((Decimal(str(raw_p or 0)) * (100 + iva) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            if leg_p <= 0:
                continue
            price_checked += 1
            im_p = pg_prices.get((slug, pid))
            if im_p is None or abs(leg_p - im_p) > 1:
                price_diffs_by_list[slug] += 1
                if len(price_samples) < 10:
                    price_samples.append((slug, cod, leg_p, im_p))

    # 5. Saldos abiertos documento por documento: clientes (05-02) y proveedores (07-10 / 07-12)
    saldo_diffs = 0
    for nombre, sql, pref, tabla, quien in (
        ("Clientes", "SELECT IDCTA_A_COBRAR, IDCLIENTES, MONTO - COBRO FROM ctas_a_cobrar WHERE MONTO - COBRO <> 0", "ar", "accounts_receivable", "customer_id"),
        ("Proveedores", "SELECT @ID, IDPROVEEDOR, MONTO - PAGOS FROM ctas_a_pagar WHERE MONTO - PAGOS <> 0", "ap", "supplier_invoices", "supplier_id"),
    ):
        if "@ID" in sql:
            with my.cursor() as cur:
                cur.execute("SHOW KEYS FROM ctas_a_pagar WHERE Key_name = 'PRIMARY'")
                sql = sql.replace("@ID", cur.fetchone()[4])
        with my.cursor() as cur:
            cur.execute(sql)
            leg = {uuid.uuid5(NS, f"{pref}:{i}"): (str(q), int(round(float(m)))) for i, q, m in cur.fetchall()}
        with pg.cursor() as cur:
            cur.execute(f"SELECT id, saldo_pendiente, {quien}::text FROM {tabla} WHERE company_id = %s AND saldo_pendiente <> 0", (COMPANY_ID,))
            im = {i: (q, int(m)) for i, m, q in cur.fetchall()}
        difs = [(str(k), leg.get(k), im.get(k)) for k in leg.keys() | im.keys() if (leg.get(k) or (0, 0))[1] != (im.get(k) or (0, 0))[1]]
        saldo_diffs += len(difs)
        print(f"Saldos {nombre}: documentos={len(leg)} de {len({q for q, _ in leg.values()})} | legacy={sum(m for _, m in leg.values()):,} | "
              f"InteliMarket={sum(m for _, m in im.values()):,} | difs={len(difs)}")
        if difs:
            print("  Ejemplos:", difs[:8])

    total_stock_diff = sum(stock_diffs_by_dep.values()) + sum(stock_missing_by_dep.values())
    total_price_diff = sum(price_diffs_by_list.values())
    total_cost_diff = len(cost_diffs)
    total_avg_diff = len(avg_cost_diffs)

    print(f"Stock revisado (dep 1..11): {stock_checked} | difs={sum(stock_diffs_by_dep.values())} | faltantes={sum(stock_missing_by_dep.values())}")
    if total_stock_diff:
        print("  Por deposito:", {d: (stock_diffs_by_dep[d], stock_missing_by_dep[d]) for d in sorted(set(stock_diffs_by_dep) | set(stock_missing_by_dep))})
        print("  Ejemplos stock:", stock_samples)

    print(f"Disponible (existencia - reservas): revisados={disp_checked}, con reserva={disp_con_reserva} | difs={len(disp_diffs)}")
    if disp_diffs:
        print("  Ejemplos disponible:", disp_diffs[:10])

    print(f"Precios revisados (8 listas): {price_checked} | difs>1Gs={total_price_diff}")
    if total_price_diff:
        print("  Por lista:", dict(sorted(price_diffs_by_list.items())))
        print("  Ejemplos precios:", price_samples)

    print(f"Ultimo costo productos: revisados={len(valid_skus)} | difs={total_cost_diff}")
    if total_cost_diff:
        print("  Ejemplos costos:", cost_diffs[:10])

    print(f"Costo promedio productos: revisados={len(valid_skus)} | difs={total_avg_diff}")
    if total_avg_diff:
        print("  Ejemplos costo_promedio:", avg_cost_diffs[:10])

    my.close()
    pg.close()

    if total_stock_diff == 0 and not disp_diffs and not saldo_diffs and total_price_diff == 0 and total_cost_diff == 0 and total_avg_diff == 0:
        print("RESULTADO: OK (0 diferencias en stock, precios, ultimo_costo y costo_promedio)")
        return 0
    print("RESULTADO: CON DIFERENCIAS")
    return 2


if __name__ == "__main__":
    sys.exit(main())
