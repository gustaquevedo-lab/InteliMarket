#!/usr/bin/env python3
"""Backfill exacto 1-a-1 de numero_factura y timbrado_numero en public.sales desde Nemuha
para todas las ventas legacy (2025-08 hasta 2026-08).

Empareja cada venta legacy por (fecha UTC == DT_FATURA/DT_VENDA +-5s) y (total +-5 Gs.),
desempatando por cercania temporal y cercania de ID_VENDA a sales.numero.
"""

import asyncio
import os
from collections import defaultdict
from datetime import datetime, timezone

import asyncpg
import pymysql


def fetch_nemuha_invoices():
    conn = pymysql.connect(
        host=os.getenv("NEMUHA_MYSQL_HOST", "100.76.95.42"),
        port=int(os.getenv("NEMUHA_MYSQL_PORT", "3306")),
        user=os.getenv("NEMUHA_MYSQL_USER", "intelimarket_ro"),
        password=os.getenv("NEMUHA_MYSQL_PASSWORD", "Luzma7834"),
        database=os.getenv("NEMUHA_MYSQL_DATABASE", "comercial_extra_py"),
        connect_timeout=15,
    )
    records = []
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT ID_TIMBRADO, TIMBRADO FROM con_timbrado")
            timbrado_map: dict[int, str] = {}
            for tid, nr in cur.fetchall():
                val = nr.decode("utf-8") if isinstance(nr, (bytes, bytearray)) else str(nr)
                timbrado_map[int(tid)] = val.strip()

            cur.execute(
                """
                SELECT
                    nf.ID_VENDA,
                    nf.DT_FATURA,
                    v.DT_VENDA,
                    nf.VL_FATURA,
                    v.VL_TOTAL,
                    nf.NR_FILIAL,
                    nf.NR_BOCA,
                    nf.NR_FATURA,
                    nf.ID_TIMBRADO
                FROM con_nota_faturada nf
                JOIN ven_venda v ON v.ID_VENDA = nf.ID_VENDA
                WHERE nf.ID_VENDA <= 132000
                  AND COALESCE(nf.BO_CANCELADO, 0) = 0
                """
            )
            for idv, dtf, dtv, vlf, vlt, fil, boc, nrf, tid in cur.fetchall():
                filial = str(fil or "001").strip().zfill(3)
                boca = str(boc or "011").strip().zfill(3)
                num_fac = f"{filial}-{boca}-{int(nrf):07d}"
                timb = timbrado_map.get(int(tid), "18545636") if tid else None
                ts_f = int(dtf.replace(tzinfo=timezone.utc).timestamp()) if isinstance(dtf, datetime) else None
                ts_v = int(dtv.replace(tzinfo=timezone.utc).timestamp()) if isinstance(dtv, datetime) else None
                records.append(
                    (
                        int(idv),
                        ts_f,
                        ts_v,
                        float(vlf or 0),
                        float(vlt or 0),
                        num_fac,
                        timb,
                    )
                )
    finally:
        conn.close()
    return records


async def main() -> None:
    print("Leyendo facturas de Nemuha...")
    my_rows = fetch_nemuha_invoices()
    print(f"Leidas {len(my_rows):,} facturas de Nemuha.")

    # Indexar por segundo (DT_FATURA y DT_VENDA)
    by_sec: dict[int, list[tuple[int, int, float, float, str, str | None]]] = defaultdict(list)
    for idv, ts_f, ts_v, vlf, vlt, num_fac, timb in my_rows:
        if ts_f is not None:
            by_sec[ts_f].append((idv, ts_f, vlf, vlt, num_fac, timb))
        if ts_v is not None and ts_v != ts_f:
            by_sec[ts_v].append((idv, ts_v, vlf, vlt, num_fac, timb))

    pg_dsn = os.getenv(
        "PG_TUNNEL_DSN",
        "postgresql://intelimarket:password@127.0.0.1:15432/intelimarket",
    )
    conn = await asyncpg.connect(pg_dsn)
    try:
        pg_rows = await conn.fetch(
            """
            SELECT
                id,
                numero,
                to_char(fecha AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') AS dt_utc,
                to_char(fecha AT TIME ZONE 'America/Asuncion', 'YYYY-MM-DD HH24:MI:SS') AS dt_asu,
                total::bigint AS tot
            FROM sales
            WHERE numero ~ '^[0-9]+$' AND numero::bigint <= 131422
            ORDER BY numero::bigint
            """
        )
        print(f"Ventas legacy en PostgreSQL: {len(pg_rows):,}")

        used_idv: set[int] = set()
        updates: list[tuple[str, str, str | None]] = []
        unmatched = 0

        for r in pg_rows:
            pg_num = int(r["numero"])
            ts_utc = int(datetime.strptime(r["dt_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
            ts_asu = int(datetime.strptime(r["dt_asu"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
            tot = int(r["tot"])

            best = None
            best_score = None
            for base_ts in (ts_utc, ts_asu):
                for delta in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5):
                    for cand in by_sec.get(base_ts + delta, ()):
                        idv, _, vlf, vlt, num_fac, timb = cand
                        if idv in used_idv:
                            continue
                        diff_amt = min(abs(vlf - tot), abs(vlt - tot))
                        if diff_amt <= 5:
                            score = (abs(delta), diff_amt, abs(idv - pg_num))
                            if best_score is None or score < best_score:
                                best_score = score
                                best = cand
                    if best is not None and best_score[0] == 0 and best_score[1] <= 1:
                        break
                if best is not None and best_score[0] == 0 and best_score[1] <= 1:
                    break

            if best is not None:
                used_idv.add(best[0])
                updates.append((r["numero"], best[4], best[5]))
            else:
                unmatched += 1

        print(f"Emparejadas 1-a-1: {len(updates):,} | Sin emparejar: {unmatched:,}")

        await conn.execute(
            """
            CREATE TEMP TABLE _tmp_nemuha_exact (
                pg_numero TEXT PRIMARY KEY,
                numero_factura VARCHAR(25),
                timbrado_numero VARCHAR(20)
            )
            """
        )
        await conn.copy_records_to_table("_tmp_nemuha_exact", records=updates)

        # Limpiar primero las legacy para no dejar mapeos viejos en unmatched
        await conn.execute(
            """
            UPDATE sales
            SET numero_factura = NULL,
                timbrado_numero = NULL
            WHERE numero ~ '^[0-9]+$' AND numero::bigint <= 131422
            """
        )
        res = await conn.execute(
            """
            UPDATE sales s
            SET numero_factura = t.numero_factura,
                timbrado_numero = t.timbrado_numero
            FROM _tmp_nemuha_exact t
            WHERE s.numero = t.pg_numero
            """
        )
        print(f"Actualizacion PostgreSQL: {res}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
