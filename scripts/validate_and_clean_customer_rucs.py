#!/usr/bin/env python3
"""Valida los RUCs de clientes usados en ventas (Agosto-Noviembre 2026) contra el padrón
público de la DNIT (turuc.com.py).

Para todo cliente cuyo RUC con -DV no exista en el padrón oficial de contribuyentes:
- Preserva su número base en `customers.ci` (si estaba vacío)
- Limpia `customers.ruc = NULL`
De esta forma el POS y el Libro RG 90 lo clasifican correctamente como CI (tipo 12).
"""

import asyncio
import os
import re
from collections import Counter

import asyncpg
import httpx


async def check_ruc(client: httpx.AsyncClient, sem: asyncio.Semaphore, ruc_base: str) -> tuple[str, str, dict | None]:
    url = f"https://turuc.com.py/api/contribuyente?ruc={ruc_base}"
    async with sem:
        for attempt in range(4):
            try:
                resp = await client.get(url, timeout=10.0)
                if resp.status_code == 200:
                    payload = resp.json()
                    data = payload.get("data")
                    if data and isinstance(data, dict):
                        return (ruc_base, str(data.get("estado") or "ACTIVO").upper(), data)
                    msg = str(payload.get("message") or "")
                    if "No se encontraron" in msg or data is None:
                        return (ruc_base, "NOT_FOUND", None)
                elif resp.status_code in (400, 404):
                    try:
                        payload = resp.json()
                        msg = str(payload.get("message") or "")
                        if "No se encontraron" in msg or payload.get("data") is None:
                            return (ruc_base, "NOT_FOUND", None)
                    except Exception:
                        pass
                elif resp.status_code == 429:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue
            except Exception:
                await asyncio.sleep(0.5 * (attempt + 1))
        return (ruc_base, "ERROR", None)


async def main() -> None:
    pg_dsn = os.getenv(
        "PG_TUNNEL_DSN",
        "postgresql://intelimarket:password@127.0.0.1:15432/intelimarket",
    )
    conn = await asyncpg.connect(pg_dsn)
    try:
        rows = await conn.fetch(
            """
            SELECT DISTINCT c.id, c.ruc, c.ci, c.razon_social
            FROM sales s
            JOIN customers c ON c.id = s.customer_id
            WHERE s.estado IN ('confirmado', 'completada')
              AND (s.fecha AT TIME ZONE 'America/Asuncion')::date BETWEEN '2026-08-01' AND '2026-11-30'
              AND c.ruc ~ '^0*[0-9]{5,8}-[0-9]$'
              AND c.ruc NOT IN ('4444444-3', '44444401-5', '44444401-7')
            """
        )
        print(f"Clientes a validar (Ago-Nov 2026): {len(rows):,}")

        base_to_rows: dict[str, list[asyncpg.Record]] = {}
        for r in rows:
            base = re.sub(r"\D", "", r["ruc"].split("-")[0]).lstrip("0")
            if base:
                base_to_rows.setdefault(base, []).append(r)

        print(f"RUCs únicos a consultar: {len(base_to_rows):,}")

        sem = asyncio.Semaphore(15)
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=15)
        async with httpx.AsyncClient(limits=limits) as client:
            tasks = [check_ruc(client, sem, base) for base in base_to_rows]
            results = await asyncio.gather(*tasks)

        status_counts = Counter()
        to_clean: list[tuple[str, str]] = []  # (customer_id, base_ci)
        samples_not_found = []
        samples_other_state = []

        for base, status, data in results:
            status_counts[status] += 1
            if status == "NOT_FOUND":
                for r in base_to_rows[base]:
                    to_clean.append((str(r["id"]), base))
                    if len(samples_not_found) < 10:
                        samples_not_found.append((r["ruc"], r["razon_social"]))
            elif status not in ("ACTIVO", "ERROR"):
                for r in base_to_rows[base]:
                    if len(samples_other_state) < 10:
                        samples_other_state.append((r["ruc"], r["razon_social"], status))

        print("Resultados DNIT:", dict(status_counts))
        print("Muestra NOT_FOUND:", samples_not_found)
        if samples_other_state:
            print("Muestra otros estados:", samples_other_state)

        if to_clean:
            res = await conn.executemany(
                """
                UPDATE customers
                SET ci = COALESCE(NULLIF(TRIM(ci), ''), $2),
                    ruc = NULL
                WHERE id = $1::uuid
                """,
                to_clean,
            )
            print(f"Clientes limpiados (pasados de RUC a CI): {len(to_clean):,}")
        else:
            print("No hay clientes para limpiar.")

        # También corregir 801784930-3 / 801785499-4 si su base de 8 dígitos existe
        async with httpx.AsyncClient() as client:
            for wrong, candidate, name in [
                ("801784930-3", "80178493", "EXPRESS SAN PEDRO"),
                ("801785499-4", "80178549", "ELETROGOLD E.A.S"),
            ]:
                resp = await client.get(f"https://turuc.com.py/api/contribuyente?ruc={candidate}", timeout=10.0)
                if resp.status_code == 200 and resp.json().get("data"):
                    d = resp.json()["data"]
                    real_ruc = d["ruc"]
                    upd = await conn.execute(
                        "UPDATE customers SET ruc = $1 WHERE ruc = $2",
                        real_ruc,
                        wrong,
                    )
                    print(f"RUC 9-dig corregido: {name} {wrong} -> {real_ruc} ({upd})")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
