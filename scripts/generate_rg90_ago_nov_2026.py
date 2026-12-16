#!/usr/bin/env python3
"""Genera los Libros de Ventas RG 90 (Excel + ZIP Marangatú) para Agosto, Setiembre,
Octubre y Noviembre 2026 con:
1. Exclusión de ventas BR / Andres Miranda a Consumidor Final (exclude_affected_br=True).
2. Exclusión de comprobantes con numeración fuera de rango secuencial (exclude_out_of_range=True, 1..40000).
3. Mapeo exacto de números reales de factura de Agosto desde Nemuha (con_nota_faturada).
"""

import asyncio
import os
import sys
from datetime import date

import pymysql
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.src.reports import export_service, service

COMPANY_ID = "00000000-0000-0000-0000-000000000010"
OUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Datos", "RG90_2026_DEPURADO"))

MONTHS = [
    ("082026", "AGOSTO_2026", date(2026, 8, 1), date(2026, 8, 31)),
    ("092026", "SETIEMBRE_2026", date(2026, 9, 1), date(2026, 9, 30)),
    ("102026", "OCTUBRE_2026", date(2026, 10, 1), date(2026, 10, 31)),
    ("112026", "NOVIEMBRE_2026", date(2026, 11, 1), date(2026, 11, 30)),
]


def load_nemuha_august_map() -> dict[int, str]:
    """Obtiene el mapeo ID_VENDA -> 001-XXX-XXXXXXX desde Nemuha con_nota_faturada."""
    conn = pymysql.connect(
        host=os.getenv("NEMUHA_MYSQL_HOST", "100.76.95.42"),
        port=int(os.getenv("NEMUHA_MYSQL_PORT", "3306")),
        user=os.getenv("NEMUHA_MYSQL_USER", "intelimarket_ro"),
        password=os.getenv("NEMUHA_MYSQL_PASSWORD", "Luzma7834"),
        database=os.getenv("NEMUHA_MYSQL_DATABASE", "comercial_extra_py"),
        connect_timeout=10,
    )
    mapping: dict[int, str] = {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ID_VENDA, NR_FILIAL, NR_BOCA, NR_FATURA
                FROM con_nota_faturada
                WHERE ID_VENDA BETWEEN 118857 AND 131422
                  AND COALESCE(BO_CANCELADO, 0) = 0
                """
            )
            for id_venda, nr_filial, nr_boca, nr_fatura in cur.fetchall():
                filial = str(nr_filial or "001").strip().zfill(3)
                boca = str(nr_boca or "011").strip().zfill(3)
                nro = int(nr_fatura)
                if 1 <= nro <= 40000:
                    mapping[int(id_venda)] = f"{filial}-{boca}-{nro:07d}"
    finally:
        conn.close()
    return mapping


async def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    db_url = os.getenv(
        "PG_TUNNEL_URL",
        "postgresql+asyncpg://intelimarket:password@127.0.0.1:15432/intelimarket",
    )
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    print("Cargando mapeo de facturas reales de Agosto desde Nemuha...")
    nemuha_map = load_nemuha_august_map()
    print(f"Mapeo Nemuha cargado: {len(nemuha_map):,} facturas")

    async with async_session() as db:
        for mmaaaa, label, d_desde, d_hasta in MONTHS:
            data = await service.get_fiscal_rg90_ventas(
                db,
                COMPANY_ID,
                fecha_desde=d_desde,
                fecha_hasta=d_hasta,
                punto_emision=None,
                exclude_affected_br=True,
                exclude_out_of_range=True,
            )

            mapped_count = 0
            if mmaaaa == "082026":
                for reg in data["registros"]:
                    num_str = str(reg.get("numero_comprobante") or "")
                    if num_str.startswith("001-011-"):
                        tail = num_str.split("-")[-1]
                        if tail.isdigit():
                            id_venda = int(tail)
                            if id_venda in nemuha_map:
                                reg["numero_comprobante"] = nemuha_map[id_venda]
                                mapped_count += 1

            xlsx_bytes = export_service.export_fiscal_rg90_ventas_xlsx(data)
            xlsx_path = os.path.join(OUT_DIR, f"LIBRO_VENTAS_RG90_{label}_DEPURADO.xlsx")
            with open(xlsx_path, "wb") as f:
                f.write(xlsx_bytes)

            zip_bytes, _ = export_service.export_fiscal_rg90_ventas_zip(data)
            zip_path = os.path.join(OUT_DIR, f"80150377_REG_{mmaaaa}_MARANGATU_DEPURADO.zip")
            with open(zip_path, "wb") as f:
                f.write(zip_bytes)

            t = data["totales"]
            extra = f" | Nemuha mapeadas={mapped_count:,}" if mmaaaa == "082026" else ""
            print(
                f"[{label}] regs={len(data['registros']):,} | "
                f"total={t['total_general']:,.0f} | "
                f"g10={t['total_gravada_10']:,.0f} | iva10={t['total_iva_10']:,.0f} | "
                f"g5={t['total_gravada_5']:,.0f} | iva5={t['total_iva_5']:,.0f} | "
                f"exenta={t['total_exenta']:,.0f}{extra}"
            )

    await engine.dispose()
    print(f"Archivos generados en: {OUT_DIR}")


if __name__ == "__main__":
    asyncio.run(main())
