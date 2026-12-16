#!/usr/bin/env python3
"""Backfill de numero_factura y timbrado_numero en public.sales desde Nemuha con_nota_faturada
para todas las ventas legacy (2025-08 hasta 2026-08).
"""

import asyncio
import os

import asyncpg
import pymysql


def fetch_nemuha_invoices() -> list[tuple[str, str, str]]:
    """Devuelve lista de (id_venda_str, numero_factura, timbrado_numero)."""
    conn = pymysql.connect(
        host=os.getenv("NEMUHA_MYSQL_HOST", "100.76.95.42"),
        port=int(os.getenv("NEMUHA_MYSQL_PORT", "3306")),
        user=os.getenv("NEMUHA_MYSQL_USER", "intelimarket_ro"),
        password=os.getenv("NEMUHA_MYSQL_PASSWORD", "Luzma7834"),
        database=os.getenv("NEMUHA_MYSQL_DATABASE", "comercial_extra_py"),
        connect_timeout=10,
    )
    rows: list[tuple[str, str, str]] = []
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT ID_TIMBRADO, NR_TIMBRADO FROM con_timbrado")
            timbrado_map: dict[int, str] = {}
            for tid, nr in cur.fetchall():
                val = nr.decode("utf-8") if isinstance(nr, (bytes, bytearray)) else str(nr)
                timbrado_map[int(tid)] = val.strip()

            cur.execute(
                """
                SELECT ID_VENDA, NR_FILIAL, NR_BOCA, NR_FATURA, ID_TIMBRADO
                FROM con_nota_faturada
                WHERE ID_VENDA <= 131422
                  AND COALESCE(BO_CANCELADO, 0) = 0
                """
            )
            for id_venda, nr_filial, nr_boca, nr_fatura, id_timb in cur.fetchall():
                filial = str(nr_filial or "001").strip().zfill(3)
                boca = str(nr_boca or "011").strip().zfill(3)
                nro = int(nr_fatura)
                num_fac = f"{filial}-{boca}-{nro:07d}"
                timb = timbrado_map.get(int(id_timb), "18545636") if id_timb else None
                rows.append((str(int(id_venda)), num_fac, timb))
    finally:
        conn.close()
    return rows


async def main() -> None:
    print("Leyendo facturas desde Nemuha...")
    nemuha_rows = fetch_nemuha_invoices()
    print(f"Leidas {len(nemuha_rows):,} facturas de Nemuha.")

    pg_dsn = os.getenv(
        "PG_TUNNEL_DSN",
        "postgresql://intelimarket:password@127.0.0.1:15432/intelimarket",
    )
    conn = await asyncpg.connect(pg_dsn)
    try:
        await conn.execute(
            """
            CREATE TEMP TABLE _tmp_nemuha_fac (
                id_venda TEXT PRIMARY KEY,
                numero_factura VARCHAR(25),
                timbrado_numero VARCHAR(20)
            )
            """
        )
        await conn.copy_records_to_temp_table("_tmp_nemuha_fac", records=nemuha_rows)

        res = await conn.execute(
            """
            UPDATE sales s
            SET numero_factura = t.numero_factura,
                timbrado_numero = t.timbrado_numero
            FROM _tmp_nemuha_fac t
            WHERE s.numero = t.id_venda
              AND s.numero_factura IS DISTINCT FROM t.numero_factura
            """
        )
        print(f"Actualizacion PostgreSQL: {res}")

        stats = await conn.fetchrow(
            """
            SELECT
              count(*) FILTER (WHERE numero_factura IS NOT NULL) as con_factura,
              count(*) FILTER (WHERE numero !~ '^\\d{3}-\\d{3}-\\d{7}$' AND numero_factura IS NULL) as legacy_sin_factura
            FROM sales
            """
        )
        print(f"Estado en sales: con_factura={stats['con_factura']:,}, legacy_sin_factura={stats['legacy_sin_factura']:,}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
